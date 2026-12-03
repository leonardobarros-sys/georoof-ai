"""
Export reviewed roof polygons ('approved', 'edited', 'manual', and 'rejected' for Hard Negative Mining)
from GeoRoof AI's PostGIS database paired with cropped GeoTIFF tiles into training/data/custom/.

Masks are saved as RGB PNGs matching download_datasets.py:
  - Channel R (0): eroded interior of each valid building instance (3x3, 1 iter; keeps original if < 16 px)
  - Channel G (1): instance border (dilate(3x3) - eroded)
  - Channel B (2): zeroed
Rejected polygons are centered into hard-negative tiles whose mask only rasterizes valid roofs
(zero/background over the rejected false positive) and are never discarded when empty.

Usage (inside training container connected to georoof network):
  python export_postgis_dataset.py --database-url postgresql://georoof:change_this_password@db:5432/georoof \
      --output-dir /workspace/data/custom --tile-size 512 --target-gsd 0.20
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
import psycopg2
from pyproj import Geod, Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely import STRtree, wkt as shapely_wkt
from shapely.geometry import box as shapely_box
from shapely.ops import transform as shapely_transform

_WGS84_GEOD = Geod(ellps="WGS84")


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
        return max(((res_x + res_y) / 2.0) * factor, 1e-4)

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


def _read_tile_rgb_hwc(src: rasterio.DatasetReader, win: Window, tile_size: int) -> np.ndarray:
    """Read a tile window as contiguous (tile_size, tile_size, 3) uint8 RGB."""
    bands = [1, 2, 3] if src.count >= 3 else [1, 1, 1]
    rgb = src.read(
        bands,
        window=win,
        out_shape=(3, tile_size, tile_size),
        resampling=Resampling.bilinear,
        boundless=True,
        fill_value=0,
    )
    if rgb.dtype != np.uint8:
        rgb_f = np.nan_to_num(rgb.astype(np.float32), nan=0.0, posinf=255.0, neginf=0.0)
        max_val = float(rgb_f.max())
        if 0.0 < max_val <= 1.05:
            rgb_f *= 255.0
        elif max_val > 255.0:
            p2, p98 = np.percentile(rgb_f, [2, 98])
            if p98 > p2:
                rgb_f = (rgb_f - p2) * (255.0 / (p98 - p2))
        rgb = np.clip(rgb_f, 0.0, 255.0).astype(np.uint8)
    return np.ascontiguousarray(np.transpose(rgb, (1, 2, 0)))


def export_from_postgis(
    database_url: str,
    output_dir: Path,
    tile_size: int = 512,
    target_gsd: float = 0.20,
    val_fraction: float = 0.2,
) -> None:
    conn = psycopg2.connect(database_url.replace("postgresql+psycopg2://", "postgresql://"))
    cur = conn.cursor()
    cur.execute(
        """
        SELECT i.id, i.file_path, i.original_filename, ST_AsText(p.geometry), p.review_status
        FROM roof_polygons p
        JOIN images i ON i.id = p.image_id
        WHERE p.review_status IN ('approved', 'edited', 'rejected') OR p.source = 'manual'
        ORDER BY i.id, p.created_at
        """
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if not rows:
        print("[INFO] Nenhum polígono revisado encontrado no PostGIS ainda.")
        return

    by_image: dict[str, tuple[Path, list, list]] = {}
    for img_id, file_path, _fname, geom_wkt, status in rows:
        key = str(img_id)
        if key not in by_image:
            by_image[key] = (Path(file_path), [], [])
        geom = shapely_wkt.loads(geom_wkt)
        if status == "rejected":
            by_image[key][2].append(geom)
        else:
            by_image[key][1].append(geom)

    for split in ("train", "val"):
        (output_dir / split / "images").mkdir(parents=True, exist_ok=True)
        (output_dir / split / "masks").mkdir(parents=True, exist_ok=True)

    exported_pos = 0
    exported_neg = 0
    kernel = np.ones((3, 3), np.uint8)
    val_stride = max(1, int(round(1.0 / val_fraction)))

    for img_id, (raster_path, valid_4326, rejected_4326) in by_image.items():
        if not raster_path.exists():
            print(f"[WARN] Raster não encontrado em {raster_path}; pulando.")
            continue

        with rasterio.open(raster_path) as src:
            if src.crs is None:
                print(f"[WARN] Raster sem CRS em {raster_path}; pulando.")
                continue

            to_native = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            valid_native = [shapely_transform(to_native.transform, p) for p in valid_4326]
            rejected_native = [shapely_transform(to_native.transform, p) for p in rejected_4326]
            valid_tree = STRtree(valid_native) if valid_native else None
            centers = valid_native + rejected_native

            native_gsd = _compute_native_gsd_meters(src)
            scale = min(1.0, native_gsd / target_gsd) if target_gsd > 0 else 1.0
            eff_w = max(tile_size, int(round(src.width * scale)))
            eff_h = max(tile_size, int(round(src.height * scale)))
            sx = src.width / float(eff_w)
            sy = src.height / float(eff_h)
            eff_transform = src.transform * Affine.scale(sx, sy)
            inv_eff = ~eff_transform

            for idx, poly in enumerate(centers):
                is_hard_neg = idx >= len(valid_native)
                centroid = poly.centroid
                cx, cy = inv_eff * (centroid.x, centroid.y)

                col0 = max(0, min(eff_w - tile_size, int(round(cx - tile_size / 2.0))))
                row0 = max(0, min(eff_h - tile_size, int(round(cy - tile_size / 2.0))))

                win = Window(
                    col_off=col0 * sx,
                    row_off=row0 * sy,
                    width=tile_size * sx,
                    height=tile_size * sy,
                )
                rgb_hwc = _read_tile_rgb_hwc(src, win, tile_size)
                tile_transform = eff_transform * Affine.translation(col0, row0)
                inv_tile = ~tile_transform

                # Spatial extent of the tile in native CRS for fast STRtree filtering
                x_tl, y_tl = tile_transform * (0.0, 0.0)
                x_br, y_br = tile_transform * (float(tile_size), float(tile_size))
                tile_box = shapely_box(
                    min(x_tl, x_br),
                    min(y_tl, y_br),
                    max(x_tl, x_br),
                    max(y_tl, y_br),
                )

                body_mask = np.zeros((tile_size, tile_size), dtype=np.uint8)
                border_mask = np.zeros((tile_size, tile_size), dtype=np.uint8)

                if valid_tree is not None:
                    for hit_idx in valid_tree.query(tile_box, predicate="intersects"):
                        vp = valid_native[int(hit_idx)]
                        bminx, bminy, bmaxx, bmaxy = vp.bounds
                        c0, r0 = inv_tile * (bminx, bmaxy)
                        c1, r1 = inv_tile * (bmaxx, bminy)
                        px0 = max(0, int(math.floor(min(c0, c1))) - 2)
                        py0 = max(0, int(math.floor(min(r0, r1))) - 2)
                        px1 = min(tile_size, int(math.ceil(max(c0, c1))) + 2)
                        py1 = min(tile_size, int(math.ceil(max(r0, r1))) + 2)
                        if px1 <= px0 or py1 <= py0:
                            continue

                        sub_transform = tile_transform * Affine.translation(px0, py0)
                        inst = rasterize(
                            [(vp, 255)],
                            out_shape=(py1 - py0, px1 - px0),
                            transform=sub_transform,
                            fill=0,
                            dtype=np.uint8,
                        )
                        if not np.any(inst):
                            continue
                        eroded = cv2.erode(inst, kernel, iterations=1)
                        if np.count_nonzero(eroded) < 16:
                            eroded = inst
                        border = cv2.subtract(cv2.dilate(inst, kernel, iterations=1), eroded)

                        body_slice = body_mask[py0:py1, px0:px1]
                        border_slice = border_mask[py0:py1, px0:px1]
                        np.maximum(body_slice, eroded, out=body_slice)
                        np.maximum(border_slice, border, out=border_slice)

                if not is_hard_neg and np.count_nonzero(body_mask) < 64:
                    continue

                mask_rgb = np.stack([body_mask, border_mask, np.zeros_like(body_mask)], axis=-1)
                split = "val" if (idx % val_stride == 0) else "train"
                tag = "neg" if is_hard_neg else "pos"
                stem = f"postgis_{img_id[:8]}_{tag}_{idx:05d}"
                Image.fromarray(rgb_hwc, mode="RGB").save(
                    output_dir / split / "images" / f"{stem}.jpg", format="JPEG", quality=94
                )
                Image.fromarray(mask_rgb, mode="RGB").save(
                    output_dir / split / "masks" / f"{stem}.png", format="PNG", compress_level=3
                )
                if is_hard_neg:
                    exported_neg += 1
                else:
                    exported_pos += 1

    print(
        f"[DONE] Exportados {exported_pos + exported_neg} recortes revisados do PostGIS "
        f"(positivos={exported_pos}, hard_negatives={exported_neg}) para {output_dir}."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Export reviewed PostGIS roofs for fine-tuning.")
    parser.add_argument(
        "--database-url",
        default="postgresql://georoof:change_this_password@db:5432/georoof",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("/workspace/data/custom"))
    parser.add_argument("--tile-size", type=int, default=512)
    parser.add_argument("--target-gsd", type=float, default=0.20)
    args = parser.parse_args()
    export_from_postgis(args.database_url, args.output_dir, args.tile_size, args.target_gsd)


if __name__ == "__main__":
    main()
