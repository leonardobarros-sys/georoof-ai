"""
Export reviewed roof polygons ('approved', 'edited', or 'manual') from GeoRoof AI's PostGIS
database paired with cropped GeoTIFF tiles into training/data/custom/ for Brazilian fine-tuning.

Usage (inside training container connected to georoof network):
  python export_postgis_dataset.py --database-url postgresql://georoof:change_this_password@db:5432/georoof \
      --output-dir /workspace/data/custom --tile-size 512 --target-gsd 0.15
"""
from __future__ import annotations

import argparse
from pathlib import Path
import numpy as np
from PIL import Image
import psycopg2
from pyproj import Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely import wkt as shapely_wkt
from shapely.ops import transform as shapely_transform


def export_from_postgis(
    database_url: str,
    output_dir: Path,
    tile_size: int = 512,
    target_gsd: float = 0.15,
    val_fraction: float = 0.2,
) -> None:
    conn = psycopg2.connect(database_url.replace("postgresql+psycopg2://", "postgresql://"))
    cur = conn.cursor()
    cur.execute(
        """
        SELECT i.id, i.file_path, i.original_filename, ST_AsText(p.geometry)
        FROM roof_polygons p
        JOIN images i ON i.id = p.image_id
        WHERE p.review_status IN ('approved', 'edited') OR p.source = 'manual'
        ORDER BY i.id, p.created_at
        """
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if not rows:
        print("[INFO] Nenhum polígono aprovado/editado/manual encontrado no PostGIS ainda.")
        return

    by_image: dict[str, tuple[Path, list]] = {}
    for img_id, file_path, _fname, geom_wkt in rows:
        key = str(img_id)
        if key not in by_image:
            by_image[key] = (Path(file_path), [])
        by_image[key][1].append(shapely_wkt.loads(geom_wkt))

    for split in ("train", "val"):
        (output_dir / split / "images").mkdir(parents=True, exist_ok=True)
        (output_dir / split / "masks").mkdir(parents=True, exist_ok=True)

    exported = 0
    for img_id, (raster_path, polys_4326) in by_image.items():
        if not raster_path.exists():
            print(f"[WARN] Raster não encontrado em {raster_path}; pulando.")
            continue

        with rasterio.open(raster_path) as src:
            to_native = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            polys_native = [shapely_transform(to_native.transform, p) for p in polys_4326]

            native_gsd = (abs(float(src.res[0])) + abs(float(src.res[1]))) / 2.0
            scale = min(1.0, native_gsd / target_gsd) if src.crs.is_projected else 1.0
            eff_w = max(tile_size, int(round(src.width * scale)))
            eff_h = max(tile_size, int(round(src.height * scale)))
            sx = src.width / float(eff_w)
            sy = src.height / float(eff_h)
            eff_transform = src.transform * Affine.scale(sx, sy)
            inv_eff = ~eff_transform

            # Crop centered around each reviewed roof cluster
            for idx, poly in enumerate(polys_native):
                cx, cy = poly.centroid.x, poly.centroid.y
                col_c, row_c = inv_eff * (cx, cy)
                col0 = int(max(0, min(eff_w - tile_size, round(col_c - tile_size / 2.0))))
                row0 = int(max(0, min(eff_h - tile_size, round(row_c - tile_size / 2.0))))

                win = Window(col0 * sx, row0 * sy, tile_size * sx, tile_size * sy)
                rgb = src.read(
                    [1, 2, 3] if src.count >= 3 else [1, 1, 1],
                    window=win,
                    out_shape=(3, tile_size, tile_size),
                    resampling=Resampling.bilinear,
                )
                rgb_hwc = np.transpose(np.clip(rgb, 0, 255).astype(np.uint8), (1, 2, 0))
                tile_transform = rasterio.windows.transform(win, src.transform) * Affine.scale(
                    win.width / float(tile_size), win.height / float(tile_size)
                )

                mask = rasterize(
                    [(p, 255) for p in polys_native],
                    out_shape=(tile_size, tile_size),
                    transform=tile_transform,
                    fill=0,
                    dtype=np.uint8,
                )
                if np.count_nonzero(mask) < 64:
                    continue

                split = "val" if (idx % max(1, int(round(1.0 / val_fraction))) == 0) else "train"
                stem = f"postgis_{img_id[:8]}_{idx:05d}"
                Image.fromarray(rgb_hwc, mode="RGB").save(
                    output_dir / split / "images" / f"{stem}.jpg", format="JPEG", quality=94
                )
                Image.fromarray(mask, mode="L").save(
                    output_dir / split / "masks" / f"{stem}.png", format="PNG", compress_level=3
                )
                exported += 1

    print(f"[DONE] Exportados {exported} recortes revisados do PostGIS para {output_dir}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export reviewed PostGIS roofs for fine-tuning.")
    parser.add_argument(
        "--database-url",
        default="postgresql://georoof:change_this_password@db:5432/georoof",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("/workspace/data/custom"))
    parser.add_argument("--tile-size", type=int, default=512)
    parser.add_argument("--target-gsd", type=float, default=0.15)
    args = parser.parse_args()
    export_from_postgis(args.database_url, args.output_dir, args.tile_size, args.target_gsd)


if __name__ == "__main__":
    main()
