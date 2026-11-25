from pathlib import Path
import rasterio
from rasterio.warp import transform_bounds
from shapely.geometry import box, mapping
from shapely import wkt
from geoalchemy2.shape import from_shape

class RasterValidationError(ValueError):
    pass

def inspect_geotiff(path: Path) -> dict:
    try:
        with rasterio.open(path) as src:
            if src.driver != "GTiff":
                raise RasterValidationError("O arquivo não é um GeoTIFF válido.")
            if src.crs is None:
                raise RasterValidationError("GeoTIFF sem CRS definido. Georreferencie o arquivo antes do envio.")
            if src.width <= 0 or src.height <= 0 or src.count <= 0:
                raise RasterValidationError("Raster possui dimensões ou bandas inválidas.")

            bounds = src.bounds
            native = {
                "left": float(bounds.left),
                "bottom": float(bounds.bottom),
                "right": float(bounds.right),
                "top": float(bounds.top),
            }
            try:
                west, south, east, north = transform_bounds(
                    src.crs, "EPSG:4326", *bounds, densify_pts=21
                )
            except Exception as exc:
                raise RasterValidationError(f"Não foi possível transformar os limites para EPSG:4326: {exc}")

            if not all(map(lambda v: abs(v) < 1e9, [west, south, east, north])):
                raise RasterValidationError("Extensão geográfica inválida.")

            footprint_shape = box(west, south, east, north)
            footprint_wkt = from_shape(footprint_shape, srid=4326)

            res_x, res_y = src.res
            unit = "graus" if src.crs.is_geographic else "unidade_do_crs"
            if src.crs.is_projected:
                unit = "metros" if "metre" in str(src.crs.linear_units).lower() or "meter" in str(src.crs.linear_units).lower() else str(src.crs.linear_units)

            return {
                "width": int(src.width),
                "height": int(src.height),
                "band_count": int(src.count),
                "crs": src.crs.to_string(),
                "bounds_native": native,
                "resolution_x": abs(float(res_x)),
                "resolution_y": abs(float(res_y)),
                "resolution_unit": unit,
                "footprint": footprint_wkt,
                "footprint_geojson": mapping(footprint_shape),
            }
    except RasterValidationError:
        raise
    except Exception as exc:
        raise RasterValidationError(f"Não foi possível ler o raster: {exc}")
