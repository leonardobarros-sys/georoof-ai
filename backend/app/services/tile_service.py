import hashlib
import io
import math
import subprocess
import threading
from pathlib import Path
import mercantile
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import rasterio
from rasterio.enums import ColorInterp, MaskFlags, Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.warp import calculate_default_transform, transform_bounds
from app.core.config import settings

WEB_MERCATOR_CRS = "EPSG:3857"
WEB_MERCATOR_RES_Z0 = 156543.03392804097
TILE_SIZE = 256
COLLAR_MASK_MAX_DIM = 2048
WHITE_COLLAR_THRESHOLD = 240
BLACK_COLLAR_THRESHOLD = 14
TRIM_VERSION = "v3"

_locks_guard = threading.Lock()
_image_locks: dict[str, threading.Lock] = {}
_bounds_cache: dict[str, tuple[float, float, float, float, float, tuple[int, ...]]] = {}
_collar_cache: dict[str, tuple[Path | None, str]] = {}


def _get_lock(image_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _image_locks.get(image_id)
        if lock is None:
            lock = threading.Lock()
            _image_locks[image_id] = lock
        return lock


def get_derived_dir(image_id: str) -> Path:
    path = Path(settings.storage_dir) / "derived" / str(image_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_visual_cog_path(image_id: str) -> Path:
    return get_derived_dir(image_id) / "visual_cog.tif"


def get_collar_mask_path(image_id: str) -> Path:
    return get_derived_dir(image_id) / "collar_mask.tif"


def get_preview_path(image_id: str, trim_collar: bool = True) -> Path:
    suffix = "trimmed" if trim_collar else "raw"
    return get_derived_dir(image_id) / f"preview_{suffix}_{TRIM_VERSION}.png"


def _select_rgb_bands(src: rasterio.DatasetReader) -> tuple[list[int], int | None]:
    """Selecionar até 3 bandas RGB e o índice da banda alfa opcional (1-based)."""
    colorinterp = list(src.colorinterp)
    alpha_band = None
    for idx, ci in enumerate(colorinterp, start=1):
        if ci == ColorInterp.alpha:
            alpha_band = idx
            break

    if src.count == 1:
        return [1, 1, 1], None
    if src.count == 2:
        if alpha_band == 2:
            return [1, 1, 1], 2
        return [1, 1, 1], None

    red = green = blue = None
    for idx, ci in enumerate(colorinterp, start=1):
        if ci == ColorInterp.red and red is None:
            red = idx
        elif ci == ColorInterp.green and green is None:
            green = idx
        elif ci == ColorInterp.blue and blue is None:
            blue = idx

    if red and green and blue:
        return [red, green, blue], alpha_band
    if src.count == 4 and alpha_band == 4:
        return [1, 2, 3], 4
    return [1, 2, 3], alpha_band


def _is_ready_visual_cog(src: rasterio.DatasetReader) -> bool:
    """Retornar True se o arquivo de origem já for um COG RGB/RGBA de 8 bits com overviews."""
    if src.count not in (3, 4):
        return False
    if not src.dtypes or src.dtypes[0] != "uint8":
        return False
    if src.count == 4:
        ci = list(src.colorinterp)
        if ColorInterp.alpha not in ci:
            return False

    structure_tags = src.tags(ns="IMAGE_STRUCTURE") or {}
    is_cog_layout = structure_tags.get("LAYOUT", "").upper() == "COG"
    has_overviews = len(src.overviews(1)) > 0
    return bool(is_cog_layout or (src.is_tiled and has_overviews))


def _compute_band_stretch(src: rasterio.DatasetReader, band_idx: int) -> tuple[float, float]:
    """Calcular limites robustos de contraste de 2%-98% usando uma amostra decimada de baixo consumo de RAM."""
    scale = max(src.width, src.height) / 1024.0
    if scale > 1.0:
        out_h = max(1, int(round(src.height / scale)))
        out_w = max(1, int(round(src.width / scale)))
    else:
        out_h, out_w = src.height, src.width

    sample = src.read(band_idx, out_shape=(out_h, out_w), resampling=Resampling.nearest).astype(np.float64)
    mask = src.read_masks(band_idx, out_shape=(out_h, out_w), resampling=Resampling.nearest) > 0
    valid = sample[mask & np.isfinite(sample)]
    if src.nodata is not None and math.isfinite(float(src.nodata)):
        valid = valid[valid != float(src.nodata)]

    if valid.size == 0:
        return 0.0, 255.0

    p2, p98 = np.percentile(valid, [2, 98])
    if p98 <= p2:
        vmin, vmax = float(valid.min()), float(valid.max())
        if vmax <= vmin:
            return vmin, vmin + 1.0
        return vmin, vmax
    return float(p2), float(p98)


def ensure_visual_raster(image_id: str, source_path: Path) -> Path:
    """
   Garantir que um Cloud Optimized GeoTIFF RGB/RGBA de 8 bits otimizado com overviews esteja disponível
    para geração rápida de tiles XYZ e pré-visualizações, sem modificar o GeoTIFF original.
    """
    if not source_path.exists():
        raise FileNotFoundError(f"Arquivo raster não encontrado: {source_path}")

    derived_cog = get_visual_cog_path(image_id)
    if derived_cog.exists():
        return derived_cog

    with rasterio.open(source_path) as src:
        if _is_ready_visual_cog(src):
            return source_path

    lock = _get_lock(image_id)
    with lock:
        if derived_cog.exists():
            return derived_cog

        with rasterio.open(source_path) as src:
            if _is_ready_visual_cog(src):
                return source_path

            rgb_bands, alpha_band = _select_rgb_bands(src)
            is_uint8 = bool(src.dtypes and src.dtypes[0] == "uint8")
            has_nodata = src.nodata is not None and math.isfinite(float(src.nodata))

            cmd = [
                "gdal_translate",
                "-of",
                "COG",
                "-co",
                "COMPRESS=DEFLATE",
                "-co",
                "OVERVIEWS=IGNORE_EXISTING",
                "-co",
                "RESAMPLING=BILINEAR",
                "-co",
                "BLOCKSIZE=256",
                "-co",
                "NUM_THREADS=ALL_CPUS",
            ]

            selected_bands = list(rgb_bands)
            if alpha_band is not None:
                selected_bands.append(alpha_band)

            for b in selected_bands:
                cmd.extend(["-b", str(b)])

            if not is_uint8:
                cmd.extend(["-ot", "Byte"])
                dst_min = 1 if has_nodata else 0
                for out_idx, src_band in enumerate(rgb_bands, start=1):
                    lo, hi = _compute_band_stretch(src, src_band)
                    cmd.extend([f"-scale_{out_idx}", f"{lo:.6f}", f"{hi:.6f}", str(dst_min), "255"])
                if alpha_band is not None:
                    alpha_idx = len(rgb_bands) + 1
                    lo_a, hi_a = _compute_band_stretch(src, alpha_band)
                    cmd.extend([f"-scale_{alpha_idx}", f"{lo_a:.6f}", f"{hi_a:.6f}", "0", "255"])
                elif has_nodata:
                    cmd.extend(["-a_nodata", "0"])
            elif has_nodata and alpha_band is None:
                cmd.extend(["-a_nodata", str(int(round(float(src.nodata))))])

            tmp_output = derived_cog.with_suffix(".tmp.tif")
            cmd.extend([str(source_path), str(tmp_output)])

        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            tmp_output.replace(derived_cog)
            _bounds_cache.pop(image_id, None)
            _collar_cache.pop(image_id, None)
            return derived_cog
        except Exception:
            tmp_output.unlink(missing_ok=True)
            return source_path


def _detect_collar_color(rgb: np.ndarray) -> str:
    """Detectar colar exterior uniforme quase branco ou quase preto ao longo do perímetro da imagem."""
    _, h, w = rgb.shape
    if h < 8 or w < 8:
        return "none"

    corners = np.stack([rgb[:, 0, 0], rgb[:, 0, -1], rgb[:, -1, 0], rgb[:, -1, -1]], axis=1)
    top = rgb[:, 0, :]
    bottom = rgb[:, -1, :]
    left = rgb[:, :, 0]
    right = rgb[:, :, -1]
    border = np.concatenate([top, bottom, left, right], axis=1)

    white_corners = int(np.sum(np.all(corners >= WHITE_COLLAR_THRESHOLD, axis=0)))
    white_ratio = float(np.mean(np.all(border >= WHITE_COLLAR_THRESHOLD, axis=0)))
    if white_corners >= 2 and white_ratio >= 0.15:
        return "white"

    black_corners = int(np.sum(np.all(corners <= BLACK_COLLAR_THRESHOLD, axis=0)))
    black_ratio = float(np.mean(np.all(border <= BLACK_COLLAR_THRESHOLD, axis=0)))
    if black_corners >= 2 and black_ratio >= 0.15:
        return "black"

    return "none"


def _build_collar_trimap(rgb: np.ndarray, collar_color: str) -> np.ndarray:
    """
    Construir um trimapa de 3 zonas usando preenchimento de borda conectada para que recursos internos brancos/preto
    (tais como telhados brancos) nunca sejam apagados:
      0   = colar exterior (sempre transparente)
      128 = faixa de transição fina ao longo da borda (refinada por pixel no zoom nativo)
      255 = interior garantido (sempre opaco)
    """
    _, h, w = rgb.shape
    if collar_color == "white":
        candidate = np.all(rgb >= WHITE_COLLAR_THRESHOLD, axis=0)
    else:
        candidate = np.all(rgb <= BLACK_COLLAR_THRESHOLD, axis=0)

    # Marcar pixels candidatos como (200,200,200) e pixels não candidatos como (255,255,255) no modo RGB
    # (O método ImageDraw.floodfill do Pillow exige tuplas RGB/RGBA em vez do modo L de 1 canal).
    val = np.where(candidate, 200, 255).astype(np.uint8)
    canvas = Image.fromarray(np.dstack([val, val, val]), mode="RGB")
    px = canvas.load()
    target = (200, 200, 200)
    fill = (1, 1, 1)

    for x in range(w):
        if px[x, 0] == target:
            ImageDraw.floodfill(canvas, (x, 0), fill)
        if px[x, h - 1] == target:
            ImageDraw.floodfill(canvas, (x, h - 1), fill)
    for y in range(h):
        if px[0, y] == target:
            ImageDraw.floodfill(canvas, (0, y), fill)
        if px[w - 1, y] == target:
            ImageDraw.floodfill(canvas, (w - 1, y), fill)

    flooded = np.array(canvas, dtype=np.uint8)[:, :, 0]
    # 0 = colar exterior conectado à borda; 255 = interior (incluindo telhados brancos internos)
    binary_valid = np.where(flooded == 1, 0, 255).astype(np.uint8)

    # Crie uma faixa de transição morfológica de aproximadamente 5 px ao redor do limite exato, para fins de refinamento em níveis de zoom elevados.
    pil_valid = Image.fromarray(binary_valid, mode="L")
    eroded = np.array(pil_valid.filter(ImageFilter.MinFilter(7)), dtype=np.uint8)
    dilated = np.array(pil_valid.filter(ImageFilter.MaxFilter(7)), dtype=np.uint8)

    trimap = np.full((h, w), 128, dtype=np.uint8)
    trimap[dilated == 0] = 0
    trimap[eroded == 255] = 255
    return trimap


def ensure_collar_mask(image_id: str, raster_path: Path) -> tuple[Path | None, str]:
    """
   Detectar e armazenar em cache um GeoTIFF de "trimap" de borda (collar trimap) de 3 zonas e tamanho reduzido (~40 KB) 
   quando um raster RGB apresentar uma borda retangular branca/preta não mascarada (comum em ortomosaicos JPEG YCbCr obtidos por drones).
    """
    cached = _collar_cache.get(image_id)
    if cached is not None:
        mask_p, color = cached
        if mask_p is None or mask_p.exists():
            return cached

    mask_path = get_collar_mask_path(image_id)
    if mask_path.exists():
        with rasterio.open(mask_path) as msrc:
            tags = msrc.tags() or {}
            if tags.get("TRIM_VERSION") == TRIM_VERSION:
                color = tags.get("COLLAR_COLOR", "none")
                res = (mask_path if color != "none" else None, color)
                _collar_cache[image_id] = res
                return res

    lock = _get_lock(f"{image_id}:collar")
    with lock:
        if mask_path.exists():
            with rasterio.open(mask_path) as msrc:
                tags = msrc.tags() or {}
                if tags.get("TRIM_VERSION") == TRIM_VERSION:
                    color = tags.get("COLLAR_COLOR", "none")
                    res = (mask_path if color != "none" else None, color)
                    _collar_cache[image_id] = res
                    return res

        with rasterio.open(raster_path) as src:
            rgb_bands, alpha_band = _select_rgb_bands(src)
            has_nodata = src.nodata is not None and math.isfinite(float(src.nodata))
            mask_flags = src.mask_flag_enums[0] if src.mask_flag_enums else []
            has_existing_mask = alpha_band is not None or has_nodata or (
                MaskFlags.all_valid not in mask_flags and len(mask_flags) > 0
            )
            if has_existing_mask or not src.dtypes or src.dtypes[0] != "uint8":
                _collar_cache[image_id] = (None, "none")
                return None, "none"

            scale = max(src.width, src.height) / float(COLLAR_MASK_MAX_DIM)
            if scale > 1.0:
                out_w = max(1, int(round(src.width / scale)))
                out_h = max(1, int(round(src.height / scale)))
            else:
                out_w, out_h = src.width, src.height

            rgb = src.read(rgb_bands, out_shape=(3, out_h, out_w), resampling=Resampling.nearest)
            collar_color = _detect_collar_color(rgb)
            if collar_color == "none":
                _collar_cache[image_id] = (None, "none")
                return None, "none"

            trimap = _build_collar_trimap(rgb, collar_color)
            mask_transform = from_bounds(*src.bounds, out_w, out_h)
            mask_crs = src.crs

        tmp_mask = mask_path.with_suffix(".tmp.tif")
        try:
            with rasterio.open(
                tmp_mask,
                "w",
                driver="GTiff",
                height=out_h,
                width=out_w,
                count=1,
                dtype="uint8",
                crs=mask_crs,
                transform=mask_transform,
                compress="DEFLATE",
                tiled=True,
                blockxsize=256,
                blockysize=256,
            ) as dst:
                dst.write(trimap, 1)
                dst.update_tags(COLLAR_COLOR=collar_color, TRIM_VERSION=TRIM_VERSION)
            tmp_mask.replace(mask_path)
            res = (mask_path, collar_color)
            _collar_cache[image_id] = res
            return res
        except Exception:
            tmp_mask.unlink(missing_ok=True)
            _collar_cache[image_id] = (None, "none")
            return None, "none"


def _apply_trimap_to_alpha(
    rgb_u8: np.ndarray, alpha: np.ndarray, trimap: np.ndarray, collar_color: str
) -> np.ndarray:
    """Aplique um trimapa de 3 zonas ao canal alfa, com refinamento de bordas com precisão de pixel."""
    out_alpha = alpha.copy()
    out_alpha[trimap == 0] = 0

    edge_zone = trimap == 128
    if np.any(edge_zone):
        if collar_color == "white":
            is_collar_px = (
                (rgb_u8[0] >= WHITE_COLLAR_THRESHOLD)
                & (rgb_u8[1] >= WHITE_COLLAR_THRESHOLD)
                & (rgb_u8[2] >= WHITE_COLLAR_THRESHOLD)
            )
        else:
            is_collar_px = (
                (rgb_u8[0] <= BLACK_COLLAR_THRESHOLD)
                & (rgb_u8[1] <= BLACK_COLLAR_THRESHOLD)
                & (rgb_u8[2] <= BLACK_COLLAR_THRESHOLD)
            )
        out_alpha[edge_zone & is_collar_px] = 0

    return out_alpha


def _get_mercator_bounds_and_res(
    image_id: str, raster_path: Path
) -> tuple[float, float, float, float, float, tuple[int, ...]]:
    cached = _bounds_cache.get(image_id)
    if cached is not None:
        return cached

    with rasterio.open(raster_path) as src:
        left, bottom, right, top = transform_bounds(src.crs, WEB_MERCATOR_CRS, *src.bounds, densify_pts=21)
        dst_transform, _, _ = calculate_default_transform(
            src.crs, WEB_MERCATOR_CRS, src.width, src.height, *src.bounds
        )
        res_m = max(abs(float(dst_transform.a)), abs(float(dst_transform.e)), 1e-4)
        overviews = tuple(src.overviews(1)) if src.count >= 1 else ()

    result = (float(left), float(bottom), float(right), float(top), res_m, overviews)
    _bounds_cache[image_id] = result
    return result


def compute_tile_metadata(image_id: str, source_path: Path) -> dict:
    """Compute WGS84 bounds, center, minzoom, and maxzoom for TileJSON and Leaflet."""
    raster_path = ensure_visual_raster(image_id, source_path)
    ensure_collar_mask(image_id, raster_path)
    with rasterio.open(raster_path) as src:
        west, south, east, north = transform_bounds(src.crs, "EPSG:4326", *src.bounds, densify_pts=21)

    left, bottom, right, top, res_m, _ = _get_mercator_bounds_and_res(image_id, raster_path)
    native_zoom = int(round(math.log2(WEB_MERCATOR_RES_Z0 / max(res_m, 1e-4))))
    maxzoom = max(0, min(23, native_zoom))

    span_m = max(right - left, top - bottom, 1.0)
    approx_fit_zoom = int(math.floor(math.log2((WEB_MERCATOR_RES_Z0 * TILE_SIZE) / span_m)))
    minzoom = max(0, min(maxzoom, approx_fit_zoom - 3))
    center_zoom = max(minzoom, min(maxzoom, approx_fit_zoom))

    return {
        "bounds": [float(west), float(south), float(east), float(north)],
        "center": [float((west + east) / 2.0), float((south + north) / 2.0), center_zoom],
        "minzoom": minzoom,
        "maxzoom": maxzoom,
        "tile_size": TILE_SIZE,
    }


def build_tilejson(image_id: str, source_path: Path, base_url: str, name: str) -> dict:
    meta = compute_tile_metadata(image_id, source_path)
    clean_base = base_url.rstrip("/")
    return {
        "tilejson": "3.0.0",
        "name": name,
        "scheme": "xyz",
        "tiles": [f"{clean_base}/api/images/{image_id}/tiles/{{z}}/{{x}}/{{y}}.png"],
        "bounds": meta["bounds"],
        "center": meta["center"],
        "minzoom": meta["minzoom"],
        "maxzoom": meta["maxzoom"],
        "tile_size": meta["tile_size"],
    }


def make_etag(image_id: str, source_path: Path, suffix: str) -> str:
    stat = source_path.stat()
    raw = f"{TRIM_VERSION}:{image_id}:{stat.st_size}:{stat.st_mtime_ns}:{suffix}".encode()
    return f'"{hashlib.sha1(raw).hexdigest()[:20]}"'


def _normalize_to_uint8(arr: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    if arr.dtype == np.uint8:
        return arr
    f = arr.astype(np.float32)
    out = np.zeros(arr.shape, dtype=np.uint8)
    for idx in range(f.shape[0]):
        band = f[idx]
        vals = band[valid_mask & np.isfinite(band)]
        if vals.size == 0:
            continue
        p2, p98 = np.percentile(vals, [2, 98])
        if p98 <= p2:
            p2, p98 = float(vals.min()), float(vals.max())
        if p98 <= p2:
            out[idx] = np.where(valid_mask, 128, 0).astype(np.uint8)
        else:
            scaled = np.clip((band - p2) / (p98 - p2), 0.0, 1.0) * 255.0
            out[idx] = np.where(valid_mask, scaled, 0).astype(np.uint8)
    return out


def get_or_create_preview_png(
    image_id: str, source_path: Path, max_size: int = 512, trim_collar: bool = True
) -> bytes:
    preview_file = get_preview_path(image_id, trim_collar=trim_collar)
    if preview_file.exists():
        return preview_file.read_bytes()

    raster_path = ensure_visual_raster(image_id, source_path)
    mask_path, collar_color = ensure_collar_mask(image_id, raster_path) if trim_collar else (None, "none")

    with rasterio.open(raster_path) as src:
        scale = max(src.width, src.height) / float(max_size)
        if scale > 1.0:
            out_w = max(1, int(round(src.width / scale)))
            out_h = max(1, int(round(src.height / scale)))
        else:
            out_w, out_h = src.width, src.height

        rgb_bands, alpha_band = _select_rgb_bands(src)
        rgb = src.read(rgb_bands, out_shape=(3, out_h, out_w), resampling=Resampling.bilinear)

        if alpha_band is not None:
            alpha = src.read(alpha_band, out_shape=(out_h, out_w), resampling=Resampling.nearest)
            if alpha.dtype != np.uint8:
                alpha = np.where(alpha > 0, 255, 0).astype(np.uint8)
        else:
            alpha = src.read_masks(rgb_bands[0], out_shape=(out_h, out_w), resampling=Resampling.nearest)

        valid_mask = alpha > 0
        rgb_u8 = _normalize_to_uint8(rgb, valid_mask)

        if mask_path is not None and collar_color != "none":
            with rasterio.open(mask_path) as msrc:
                trimap = msrc.read(1, out_shape=(out_h, out_w), resampling=Resampling.nearest)
            alpha = _apply_trimap_to_alpha(rgb_u8, alpha, trimap, collar_color)

        rgba = np.dstack([rgb_u8[0], rgb_u8[1], rgb_u8[2], alpha])

    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG", compress_level=4)
    png_bytes = buf.getvalue()

    tmp_preview = preview_file.with_suffix(".tmp.png")
    try:
        tmp_preview.write_bytes(png_bytes)
        tmp_preview.replace(preview_file)
    except OSError:
        tmp_preview.unlink(missing_ok=True)
    return png_bytes


def render_xyz_tile(
    image_id: str,
    source_path: Path,
    z: int,
    x: int,
    y: int,
    trim_collar: bool = True,
) -> bytes | None:
    """Gere um tile PNG RGBA de 256x256 no sistema XYZ e projeção EPSG:3857, ou retorne None caso esteja fora dos limites ou vazio."""
    if z < 0 or z > 24:
        return None
    max_tile = 1 << z
    if x < 0 or x >= max_tile or y < 0 or y >= max_tile:
        return None

    raster_path = ensure_visual_raster(image_id, source_path)
    r_left, r_bottom, r_right, r_top, native_res_m, overviews = _get_mercator_bounds_and_res(
        image_id, raster_path
    )
    t_bounds = mercantile.xy_bounds(x, y, z)

    if (
        t_bounds.right <= r_left
        or t_bounds.left >= r_right
        or t_bounds.top <= r_bottom
        or t_bounds.bottom >= r_top
    ):
        return None

    tile_transform = from_bounds(
        t_bounds.left,
        t_bounds.bottom,
        t_bounds.right,
        t_bounds.top,
        TILE_SIZE,
        TILE_SIZE,
    )

    trimap: np.ndarray | None = None
    collar_color = "none"
    if trim_collar:
        mask_path, collar_color = ensure_collar_mask(image_id, raster_path)
        if mask_path is not None and collar_color != "none":
            with rasterio.open(mask_path) as msrc:
                with WarpedVRT(
                    msrc,
                    crs=WEB_MERCATOR_CRS,
                    transform=tile_transform,
                    width=TILE_SIZE,
                    height=TILE_SIZE,
                    resampling=Resampling.nearest,
                    nodata=0,
                ) as mvrt:
                    trimap = mvrt.read(1)
            # Blocos de salto rápido que se encontram inteiramente na borda externa branca/preta!
            if not np.any(trimap):
                return None

    tile_res_m = (t_bounds.right - t_bounds.left) / float(TILE_SIZE)
    ratio = tile_res_m / max(native_res_m, 1e-4)
    ovr_idx = max((idx for idx, factor in enumerate(overviews) if factor <= ratio), default=None)
    open_kwargs = {"overview_level": ovr_idx} if ovr_idx is not None else {}

    with rasterio.open(raster_path, **open_kwargs) as src:
        rgb_bands, alpha_band = _select_rgb_bands(src)
        add_alpha = alpha_band is None

        with WarpedVRT(
            src,
            crs=WEB_MERCATOR_CRS,
            transform=tile_transform,
            width=TILE_SIZE,
            height=TILE_SIZE,
            resampling=Resampling.bilinear,
            add_alpha=add_alpha,
        ) as vrt:
            alpha_idx = alpha_band if alpha_band is not None else vrt.count
            read_indexes = [*rgb_bands, alpha_idx]
            data = vrt.read(indexes=read_indexes)

        alpha = data[3]
        if alpha.dtype != np.uint8:
            alpha = np.where(alpha > 0, 255, 0).astype(np.uint8)
        if not np.any(alpha):
            return None

        rgb_u8 = _normalize_to_uint8(data[:3], alpha > 0)
        if trimap is not None and collar_color != "none":
            alpha = _apply_trimap_to_alpha(rgb_u8, alpha, trimap, collar_color)
            if not np.any(alpha):
                return None

        rgba = np.dstack([rgb_u8[0], rgb_u8[1], rgb_u8[2], alpha])

    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG", compress_level=3)
    return buf.getvalue()
