import logging
import math
from pathlib import Path
from typing import Any, Callable
import numpy as np
from pyproj import Geod, Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely import STRtree
from shapely.affinity import affine_transform
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, shape
from shapely.ops import transform as shapely_transform
from shapely.validation import make_valid
from app.core.config import settings
from app.services.detection.base import RoofDetector
from app.services.tile_service import (
    _apply_trimap_to_alpha,
    _normalize_to_uint8,
    _select_rgb_bands,
    ensure_collar_mask,
    ensure_visual_raster,
)

logger = logging.getLogger(__name__)

_WGS84_GEOD = Geod(ellps="WGS84")
MIN_VALID_TILE_PIXEL_RATIO = 0.05
SIMPLIFY_TOLERANCE_METERS = 0.15
CONTAINMENT_NMS_THRESHOLD = 0.70
SEAM_MERGE_IOU_THRESHOLD = 0.15


class ResolutionEligibilityError(ValueError):
    """Raised when an image's spatial resolution is too coarse for roof detection."""


def validate_image_resolution(
    resolution_meters_approx: float | None,
    force_low_resolution: bool = False,
) -> str | None:
    """
    Validate spatial resolution eligibility for roof detection.
    Raises ResolutionEligibilityError if GSD > detector_max_gsd_m and not forced.
    Returns a Portuguese warning string when resolution is unknown or above recommended GSD.
    """
    max_gsd = float(settings.detector_max_gsd_m)
    rec_gsd = float(settings.detector_recommended_gsd_m)

    if resolution_meters_approx is not None and resolution_meters_approx > max_gsd and not force_low_resolution:
        raise ResolutionEligibilityError(
            f"A resolução espacial desta imagem ({resolution_meters_approx:.2f} m/px) é muito grossa para "
            f"detecção de telhados (limite máximo: {max_gsd:.2f} m/px; recomendado: <= {rec_gsd:.2f} m/px). "
            "Use imagens aéreas/drone de alta resolução ou ative 'force_low_resolution' para prosseguir mesmo assim."
        )

    if resolution_meters_approx is None:
        return (
            "Não foi possível determinar a resolução métrica aproximada desta imagem. "
            "A precisão dos contornos de telhados pode variar."
        )

    if resolution_meters_approx > rec_gsd:
        return (
            f"A resolução espacial ({resolution_meters_approx:.2f} m/px) está acima do recomendado "
            f"(<= {rec_gsd:.2f} m/px). A precisão na segmentação de telhados pode ser reduzida."
        )

    return None


def compute_geodesic_metrics(polygon_4326: Polygon) -> tuple[float, float]:
    """Return exact WGS84 geodesic (area_m2, perimeter_m) rounded to 2 decimal places."""
    area, perimeter = _WGS84_GEOD.geometry_area_perimeter(polygon_4326)
    return round(abs(float(area)), 2), round(abs(float(perimeter)), 2)


def _strip_z(geom: Any) -> Any:
    if geom is None or geom.is_empty:
        return geom
    if getattr(geom, "has_z", False):
        return shapely_transform(lambda x, y, *_z: (x, y), geom)
    return geom


def _repair_to_largest_polygon(geom: Any) -> Polygon | None:
    """Repair invalid topology and return the largest valid 2D Polygon, or None."""
    if geom is None or geom.is_empty:
        return None
    geom = _strip_z(geom)
    try:
        if not geom.is_valid:
            geom = make_valid(geom)
    except Exception:
        try:
            geom = geom.buffer(0)
        except Exception:
            return None

    polygons: list[Polygon] = []

    def _collect(part: Any) -> None:
        if part is None or part.is_empty:
            return
        if isinstance(part, Polygon):
            if part.is_valid and not part.is_empty and part.area > 0:
                polygons.append(part)
        elif isinstance(part, (MultiPolygon, GeometryCollection)):
            for sub in part.geoms:
                _collect(sub)

    _collect(geom)
    if not polygons:
        return None
    return max(polygons, key=lambda p: p.area)


def normalize_polygon_4326(geojson_geom: dict) -> Polygon:
    """
    Parse, strip Z, repair, and validate a GeoJSON Polygon (or MultiPolygon) in EPSG:4326.
    Raises ValueError if empty, non-polygon, out of geographic bounds, or invalid.
    """
    if not isinstance(geojson_geom, dict):
        raise ValueError("Geometria GeoJSON deve ser um objeto JSON.")

    geom_obj = geojson_geom
    if geom_obj.get("type") == "Feature" and isinstance(geom_obj.get("geometry"), dict):
        geom_obj = geom_obj["geometry"]

    try:
        parsed = shape(geom_obj)
    except Exception as exc:
        raise ValueError(f"Não foi possível interpretar a geometria GeoJSON: {exc}") from exc

    poly = _repair_to_largest_polygon(parsed)
    if poly is None or not isinstance(poly, Polygon) or poly.is_empty or not poly.is_valid:
        raise ValueError("A geometria deve ser um polígono válido e não vazio.")

    minx, miny, maxx, maxy = poly.bounds
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        raise ValueError("A geometria contém coordenadas não finitas.")
    if minx < -180.5 or maxx > 180.5 or miny < -90.5 or maxy > 90.5:
        raise ValueError("As coordenadas do polígono estão fora dos limites WGS84 (EPSG:4326).")

    return poly


def _compute_native_gsd_meters(src: rasterio.DatasetReader) -> float:
    """Compute approximate native ground sample distance in meters/pixel for projected or geographic CRS."""
    res_x, res_y = abs(float(src.res[0])), abs(float(src.res[1]))

    if src.crs is not None and src.crs.is_projected:
        factor = 1.0
        try:
            _, linear_factor = src.crs.linear_units_factor
            if linear_factor and linear_factor > 0:
                factor = float(linear_factor)
        except Exception:
            factor = 1.0
        gsd = ((res_x + res_y) / 2.0) * factor
        return max(gsd, 1e-4)

    # Geographic CRS (e.g. EPSG:4326): compute geodesic width/height across raster bounds.
    bounds = src.bounds
    mid_lat = (float(bounds.bottom) + float(bounds.top)) / 2.0
    mid_lon = (float(bounds.left) + float(bounds.right)) / 2.0
    try:
        _, _, dist_x = _WGS84_GEOD.inv(float(bounds.left), mid_lat, float(bounds.right), mid_lat)
        _, _, dist_y = _WGS84_GEOD.inv(mid_lon, float(bounds.bottom), mid_lon, float(bounds.top))
        gsd_x = abs(float(dist_x)) / max(float(src.width), 1.0)
        gsd_y = abs(float(dist_y)) / max(float(src.height), 1.0)
        return max((gsd_x + gsd_y) / 2.0, 1e-4)
    except Exception:
        # Fallback approximation using meters per degree at mid-latitude
        lat_rad = math.radians(mid_lat)
        m_per_deg_y = 111320.0
        m_per_deg_x = max(111320.0 * math.cos(lat_rad), 1.0)
        return max(((res_x * m_per_deg_x) + (res_y * m_per_deg_y)) / 2.0, 1e-4)


def _build_sliding_offsets(start: int, end: int, tile_size: int, stride: int) -> list[tuple[int, int]]:
    """Build (offset, length) intervals covering [start, end) without tiny trailing edge slivers."""
    span = end - start
    if span <= 0:
        return []
    if span <= tile_size:
        return [(start, span)]

    offsets: list[tuple[int, int]] = []
    pos = start
    while pos < end:
        if pos + tile_size >= end:
            final_pos = max(start, end - tile_size)
            offsets.append((final_pos, end - final_pos))
            break
        offsets.append((pos, tile_size))
        pos += stride
    return offsets


def _polygon_touches_interior_seam(
    poly_px: Polygon,
    col0: int,
    row0: int,
    tile_w: int,
    tile_h: int,
    grid_col_min: int,
    grid_row_min: int,
    grid_col_max: int,
    grid_row_max: int,
    margin_px: float = 2.0,
) -> bool:
    """Return True if polygon touches an edge of the tile that borders another tile."""
    minx, miny, maxx, maxy = poly_px.bounds
    if col0 > grid_col_min and minx <= margin_px:
        return True
    if row0 > grid_row_min and miny <= margin_px:
        return True
    if col0 + tile_w < grid_col_max and maxx >= (tile_w - margin_px):
        return True
    if row0 + tile_h < grid_row_max and maxy >= (tile_h - margin_px):
        return True
    return False


def _deduplicate_candidates(
    candidates: list[dict[str, Any]],
    iou_threshold: float,
    min_area_m2: float,
    aoi_poly_4326: Polygon | None = None,
) -> list[dict[str, Any]]:
    """
    Cross-tile spatial deduplication / NMS using Shapely STRtree.
    Suppresses overlapping duplicate roof polygons across overlapping tiles and cleanly merges
    or upgrades buildings straddling tile seams.
    """
    if not candidates:
        return []

    ordered = sorted(
        candidates,
        key=lambda item: (item["confidence"], item["area_m2"]),
        reverse=True,
    )
    geoms = [item["geometry"] for item in ordered]
    tree = STRtree(geoms)
    suppressed = [False] * len(ordered)
    kept: list[dict[str, Any]] = []

    for i, base in enumerate(ordered):
        if suppressed[i]:
            continue

        curr_geom: Polygon = geoms[i]
        curr_conf: float = base["confidence"]
        curr_class: str = base["class_name"]
        curr_seam: bool = base["touches_seam"]
        tile_set: set[int] = {base["tile_index"]}

        nearby = tree.query(curr_geom, predicate="intersects")
        for raw_j in nearby:
            j = int(raw_j)
            if j <= i or suppressed[j]:
                continue

            other = ordered[j]
            other_geom: Polygon = geoms[j]
            try:
                inter_area = float(curr_geom.intersection(other_geom).area)
            except Exception:
                continue
            if inter_area <= 0.0:
                continue

            a1 = float(curr_geom.area)
            a2 = float(other_geom.area)
            union_area = a1 + a2 - inter_area
            if union_area <= 0.0 or min(a1, a2) <= 0.0:
                continue

            iou = inter_area / union_area
            containment = inter_area / min(a1, a2)
            diff_tile = other["tile_index"] not in tile_set

            if iou >= iou_threshold or containment >= CONTAINMENT_NMS_THRESHOLD:
                suppressed[j] = True
                tile_set.add(other["tile_index"])

                # If the higher-confidence detection was clipped by a tile edge while an overlapping
                # detection from a neighboring tile saw the whole building intact, prefer the intact contour.
                if (
                    diff_tile
                    and curr_seam
                    and not other["touches_seam"]
                    and a2 > a1 * 1.15
                    and other["confidence"] >= curr_conf * 0.80
                ):
                    curr_geom = other_geom
                    curr_seam = False
                elif diff_tile and curr_seam and other["touches_seam"] and iou < 0.75 and containment < 0.85:
                    merged = _repair_to_largest_polygon(curr_geom.union(other_geom))
                    if merged is not None:
                        curr_geom = merged
            elif diff_tile and curr_seam and other["touches_seam"] and iou >= SEAM_MERGE_IOU_THRESHOLD:
                # Two fragments of a large roof straddling a tile boundary across the overlap band.
                merged = _repair_to_largest_polygon(curr_geom.union(other_geom))
                if merged is not None:
                    suppressed[j] = True
                    tile_set.add(other["tile_index"])
                    curr_geom = merged

        final_poly = _repair_to_largest_polygon(curr_geom)
        if final_poly is None:
            continue

        if aoi_poly_4326 is not None:
            try:
                if not final_poly.intersects(aoi_poly_4326):
                    continue
                final_poly = _repair_to_largest_polygon(final_poly.intersection(aoi_poly_4326))
                if final_poly is None:
                    continue
            except Exception:
                continue

        area_m2, perimeter_m = compute_geodesic_metrics(final_poly)
        if area_m2 < min_area_m2:
            continue

        kept.append(
            {
                "geometry": final_poly,
                "confidence": round(float(curr_conf), 4),
                "area_m2": area_m2,
                "perimeter_m": perimeter_m,
                "properties": {
                    "class_name": curr_class,
                    "tile_count": len(tile_set),
                },
            }
        )

    return kept


def run_tiled_roof_detection(
    image_id: str,
    raster_path: Path,
    detector: RoofDetector,
    confidence_threshold: float,
    min_area_m2: float,
    aoi_geojson: dict | None = None,
    progress_callback: Callable[[int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[list[dict], dict]:
    """
    Execute memory-safe tiled roof instance segmentation over a GeoTIFF/COG raster.

    Returns (detections_list, summary_dict) where each detection item contains:
      {"geometry": Polygon, "confidence": float, "area_m2": float, "perimeter_m": float,
       "properties": {"class_name": str, "tile_count": int}}
    """
    try:
        active_raster = ensure_visual_raster(image_id, raster_path)
    except Exception as exc:
        logger.warning("Falling back to original raster for detection on %s: %s", image_id, exc)
        active_raster = raster_path

    collar_mask_path: Path | None = None
    collar_color = "none"
    try:
        collar_mask_path, collar_color = ensure_collar_mask(image_id, active_raster)
    except Exception as exc:
        logger.warning("Could not load/build collar mask for %s: %s", image_id, exc)

    aoi_poly_4326 = normalize_polygon_4326(aoi_geojson) if aoi_geojson is not None else None

    with rasterio.open(active_raster) as meta_src:
        if meta_src.crs is None:
            raise ValueError("Raster sem CRS definido não pode ser processado para detecção.")
        full_width = int(meta_src.width)
        full_height = int(meta_src.height)
        native_gsd_m = _compute_native_gsd_meters(meta_src)
        overviews = tuple(meta_src.overviews(1)) if meta_src.count >= 1 else ()

    target_gsd = float(settings.detector_target_gsd_m)
    if native_gsd_m < target_gsd:
        scale_factor = native_gsd_m / target_gsd
        max_orig_dim = max(full_width, full_height)
        if max_orig_dim >= 512 and (max_orig_dim * scale_factor) < 512.0:
            scale_factor = 512.0 / float(max_orig_dim)
        scale_factor = min(1.0, max(scale_factor, 1e-3))
    else:
        scale_factor = 1.0

    eff_w = max(1, int(round(full_width * scale_factor)))
    eff_h = max(1, int(round(full_height * scale_factor)))
    effective_gsd_m = native_gsd_m / scale_factor

    downsample_ratio = 1.0 / scale_factor
    ovr_idx = (
        max((idx for idx, factor in enumerate(overviews) if factor <= downsample_ratio), default=None)
        if downsample_ratio >= 2.0 and overviews
        else None
    )
    open_kwargs: dict[str, Any] = {"overview_level": ovr_idx} if ovr_idx is not None else {}

    tile_size = max(128, int(settings.detector_tile_size))
    overlap = max(0, min(int(settings.detector_tile_overlap), tile_size // 2))
    stride = max(64, tile_size - overlap)

    tiles_processed = 0
    tiles_skipped = 0
    candidates: list[dict[str, Any]] = []

    def _make_summary(total_roofs: int, total_area_m2: float, cancelled: bool = False) -> dict[str, Any]:
        summary: dict[str, Any] = {
            "total_roofs": total_roofs,
            "total_area_m2": round(float(total_area_m2), 2),
            "tiles_processed": tiles_processed,
            "tiles_skipped": tiles_skipped,
            "effective_gsd_m": round(float(effective_gsd_m), 4),
            "native_gsd_m": round(float(native_gsd_m), 4),
            "model_name": detector.model_name,
            "model_version": detector.model_version,
            "device": detector.device_label,
        }
        if cancelled:
            summary["cancelled"] = True
        return summary

    with rasterio.open(active_raster, **open_kwargs) as open_src:
        rgb_bands, alpha_band = _select_rgb_bands(open_src)
        sx = open_src.width / float(eff_w)
        sy = open_src.height / float(eff_h)
        eff_transform = open_src.transform * Affine.scale(sx, sy)
        inv_eff_transform = ~eff_transform

        to_4326 = Transformer.from_crs(open_src.crs, "EPSG:4326", always_xy=True)

        if open_src.crs.is_projected:
            try:
                _, linear_factor = open_src.crs.linear_units_factor
                unit_factor = float(linear_factor) if linear_factor and linear_factor > 0 else 1.0
            except Exception:
                unit_factor = 1.0
            simplify_tol = SIMPLIFY_TOLERANCE_METERS / max(unit_factor, 1e-6)
        else:
            simplify_tol = SIMPLIFY_TOLERANCE_METERS / 111320.0

        grid_col_min, grid_row_min, grid_col_max, grid_row_max = 0, 0, eff_w, eff_h
        if aoi_poly_4326 is not None:
            to_native = Transformer.from_crs("EPSG:4326", open_src.crs, always_xy=True)
            aoi_native = shapely_transform(to_native.transform, aoi_poly_4326)
            minx, miny, maxx, maxy = aoi_native.bounds
            corners = [
                inv_eff_transform * (minx, miny),
                inv_eff_transform * (minx, maxy),
                inv_eff_transform * (maxx, miny),
                inv_eff_transform * (maxx, maxy),
            ]
            cols = [c for c, _ in corners]
            rows = [r for _, r in corners]
            grid_col_min = max(0, int(math.floor(min(cols))))
            grid_row_min = max(0, int(math.floor(min(rows))))
            grid_col_max = min(eff_w, int(math.ceil(max(cols))))
            grid_row_max = min(eff_h, int(math.ceil(max(rows))))

            if grid_col_min >= grid_col_max or grid_row_min >= grid_row_max:
                if progress_callback:
                    progress_callback(90)
                return [], _make_summary(0, 0.0)

        col_slices = _build_sliding_offsets(grid_col_min, grid_col_max, tile_size, stride)
        row_slices = _build_sliding_offsets(grid_row_min, grid_row_max, tile_size, stride)
        windows_grid: list[tuple[int, int, int, int]] = [
            (col0, row0, tile_w, tile_h)
            for row0, tile_h in row_slices
            for col0, tile_w in col_slices
        ]
        total_tiles = len(windows_grid)

        if total_tiles == 0:
            if progress_callback:
                progress_callback(90)
            return [], _make_summary(0, 0.0)

        collar_src = (
            rasterio.open(collar_mask_path)
            if collar_mask_path is not None and collar_color != "none" and collar_mask_path.exists()
            else None
        )
        try:
            for tile_idx, (col0, row0, tile_w, tile_h) in enumerate(windows_grid, start=1):
                if cancel_check and cancel_check():
                    return [], _make_summary(0, 0.0, cancelled=True)

                native_win = Window(
                    col_off=col0 * sx,
                    row_off=row0 * sy,
                    width=tile_w * sx,
                    height=tile_h * sy,
                ).intersection(Window(0, 0, open_src.width, open_src.height))
                if native_win.width <= 0 or native_win.height <= 0:
                    tiles_skipped += 1
                    continue

                rgb = open_src.read(
                    rgb_bands,
                    window=native_win,
                    out_shape=(3, tile_h, tile_w),
                    resampling=Resampling.bilinear,
                )

                if alpha_band is not None:
                    alpha = open_src.read(
                        alpha_band,
                        window=native_win,
                        out_shape=(tile_h, tile_w),
                        resampling=Resampling.nearest,
                    )
                    if alpha.dtype != np.uint8:
                        alpha = np.where(alpha > 0, 255, 0).astype(np.uint8)
                else:
                    alpha = open_src.read_masks(
                        rgb_bands[0],
                        window=native_win,
                        out_shape=(tile_h, tile_w),
                        resampling=Resampling.nearest,
                    )

                rgb_u8 = _normalize_to_uint8(rgb, alpha > 0)

                if collar_src is not None and collar_color != "none":
                    msx = collar_src.width / float(eff_w)
                    msy = collar_src.height / float(eff_h)
                    mask_win = Window(
                        col_off=col0 * msx,
                        row_off=row0 * msy,
                        width=tile_w * msx,
                        height=tile_h * msy,
                    )
                    trimap = collar_src.read(
                        1,
                        window=mask_win,
                        out_shape=(tile_h, tile_w),
                        resampling=Resampling.nearest,
                        boundless=True,
                        fill_value=0,
                    )
                    alpha = _apply_trimap_to_alpha(rgb_u8, alpha, trimap, collar_color)

                valid_mask = alpha > 0
                if float(np.mean(valid_mask)) < MIN_VALID_TILE_PIXEL_RATIO:
                    tiles_skipped += 1
                    if progress_callback:
                        pct = 15 + int(round((tile_idx / float(total_tiles)) * 70.0))
                        progress_callback(pct)
                    continue

                rgb_hwc = np.transpose(rgb_u8, (1, 2, 0)).copy()
                if not np.all(valid_mask):
                    rgb_hwc[~valid_mask] = 0

                tile_detections = detector.detect_tile(rgb_hwc, confidence_threshold)
                tiles_processed += 1

                native_win_transform = rasterio.windows.transform(native_win, open_src.transform)
                tile_transform = native_win_transform * Affine.scale(
                    native_win.width / float(tile_w),
                    native_win.height / float(tile_h),
                )
                shapely_matrix = [
                    tile_transform.a,
                    tile_transform.b,
                    tile_transform.d,
                    tile_transform.e,
                    tile_transform.c,
                    tile_transform.f,
                ]

                for det in tile_detections:
                    rep_pt = det.polygon_px.representative_point()
                    px_x = max(0, min(tile_w - 1, int(round(rep_pt.x))))
                    px_y = max(0, min(tile_h - 1, int(round(rep_pt.y))))
                    if not valid_mask[px_y, px_x]:
                        continue

                    touches_seam = _polygon_touches_interior_seam(
                        det.polygon_px,
                        col0=col0,
                        row0=row0,
                        tile_w=tile_w,
                        tile_h=tile_h,
                        grid_col_min=grid_col_min,
                        grid_row_min=grid_row_min,
                        grid_col_max=grid_col_max,
                        grid_row_max=grid_row_max,
                    )

                    poly_native = affine_transform(det.polygon_px, shapely_matrix)
                    if simplify_tol > 0:
                        poly_native = poly_native.simplify(simplify_tol, preserve_topology=True)

                    try:
                        poly_4326 = shapely_transform(to_4326.transform, poly_native)
                    except Exception:
                        continue

                    poly_4326 = _repair_to_largest_polygon(poly_4326)
                    if poly_4326 is None:
                        continue

                    if aoi_poly_4326 is not None:
                        try:
                            if not poly_4326.intersects(aoi_poly_4326):
                                continue
                            poly_4326 = _repair_to_largest_polygon(poly_4326.intersection(aoi_poly_4326))
                            if poly_4326 is None:
                                continue
                        except Exception:
                            continue

                    area_m2, perimeter_m = compute_geodesic_metrics(poly_4326)
                    if area_m2 < min_area_m2:
                        continue

                    candidates.append(
                        {
                            "geometry": poly_4326,
                            "confidence": float(det.confidence),
                            "area_m2": area_m2,
                            "perimeter_m": perimeter_m,
                            "class_name": det.class_name,
                            "tile_index": tile_idx,
                            "touches_seam": touches_seam,
                        }
                    )

                if progress_callback:
                    pct = 15 + int(round((tile_idx / float(total_tiles)) * 70.0))
                    progress_callback(pct)
        finally:
            if collar_src is not None:
                collar_src.close()

    if cancel_check and cancel_check():
        return [], _make_summary(0, 0.0, cancelled=True)

    deduped = _deduplicate_candidates(
        candidates=candidates,
        iou_threshold=float(settings.detector_iou_nms_threshold),
        min_area_m2=float(min_area_m2),
        aoi_poly_4326=aoi_poly_4326,
    )

    if progress_callback:
        progress_callback(92)

    total_area_m2 = sum(item["area_m2"] for item in deduped)
    return deduped, _make_summary(len(deduped), total_area_m2)
