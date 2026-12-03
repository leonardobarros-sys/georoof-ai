import math
from pathlib import Path
import rasterio
from rasterio.warp import transform_bounds
from shapely.geometry import box, mapping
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

            res_x, res_y = abs(float(src.res[0])), abs(float(src.res[1]))
            unit = "graus" if src.crs.is_geographic else "unidade_do_crs"
            if src.crs.is_projected:
                linear_unit = str(src.crs.linear_units).lower()
                unit = "metros" if ("metre" in linear_unit or "meter" in linear_unit) else str(src.crs.linear_units)

            dtype = str(src.dtypes[0]) if src.dtypes else None
            raw_nodata = src.nodata
            nodata_value = (
                float(raw_nodata)
                if raw_nodata is not None and math.isfinite(float(raw_nodata))
                else None
            )

            structure_tags = src.tags(ns="IMAGE_STRUCTURE") or {}
            has_overviews = bool(src.count >= 1 and len(src.overviews(1)) > 0)
            is_cog = bool(
                structure_tags.get("LAYOUT", "").upper() == "COG"
                or (src.is_tiled and has_overviews)
            )

            resolution_meters_approx: float | None = None
            if unit == "metros":
                resolution_meters_approx = round((res_x + res_y) / 2.0, 6)
            elif src.crs.is_projected:
                try:
                    _, factor = src.crs.linear_units_factor
                    if factor and factor > 0:
                        resolution_meters_approx = round(((res_x + res_y) / 2.0) * float(factor), 6)
                except Exception:
                    resolution_meters_approx = None

            return {
                "width": int(src.width),
                "height": int(src.height),
                "band_count": int(src.count),
                "crs": src.crs.to_string(),
                "bounds_native": native,
                "resolution_x": res_x,
                "resolution_y": res_y,
                "resolution_unit": unit,
                "dtype": dtype,
                "nodata_value": nodata_value,
                "is_cog": is_cog,
                "resolution_meters_approx": resolution_meters_approx,
                "footprint": footprint_wkt,
                "footprint_geojson": mapping(footprint_shape),
            }
    except RasterValidationError:
        raise
    except Exception as exc:
        raise RasterValidationError(f"Não foi possível ler o raster: {exc}")
