import logging
import math
import time
from pathlib import Path
from typing import Any, Callable
import cv2
import numpy as np
from PIL import Image, ImageDraw
from pyproj import Geod, Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.features import shapes as rasterio_shapes
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely import STRtree
from shapely.affinity import affine_transform, rotate
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, shape
from shapely.ops import transform as shapely_transform
from shapely.validation import make_valid
from app.core.config import settings
from app.services.detection.base import RoofDetector
from app.services.detection.numba_ops import (
    accumulate_semantic_tile,
    compute_vegetation_pixel_mask,
    configure_numba_threads,
    finalize_prob_and_mask_inplace,
    mean_masked_prob,
    prepare_tile_rgb_hwc,
)
from app.services.detection.profiles import resolve_analysis_profile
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
SIMPLIFY_TOLERANCE_METERS = 0.18
REGULARIZE_SIMPLIFY_METERS = 0.28
REGULARIZE_MIN_EDGE_METERS = 0.45
REGULARIZE_MIN_IOU = 0.78
REGULARIZE_MAX_AREA_DRIFT = 0.20
VEG_EXG_THRESHOLD = 0.14
VEG_MIN_GREEN_MARGIN = 0.02
VEG_MAX_RATIO = 0.55
CONTAINMENT_NMS_THRESHOLD = 0.65
SEAM_MERGE_IOU_THRESHOLD = 0.06
SEAM_EDGE_MARGIN_PX = 4.0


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


def _is_vegetation_polygon(
    polygon_px: Polygon,
    rgb_hwc: np.ndarray,
    valid_mask: np.ndarray,
) -> bool:
    """
    Use the Excess Green (ExG) normalized RGB index inside the polygon footprint
    to discard false positives over dense tree canopies and green foliage.
    Ceramic clay, concrete, metallic, and dark roofs have low/negative ExG and are preserved.
    """
    img_h, img_w = rgb_hwc.shape[:2]
    minx, miny, maxx, maxy = polygon_px.bounds
    x0 = max(0, int(math.floor(minx)))
    y0 = max(0, int(math.floor(miny)))
    x1 = min(img_w, int(math.ceil(maxx)))
    y1 = min(img_h, int(math.ceil(maxy)))
    crop_w = x1 - x0
    crop_h = y1 - y0
    if crop_w < 3 or crop_h < 3:
        return False

    # Rasterize exterior ring into small local crop mask
    mask_img = Image.new("L", (crop_w, crop_h), 0)
    draw = ImageDraw.Draw(mask_img)
    pts = [(float(px) - x0, float(py) - y0) for px, py in polygon_px.exterior.coords]
    if len(pts) < 3:
        return False
    draw.polygon(pts, fill=1)
    poly_mask = (np.asarray(mask_img, dtype=np.uint8) > 0) & valid_mask[y0:y1, x0:x1]
    pixel_count = int(np.count_nonzero(poly_mask))
    if pixel_count < 16:
        return False

    crop_rgb = rgb_hwc[y0:y1, x0:x1][poly_mask].astype(np.float32) / 255.0
    r = crop_rgb[:, 0]
    g = crop_rgb[:, 1]
    b = crop_rgb[:, 2]
    total = r + g + b + 1e-6
    exg = (2.0 * g - r - b) / total
    is_green = (exg > VEG_EXG_THRESHOLD) & (g > r + VEG_MIN_GREEN_MARGIN) & (g > b + VEG_MIN_GREEN_MARGIN)
    veg_ratio = float(np.mean(is_green))
    return veg_ratio >= VEG_MAX_RATIO


def _compute_dominant_orientation_deg(coords: list[tuple[float, float]]) -> float:
    """Compute dominant building wall orientation in [0, 90) degrees weighted by edge length^2."""
    sin_sum = 0.0
    cos_sum = 0.0
    for i in range(len(coords) - 1):
        dx = coords[i + 1][0] - coords[i][0]
        dy = coords[i + 1][1] - coords[i][1]
        length = math.hypot(dx, dy)
        if length <= 1e-6:
            continue
        angle = math.atan2(dy, dx)
        # Multiply angle by 4 so 0, 90, 180, 270 degrees map to the same phase
        weight = length * length
        sin_sum += weight * math.sin(4.0 * angle)
        cos_sum += weight * math.cos(4.0 * angle)
    if abs(sin_sum) < 1e-9 and abs(cos_sum) < 1e-9:
        return 0.0
    return math.degrees(0.25 * math.atan2(sin_sum, cos_sum)) % 90.0


def _regularize_building_polygon(
    poly_native: Polygon,
    meters_per_unit: float,
) -> tuple[Polygon, bool]:
    """
    Regularize jagged raster-vectorized building contours into clean architectural
    90°/45° edges in native coordinates, with an IoU fidelity guard so curved/irregular
    structures cleanly fall back to gentle simplification.
    """
    if poly_native is None or poly_native.is_empty or not poly_native.is_valid:
        return poly_native, False

    unit_scale = max(meters_per_unit, 1e-6)
    simp_tol = REGULARIZE_SIMPLIFY_METERS / unit_scale
    min_edge = REGULARIZE_MIN_EDGE_METERS / unit_scale

    base_simp = poly_native.simplify(simp_tol, preserve_topology=True)
    base_poly = _repair_to_largest_polygon(base_simp)
    if base_poly is None:
        return poly_native, False

    coords = list(base_poly.exterior.coords)
    if len(coords) < 5:
        return base_poly, False

    try:
        theta_deg = _compute_dominant_orientation_deg(coords)
        origin = base_poly.centroid
        aligned = rotate(base_poly, -theta_deg, origin=origin, use_radians=False)
        ring = list(aligned.exterior.coords)[:-1]
        if len(ring) < 4:
            return base_poly, False

        # Snap near-orthogonal edges (0° / 90°) to axis-aligned lines
        pts = [[float(x), float(y)] for x, y in ring]
        n = len(pts)
        for i in range(n):
            p0 = pts[i]
            p1 = pts[(i + 1) % n]
            dx = p1[0] - p0[0]
            dy = p1[1] - p0[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-6:
                continue
            ang = abs(math.degrees(math.atan2(dy, dx))) % 180.0
            if ang <= 18.0 or ang >= 162.0:
                # Nearly horizontal -> align Y to midpoint
                mid_y = 0.5 * (p0[1] + p1[1])
                p0[1] = mid_y
                p1[1] = mid_y
            elif 72.0 <= ang <= 108.0:
                # Nearly vertical -> align X to midpoint
                mid_x = 0.5 * (p0[0] + p1[0])
                p0[0] = mid_x
                p1[0] = mid_x

        # Collapse micro-segments and redundant collinear vertices
        cleaned: list[tuple[float, float]] = []
        for x, y in pts:
            if not cleaned or math.hypot(x - cleaned[-1][0], y - cleaned[-1][1]) >= min_edge * 0.5:
                cleaned.append((x, y))
        if len(cleaned) >= 2 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) < min_edge * 0.5:
            cleaned.pop()

        if len(cleaned) < 3:
            return base_poly, False

        candidate_aligned = Polygon(cleaned)
        candidate_aligned = _repair_to_largest_polygon(
            candidate_aligned.simplify(min_edge * 0.4, preserve_topology=True)
        )
        if candidate_aligned is None:
            return base_poly, False

        restored = rotate(candidate_aligned, theta_deg, origin=origin, use_radians=False)
        restored_poly = _repair_to_largest_polygon(restored)
        if restored_poly is None:
            return base_poly, False

        # Fidelity guard: keep regularized contour only if IoU & area match the original roof closely
        orig_area = float(poly_native.area)
        new_area = float(restored_poly.area)
        if orig_area <= 0 or new_area <= 0:
            return base_poly, False
        area_drift = abs(new_area - orig_area) / orig_area
        if area_drift > REGULARIZE_MAX_AREA_DRIFT:
            return base_poly, False

        inter_area = float(poly_native.intersection(restored_poly).area)
        union_area = orig_area + new_area - inter_area
        iou = inter_area / union_area if union_area > 0 else 0.0
        if iou >= REGULARIZE_MIN_IOU:
            return restored_poly, True
    except Exception:
        pass

    return base_poly, False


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
    margin_px: float = SEAM_EDGE_MARGIN_PX,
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


def _is_discardable_seam_fragment(
    poly_px: Polygon,
    col0: int,
    row0: int,
    tile_w: int,
    tile_h: int,
    grid_col_min: int,
    grid_row_min: int,
    grid_col_max: int,
    grid_row_max: int,
    overlap_px: int,
    margin_px: float = SEAM_EDGE_MARGIN_PX,
) -> bool:
    """
    Return True when a polygon is guillotined by an interior tile border AND sits entirely
    within the overlap band covered intact by the adjacent tile. Discarding these fragments
    eliminates straight vertical/horizontal cut artifacts along tile boundaries.
    """
    if overlap_px < 48:
        return False
    safe_band = float(overlap_px) * 0.85
    minx, miny, maxx, maxy = poly_px.bounds

    if col0 > grid_col_min and minx <= margin_px and maxx <= safe_band:
        return True
    if col0 + tile_w < grid_col_max and maxx >= (tile_w - margin_px) and minx >= (tile_w - safe_band):
        return True
    if row0 > grid_row_min and miny <= margin_px and maxy <= safe_band:
        return True
    if row0 + tile_h < grid_row_max and maxy >= (tile_h - margin_px) and miny >= (tile_h - safe_band):
        return True
    return False


def _deduplicate_candidates(
    candidates: list[dict[str, Any]],
    iou_threshold: float,
    min_area_m2: float,
    aoi_poly_4326: Polygon | None = None,
) -> list[dict[str, Any]]:
    """
    Cross-tile and multi-scale spatial deduplication / NMS using Shapely STRtree.
    Strictly prioritizes intact (non-seam-clipped) contours over edge-clipped fragments
    and merges genuine large roofs straddling a tile boundary.
    """
    if not candidates:
        return []

    ordered = sorted(
        candidates,
        key=lambda item: (
            0 if item.get("touches_seam") else 1,
            item["confidence"] + (0.04 if item.get("refined_by_sam") else 0.0),
            item["area_m2"],
        ),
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
        curr_sam: bool = bool(base.get("refined_by_sam"))
        curr_reg: bool = bool(base.get("regularized"))
        tile_set: set[str] = {base["tile_key"]}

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
            diff_tile = other["tile_key"] not in tile_set

            if iou >= iou_threshold or containment >= CONTAINMENT_NMS_THRESHOLD:
                suppressed[j] = True
                tile_set.add(other["tile_key"])

                if (
                    diff_tile
                    and curr_seam
                    and not other["touches_seam"]
                    and a2 > a1 * 1.15
                    and other["confidence"] >= curr_conf * 0.80
                ):
                    curr_geom = other_geom
                    curr_seam = False
                    curr_sam = bool(other.get("refined_by_sam"))
                    curr_reg = bool(other.get("regularized"))
                elif diff_tile and curr_seam and other["touches_seam"] and iou < 0.75 and containment < 0.85:
                    merged = _repair_to_largest_polygon(curr_geom.union(other_geom))
                    if merged is not None:
                        curr_geom = merged
            elif diff_tile and curr_seam and other["touches_seam"] and iou >= SEAM_MERGE_IOU_THRESHOLD:
                merged = _repair_to_largest_polygon(curr_geom.union(other_geom))
                if merged is not None:
                    suppressed[j] = True
                    tile_set.add(other["tile_key"])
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
                    "refined_by_sam": curr_sam,
                    "regularized": curr_reg,
                },
            }
        )

    return kept


def _build_hann_weight_2d(height: int, width: int) -> np.ndarray:
    """Smooth 2D raised-cosine window for seamless tile probability blending (zero seam cuts)."""
    wy = np.hanning(height + 2)[1:-1].astype(np.float32)
    wx = np.hanning(width + 2)[1:-1].astype(np.float32)
    wy = np.clip(wy, 0.05, 1.0)
    wx = np.clip(wx, 0.05, 1.0)
    return np.outer(wy, wx).astype(np.float32)


def _compute_vegetation_pixel_mask(rgb_hwc: np.ndarray) -> np.ndarray:
    """Return boolean HxW mask of bright green vegetation pixels via normalized Excess Green (ExG)."""
    return compute_vegetation_pixel_mask(rgb_hwc, VEG_EXG_THRESHOLD, VEG_MIN_GREEN_MARGIN)


def _run_semantic_tiled_detection(
    image_id: str,
    raster_path: Path,
    detector: Any,
    confidence_threshold: float,
    min_area_m2: float,
    aoi_geojson: dict | None = None,
    analysis_profile: str = "balanced",
    filter_vegetation: bool = True,
    regularize_polygons: bool = True,
    progress_callback: Callable[[int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[list[dict], dict]:
    """
    Seamless semantic segmentation pipeline using 2D Hann-windowed probability blending across
    overlapping tiles. Eliminates tile-boundary cuts completely and runs fast on CPU via ONNX.
    """
    started_monotonic = time.monotonic()
    configure_numba_threads(settings.detector_cpu_threads)
    profile = resolve_analysis_profile(analysis_profile)

    try:
        active_raster = ensure_visual_raster(image_id, raster_path)
    except Exception as exc:
        logger.warning("Falling back to original raster for semantic detection on %s: %s", image_id, exc)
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

    # Align physical FOV & GSD with DETECTOR_TARGET_GSD_M (default 0.20 m/px) and model input_size (512)
    base_target_gsd = max(0.05, float(settings.detector_target_gsd_m))
    detector_tile_size = int(getattr(detector, "input_size", 512) or 512)
    if profile.name == "fast":
        target_gsd = max(0.24, round(base_target_gsd * 1.2, 4))
        sem_tile_size = detector_tile_size
        use_tta = False
        prob_threshold = max(0.25, min(0.85, float(confidence_threshold) + 0.08))
    elif profile.name == "high_precision":
        target_gsd = min(0.16, round(base_target_gsd * 0.8, 4))
        sem_tile_size = detector_tile_size
        use_tta = True
        prob_threshold = max(0.20, min(0.80, float(confidence_threshold) + 0.12))
    else:
        target_gsd = base_target_gsd
        sem_tile_size = detector_tile_size
        use_tta = False
        prob_threshold = max(0.25, min(0.85, float(confidence_threshold) + 0.10))

    if native_gsd_m < target_gsd:
        scale_factor = native_gsd_m / target_gsd
        max_orig_dim = max(full_width, full_height)
        if max_orig_dim >= 384 and (max_orig_dim * scale_factor) < 384.0:
            scale_factor = 384.0 / float(max_orig_dim)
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

    sem_overlap = sem_tile_size // 3
    sem_stride = max(64, sem_tile_size - sem_overlap)

    tiles_processed = 0
    tiles_skipped = 0
    regularized_count = 0

    def _make_summary(total_roofs: int, total_area_m2: float, cancelled: bool = False) -> dict[str, Any]:
        elapsed = round(time.monotonic() - started_monotonic, 1)
        summary: dict[str, Any] = {
            "analysis_profile": profile.name,
            "analysis_profile_label": profile.label,
            "engine": "semantic_onnx",
            "tta_enabled": use_tta,
            "prob_threshold": round(prob_threshold, 2),
            "total_roofs": total_roofs,
            "total_area_m2": round(float(total_area_m2), 2),
            "tiles_processed": tiles_processed,
            "tiles_skipped": tiles_skipped,
            "vegetation_filtered": 0,
            "seam_fragments_dropped": 0,
            "regularized_count": regularized_count,
            "sam_refined_count": 0,
            "aoi_applied": aoi_poly_4326 is not None,
            "scales_m": [round(effective_gsd_m, 4)],
            "effective_gsd_m": round(float(effective_gsd_m), 4),
            "native_gsd_m": round(float(native_gsd_m), 4),
            "model_name": detector.model_name,
            "model_version": detector.model_version,
            "device": detector.device_label,
            "elapsed_seconds": elapsed,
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
                meters_per_unit = float(linear_factor) if linear_factor and linear_factor > 0 else 1.0
            except Exception:
                meters_per_unit = 1.0
        else:
            meters_per_unit = 111320.0
        simplify_tol = SIMPLIFY_TOLERANCE_METERS / max(meters_per_unit, 1e-6)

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
            # Pad ROI by 32 px for clean context around AOI edges before clipping
            grid_col_min = max(0, int(math.floor(min(cols))) - 32)
            grid_row_min = max(0, int(math.floor(min(rows))) - 32)
            grid_col_max = min(eff_w, int(math.ceil(max(cols))) + 32)
            grid_row_max = min(eff_h, int(math.ceil(max(rows))) + 32)

        roi_w = grid_col_max - grid_col_min
        roi_h = grid_row_max - grid_row_min
        if roi_w <= 0 or roi_h <= 0:
            if progress_callback:
                progress_callback(92)
            return [], _make_summary(0, 0.0)

        col_slices = _build_sliding_offsets(grid_col_min, grid_col_max, sem_tile_size, sem_stride)
        row_slices = _build_sliding_offsets(grid_row_min, grid_row_max, sem_tile_size, sem_stride)
        windows_grid = [
            (col0, row0, tw, th)
            for row0, th in row_slices
            for col0, tw in col_slices
        ]
        total_tiles = len(windows_grid)

        prob_acc = np.zeros((roi_h, roi_w), dtype=np.float32)
        weight_acc = np.zeros((roi_h, roi_w), dtype=np.float32)
        weight_cache: dict[tuple[int, int], np.ndarray] = {}

        collar_src = (
            rasterio.open(collar_mask_path)
            if collar_mask_path is not None and collar_color != "none" and collar_mask_path.exists()
            else None
        )

        try:
            for tile_idx, (col0, row0, tw, th) in enumerate(windows_grid, start=1):
                if cancel_check and cancel_check():
                    return [], _make_summary(0, 0.0, cancelled=True)

                native_win = Window(
                    col_off=col0 * sx,
                    row_off=row0 * sy,
                    width=tw * sx,
                    height=th * sy,
                ).intersection(Window(0, 0, open_src.width, open_src.height))
                if native_win.width <= 0 or native_win.height <= 0:
                    tiles_skipped += 1
                    continue

                rgb = open_src.read(
                    rgb_bands,
                    window=native_win,
                    out_shape=(3, th, tw),
                    resampling=Resampling.bilinear,
                )
                if alpha_band is not None:
                    alpha = open_src.read(
                        alpha_band,
                        window=native_win,
                        out_shape=(th, tw),
                        resampling=Resampling.nearest,
                    )
                    if alpha.dtype != np.uint8:
                        alpha = np.where(alpha > 0, 255, 0).astype(np.uint8)
                else:
                    alpha = open_src.read_masks(
                        rgb_bands[0],
                        window=native_win,
                        out_shape=(th, tw),
                        resampling=Resampling.nearest,
                    )

                rgb_u8 = _normalize_to_uint8(rgb, alpha > 0)

                if collar_src is not None and collar_color != "none":
                    msx = collar_src.width / float(eff_w)
                    msy = collar_src.height / float(eff_h)
                    mask_win = Window(
                        col_off=col0 * msx,
                        row_off=row0 * msy,
                        width=tw * msx,
                        height=th * msy,
                    )
                    trimap = collar_src.read(
                        1,
                        window=mask_win,
                        out_shape=(th, tw),
                        resampling=Resampling.nearest,
                        boundless=True,
                        fill_value=0,
                    )
                    alpha = _apply_trimap_to_alpha(rgb_u8, alpha, trimap, collar_color)

                rgb_hwc, valid_mask = prepare_tile_rgb_hwc(rgb_u8, alpha, MIN_VALID_TILE_PIXEL_RATIO)
                if rgb_hwc is None or valid_mask is None:
                    tiles_skipped += 1
                    if progress_callback:
                        pct = 15 + int(round((tile_idx / float(total_tiles)) * 68.0))
                        progress_callback(pct)
                    continue

                prob_tile = detector.predict_probability_tile(rgb_hwc, tta=use_tta)
                tiles_processed += 1

                w2d = weight_cache.get((th, tw))
                if w2d is None:
                    w2d = _build_hann_weight_2d(th, tw)
                    weight_cache[(th, tw)] = w2d

                ly0 = row0 - grid_row_min
                lx0 = col0 - grid_col_min
                accumulate_semantic_tile(
                    prob_acc=prob_acc,
                    weight_acc=weight_acc,
                    prob_tile=prob_tile,
                    w2d=w2d,
                    valid_mask=valid_mask,
                    rgb_hwc=rgb_hwc,
                    ly0=ly0,
                    lx0=lx0,
                    filter_vegetation=filter_vegetation,
                    veg_exg_threshold=VEG_EXG_THRESHOLD,
                    veg_min_green_margin=VEG_MIN_GREEN_MARGIN,
                )

                if progress_callback:
                    pct = 15 + int(round((tile_idx / float(total_tiles)) * 68.0))
                    progress_callback(pct)
        finally:
            if collar_src is not None:
                collar_src.close()

        if cancel_check and cancel_check():
            return [], _make_summary(0, 0.0, cancelled=True)

        bin_mask = finalize_prob_and_mask_inplace(prob_acc, weight_acc, prob_threshold)
        prob_global = prob_acc

        # Morphological cleanup: remove isolated 1-2 px speckles & close tiny pinholes
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        bin_mask = cv2.morphologyEx(bin_mask, cv2.MORPH_OPEN, kernel)
        bin_mask = cv2.morphologyEx(bin_mask, cv2.MORPH_CLOSE, kernel)

        if progress_callback:
            progress_callback(88)

        roi_transform = eff_transform * Affine.translation(grid_col_min, grid_row_min)
        inv_roi_transform = ~roi_transform

        results: list[dict[str, Any]] = []
        if np.any(bin_mask):
            for geom_dict, val in rasterio_shapes(bin_mask, mask=bin_mask == 1, transform=roi_transform):
                if val != 1:
                    continue
                poly_native = _repair_to_largest_polygon(shape(geom_dict))
                if poly_native is None:
                    continue

                # Estimate mean roof probability inside polygon bounding box
                minx, miny, maxx, maxy = poly_native.bounds
                c0, r0 = inv_roi_transform * (minx, maxy)
                c1, r1 = inv_roi_transform * (maxx, miny)
                ix0 = max(0, int(math.floor(min(c0, c1))))
                ix1 = min(roi_w, int(math.ceil(max(c0, c1))))
                iy0 = max(0, int(math.floor(min(r0, r1))))
                iy1 = min(roi_h, int(math.ceil(max(r0, r1))))
                conf = mean_masked_prob(prob_global, bin_mask, iy0, iy1, ix0, ix1, prob_threshold)

                was_regularized = False
                if regularize_polygons:
                    poly_native, was_regularized = _regularize_building_polygon(
                        poly_native,
                        meters_per_unit=meters_per_unit,
                    )
                    if was_regularized:
                        regularized_count += 1
                elif simplify_tol > 0:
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

                results.append(
                    {
                        "geometry": poly_4326,
                        "confidence": round(min(1.0, max(0.0, conf)), 4),
                        "area_m2": area_m2,
                        "perimeter_m": perimeter_m,
                        "properties": {
                            "class_name": "roof",
                            "engine": "semantic_onnx",
                            "regularized": was_regularized,
                        },
                    }
                )

    results.sort(key=lambda item: item["area_m2"], reverse=True)
    if progress_callback:
        progress_callback(95)

    total_area_m2 = sum(item["area_m2"] for item in results)
    return results, _make_summary(len(results), total_area_m2)


def run_tiled_roof_detection(
    image_id: str,
    raster_path: Path,
    detector: RoofDetector,
    confidence_threshold: float,
    min_area_m2: float,
    aoi_geojson: dict | None = None,
    analysis_profile: str = "balanced",
    filter_vegetation: bool = True,
    regularize_polygons: bool = True,
    progress_callback: Callable[[int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[list[dict], dict]:
    """
    Execute memory-safe tiled roof segmentation over a GeoTIFF/COG raster.
    Automatically uses seamless Hann-windowed probability blending for semantic ONNX models,
    or instance-segmentation sliding windows with cross-tile NMS for YOLO models.
    """
    if hasattr(detector, "predict_probability_tile"):
        return _run_semantic_tiled_detection(
            image_id=image_id,
            raster_path=raster_path,
            detector=detector,
            confidence_threshold=confidence_threshold,
            min_area_m2=min_area_m2,
            aoi_geojson=aoi_geojson,
            analysis_profile=analysis_profile,
            filter_vegetation=filter_vegetation,
            regularize_polygons=regularize_polygons,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
        )

    started_monotonic = time.monotonic()
    configure_numba_threads(settings.detector_cpu_threads)
    profile = resolve_analysis_profile(analysis_profile)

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

    # Deduplicate effective GSD passes (avoid duplicate passes when image is already coarser than target)
    pass_specs: list[tuple[float, float, int, int, int | None]] = []
    seen_dims: set[tuple[int, int]] = set()
    for target_gsd in profile.target_gsd_scales:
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
        if (eff_w, eff_h) in seen_dims:
            continue
        seen_dims.add((eff_w, eff_h))
        effective_gsd_m = native_gsd_m / scale_factor
        downsample_ratio = 1.0 / scale_factor
        ovr_idx = (
            max((idx for idx, factor in enumerate(overviews) if factor <= downsample_ratio), default=None)
            if downsample_ratio >= 2.0 and overviews
            else None
        )
        pass_specs.append((scale_factor, effective_gsd_m, eff_w, eff_h, ovr_idx))

    tile_size = max(128, int(settings.detector_tile_size))
    overlap = max(0, min(int(settings.detector_tile_overlap), tile_size // 2))
    stride = max(64, tile_size - overlap)

    tiles_processed = 0
    tiles_skipped = 0
    vegetation_filtered = 0
    seam_fragments_dropped = 0
    regularized_candidates = 0
    sam_refined_candidates = 0
    candidates: list[dict[str, Any]] = []

    def _make_summary(total_roofs: int, total_area_m2: float, cancelled: bool = False) -> dict[str, Any]:
        elapsed = round(time.monotonic() - started_monotonic, 1)
        summary: dict[str, Any] = {
            "analysis_profile": profile.name,
            "analysis_profile_label": profile.label,
            "total_roofs": total_roofs,
            "total_area_m2": round(float(total_area_m2), 2),
            "tiles_processed": tiles_processed,
            "tiles_skipped": tiles_skipped,
            "vegetation_filtered": vegetation_filtered,
            "seam_fragments_dropped": seam_fragments_dropped,
            "regularized_count": regularized_candidates,
            "sam_refined_count": sam_refined_candidates,
            "aoi_applied": aoi_poly_4326 is not None,
            "scales_m": [round(spec[1], 4) for spec in pass_specs],
            "effective_gsd_m": round(float(pass_specs[0][1]), 4) if pass_specs else round(native_gsd_m, 4),
            "native_gsd_m": round(float(native_gsd_m), 4),
            "model_name": detector.model_name,
            "model_version": detector.model_version,
            "device": detector.device_label,
            "elapsed_seconds": elapsed,
        }
        if cancelled:
            summary["cancelled"] = True
        return summary

    # Pre-plan windows across all scale passes so progress bar is smooth from 15% to 88%
    planned_passes: list[dict[str, Any]] = []
    grand_total_tiles = 0

    for pass_idx, (scale_factor, effective_gsd_m, eff_w, eff_h, ovr_idx) in enumerate(pass_specs):
        open_kwargs: dict[str, Any] = {"overview_level": ovr_idx} if ovr_idx is not None else {}
        with rasterio.open(active_raster, **open_kwargs) as open_src:
            sx = open_src.width / float(eff_w)
            sy = open_src.height / float(eff_h)
            eff_transform = open_src.transform * Affine.scale(sx, sy)
            inv_eff_transform = ~eff_transform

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
                windows_grid: list[tuple[int, int, int, int]] = []
            else:
                col_slices = _build_sliding_offsets(grid_col_min, grid_col_max, tile_size, stride)
                row_slices = _build_sliding_offsets(grid_row_min, grid_row_max, tile_size, stride)
                windows_grid = [
                    (col0, row0, tile_w, tile_h)
                    for row0, tile_h in row_slices
                    for col0, tile_w in col_slices
                ]

        planned_passes.append(
            {
                "pass_idx": pass_idx,
                "eff_w": eff_w,
                "eff_h": eff_h,
                "ovr_idx": ovr_idx,
                "grid_bounds": (grid_col_min, grid_row_min, grid_col_max, grid_row_max),
                "windows": windows_grid,
                # Run MobileSAM only on the finest scale pass to avoid redundant work
                "use_sam": profile.use_sam_refiner and (pass_idx == 0),
            }
        )
        grand_total_tiles += len(windows_grid)

    if grand_total_tiles == 0:
        if progress_callback:
            progress_callback(90)
        return [], _make_summary(0, 0.0)

    collar_src = (
        rasterio.open(collar_mask_path)
        if collar_mask_path is not None and collar_color != "none" and collar_mask_path.exists()
        else None
    )

    completed_tiles = 0
    try:
        for pinfo in planned_passes:
            pass_idx = pinfo["pass_idx"]
            eff_w = pinfo["eff_w"]
            eff_h = pinfo["eff_h"]
            ovr_idx = pinfo["ovr_idx"]
            grid_col_min, grid_row_min, grid_col_max, grid_row_max = pinfo["grid_bounds"]
            windows_grid = pinfo["windows"]
            use_sam_pass = bool(pinfo["use_sam"])

            if not windows_grid:
                continue

            open_kwargs = {"overview_level": ovr_idx} if ovr_idx is not None else {}
            with rasterio.open(active_raster, **open_kwargs) as open_src:
                rgb_bands, alpha_band = _select_rgb_bands(open_src)
                sx = open_src.width / float(eff_w)
                sy = open_src.height / float(eff_h)
                to_4326 = Transformer.from_crs(open_src.crs, "EPSG:4326", always_xy=True)

                if open_src.crs.is_projected:
                    try:
                        _, linear_factor = open_src.crs.linear_units_factor
                        meters_per_unit = float(linear_factor) if linear_factor and linear_factor > 0 else 1.0
                    except Exception:
                        meters_per_unit = 1.0
                else:
                    meters_per_unit = 111320.0
                simplify_tol = SIMPLIFY_TOLERANCE_METERS / max(meters_per_unit, 1e-6)

                for tile_idx, (col0, row0, tile_w, tile_h) in enumerate(windows_grid, start=1):
                    if cancel_check and cancel_check():
                        return [], _make_summary(0, 0.0, cancelled=True)

                    completed_tiles += 1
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
                            pct = 15 + int(round((completed_tiles / float(grand_total_tiles)) * 73.0))
                            progress_callback(pct)
                        continue

                    rgb_hwc = np.transpose(rgb_u8, (1, 2, 0)).copy()
                    if not np.all(valid_mask):
                        rgb_hwc[~valid_mask] = 0

                    tile_detections = detector.detect_tile(
                        rgb_hwc,
                        confidence_threshold,
                        refine_with_sam=use_sam_pass,
                    )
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

                        if filter_vegetation and _is_vegetation_polygon(det.polygon_px, rgb_hwc, valid_mask):
                            vegetation_filtered += 1
                            continue

                        if _is_discardable_seam_fragment(
                            det.polygon_px,
                            col0=col0,
                            row0=row0,
                            tile_w=tile_w,
                            tile_h=tile_h,
                            grid_col_min=grid_col_min,
                            grid_row_min=grid_row_min,
                            grid_col_max=grid_col_max,
                            grid_row_max=grid_row_max,
                            overlap_px=overlap,
                        ):
                            seam_fragments_dropped += 1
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
                        was_regularized = False
                        if regularize_polygons:
                            poly_native, was_regularized = _regularize_building_polygon(
                                poly_native,
                                meters_per_unit=meters_per_unit,
                            )
                            if was_regularized:
                                regularized_candidates += 1
                        elif simplify_tol > 0:
                            poly_native = poly_native.simplify(simplify_tol, preserve_topology=True)

                        if det.refined_by_sam:
                            sam_refined_candidates += 1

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
                                "tile_key": f"p{pass_idx}-t{tile_idx}",
                                "touches_seam": touches_seam,
                                "refined_by_sam": det.refined_by_sam,
                                "regularized": was_regularized,
                            }
                        )

                    if progress_callback:
                        pct = 15 + int(round((completed_tiles / float(grand_total_tiles)) * 73.0))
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
        progress_callback(94)

    total_area_m2 = sum(item["area_m2"] for item in deduped)
    return deduped, _make_summary(len(deduped), total_area_m2)
