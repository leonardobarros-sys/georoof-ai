"""
CPU-focused Numba JIT kernels for hot pixel-level loops in GeoRoof AI's semantic
roof detection pipeline (preprocessing, logit postprocessing, ExG vegetation
suppression, Hann-windowed tile blending, and in-place probability finalization).

All functions fall back transparently to equivalent NumPy implementations if Numba
is unavailable in the current Python environment.
"""
from __future__ import annotations

import logging
import threading
import numpy as np

logger = logging.getLogger(__name__)

try:
    import numba
    from numba import njit, prange

    HAS_NUMBA = True
except ImportError:
    numba = None  # type: ignore[assignment]
    HAS_NUMBA = False

_threads_configured = False
_threads_lock = threading.Lock()


def configure_numba_threads(cpu_threads: int) -> None:
    """Align Numba worker threads with DETECTOR_CPU_THREADS without exceeding available cores."""
    global _threads_configured
    if not HAS_NUMBA or cpu_threads <= 0 or _threads_configured:
        return
    with _threads_lock:
        if _threads_configured:
            return
        try:
            max_threads = int(numba.config.NUMBA_NUM_THREADS)
            target = max(1, min(int(cpu_threads), max_threads))
            numba.set_num_threads(target)
        except Exception as exc:
            logger.debug("Could not set Numba thread count: %s", exc)
        _threads_configured = True


if HAS_NUMBA:

    @njit(parallel=True, fastmath=True)
    def _preprocess_rgb_to_nchw_numba(
        rgb_u8: np.ndarray,
        scale: np.ndarray,
        bias: np.ndarray,
    ) -> np.ndarray:
        h = rgb_u8.shape[0]
        w = rgb_u8.shape[1]
        out = np.empty((1, 3, h, w), dtype=np.float32)
        s0, s1, s2 = scale[0], scale[1], scale[2]
        b0, b1, b2 = bias[0], bias[1], bias[2]
        for y in prange(h):
            for x in range(w):
                out[0, 0, y, x] = np.float32(rgb_u8[y, x, 0]) * s0 + b0
                out[0, 1, y, x] = np.float32(rgb_u8[y, x, 1]) * s1 + b1
                out[0, 2, y, x] = np.float32(rgb_u8[y, x, 2]) * s2 + b2
        return out

    @njit(parallel=True, fastmath=True)
    def _postprocess_logits_2ch_numba(
        logits_chw: np.ndarray,
        border_weight: np.float32,
    ) -> np.ndarray:
        h = logits_chw.shape[1]
        w = logits_chw.shape[2]
        out = np.empty((h, w), dtype=np.float32)
        lo = np.float32(-30.0)
        hi = np.float32(30.0)
        zero = np.float32(0.0)
        one = np.float32(1.0)
        for y in prange(h):
            for x in range(w):
                lb = logits_chw[0, y, x]
                if lb < lo:
                    lb = lo
                elif lb > hi:
                    lb = hi
                pb = one / (one + np.exp(-lb))

                le = logits_chw[1, y, x]
                if le < lo:
                    le = lo
                elif le > hi:
                    le = hi
                pe = one / (one + np.exp(-le))

                val = pb - border_weight * pe
                if val < zero:
                    val = zero
                elif val > one:
                    val = one
                out[y, x] = val
        return out

    @njit(parallel=True, fastmath=True)
    def _postprocess_logits_1ch_numba(logits_hw: np.ndarray) -> np.ndarray:
        h = logits_hw.shape[0]
        w = logits_hw.shape[1]
        out = np.empty((h, w), dtype=np.float32)
        lo = np.float32(-30.0)
        hi = np.float32(30.0)
        one = np.float32(1.0)
        for y in prange(h):
            for x in range(w):
                v = logits_hw[y, x]
                if v < lo:
                    v = lo
                elif v > hi:
                    v = hi
                out[y, x] = one / (one + np.exp(-v))
        return out

    @njit(parallel=True, fastmath=True)
    def _chw_to_masked_hwc_numba(
        rgb_u8: np.ndarray,
        alpha: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        h = alpha.shape[0]
        w = alpha.shape[1]
        rgb_hwc = np.empty((h, w, 3), dtype=np.uint8)
        valid_mask = np.empty((h, w), dtype=np.bool_)
        for y in prange(h):
            for x in range(w):
                if alpha[y, x] > 0:
                    valid_mask[y, x] = True
                    rgb_hwc[y, x, 0] = rgb_u8[0, y, x]
                    rgb_hwc[y, x, 1] = rgb_u8[1, y, x]
                    rgb_hwc[y, x, 2] = rgb_u8[2, y, x]
                else:
                    valid_mask[y, x] = False
                    rgb_hwc[y, x, 0] = 0
                    rgb_hwc[y, x, 1] = 0
                    rgb_hwc[y, x, 2] = 0
        return rgb_hwc, valid_mask

    @njit(parallel=True, fastmath=True)
    def _compute_vegetation_mask_numba(
        rgb_hwc: np.ndarray,
        exg_threshold: np.float32,
        min_green_margin: np.float32,
    ) -> np.ndarray:
        h = rgb_hwc.shape[0]
        w = rgb_hwc.shape[1]
        veg = np.empty((h, w), dtype=np.bool_)
        inv_255 = np.float32(1.0 / 255.0)
        eps = np.float32(1e-6)
        two = np.float32(2.0)
        for y in prange(h):
            for x in range(w):
                r = np.float32(rgb_hwc[y, x, 0]) * inv_255
                g = np.float32(rgb_hwc[y, x, 1]) * inv_255
                b = np.float32(rgb_hwc[y, x, 2]) * inv_255
                total = r + g + b + eps
                exg = (two * g - r - b) / total
                veg[y, x] = (
                    exg > exg_threshold
                    and g > r + min_green_margin
                    and g > b + min_green_margin
                )
        return veg

    @njit(parallel=True, fastmath=True)
    def _accumulate_semantic_tile_numba(
        prob_acc: np.ndarray,
        weight_acc: np.ndarray,
        prob_tile: np.ndarray,
        w2d: np.ndarray,
        valid_mask: np.ndarray,
        rgb_hwc: np.ndarray,
        ly0: int,
        lx0: int,
        filter_vegetation: bool,
        veg_exg_threshold: np.float32,
        veg_min_green_margin: np.float32,
    ) -> None:
        th = prob_tile.shape[0]
        tw = prob_tile.shape[1]
        inv_255 = np.float32(1.0 / 255.0)
        eps = np.float32(1e-6)
        two = np.float32(2.0)
        veg_scale = np.float32(0.15)
        for y in prange(th):
            ay = ly0 + y
            for x in range(tw):
                if not valid_mask[y, x]:
                    continue
                p = prob_tile[y, x]
                if filter_vegetation:
                    r = np.float32(rgb_hwc[y, x, 0]) * inv_255
                    g = np.float32(rgb_hwc[y, x, 1]) * inv_255
                    b = np.float32(rgb_hwc[y, x, 2]) * inv_255
                    total = r + g + b + eps
                    exg = (two * g - r - b) / total
                    if (
                        exg > veg_exg_threshold
                        and g > r + veg_min_green_margin
                        and g > b + veg_min_green_margin
                    ):
                        p = p * veg_scale
                w = w2d[y, x]
                ax = lx0 + x
                prob_acc[ay, ax] += p * w
                weight_acc[ay, ax] += w

    @njit(parallel=True, fastmath=True)
    def _finalize_prob_and_mask_inplace_numba(
        prob_acc: np.ndarray,
        weight_acc: np.ndarray,
        prob_threshold: np.float32,
    ) -> np.ndarray:
        h = prob_acc.shape[0]
        w = prob_acc.shape[1]
        bin_mask = np.empty((h, w), dtype=np.uint8)
        min_w = np.float32(1e-5)
        zero = np.float32(0.0)
        for y in prange(h):
            for x in range(w):
                wt = weight_acc[y, x]
                if wt > min_w:
                    p = prob_acc[y, x] / wt
                    prob_acc[y, x] = p
                    bin_mask[y, x] = 1 if p >= prob_threshold else 0
                else:
                    prob_acc[y, x] = zero
                    bin_mask[y, x] = 0
        return bin_mask

    @njit(fastmath=True)
    def _mean_masked_prob_numba(
        prob_global: np.ndarray,
        bin_mask: np.ndarray,
        iy0: int,
        iy1: int,
        ix0: int,
        ix1: int,
        fallback: float,
    ) -> float:
        total = 0.0
        count = 0
        for y in range(iy0, iy1):
            for x in range(ix0, ix1):
                if bin_mask[y, x] == 1:
                    total += float(prob_global[y, x])
                    count += 1
        if count > 0:
            return total / float(count)
        return fallback


def preprocess_rgb_to_nchw(
    rgb_u8: np.ndarray,
    scale: np.ndarray,
    bias: np.ndarray,
) -> np.ndarray:
    """Fused uint8 HWC -> normalized float32 (1, 3, H, W) NCHW without intermediate arrays."""
    if HAS_NUMBA:
        return _preprocess_rgb_to_nchw_numba(rgb_u8, scale, bias)
    x = rgb_u8.astype(np.float32)
    x *= scale
    x += bias
    return np.ascontiguousarray(np.transpose(x, (2, 0, 1))[np.newaxis, ...], dtype=np.float32)


def postprocess_logits_to_prob(
    logits: np.ndarray,
    border_weight: float = 0.85,
) -> np.ndarray:
    """
    Apply sigmoid to ONNX logits[0] and separate attached buildings for 2-channel models:
      - 2+ channels (0=body, 1=border): clip(sigmoid(body) - 0.85 * sigmoid(border), 0, 1)
      - 1 channel (legacy): sigmoid(logits)
    """
    logits0 = np.asarray(logits[0], dtype=np.float32)
    if logits0.ndim == 3 and logits0.shape[0] >= 2:
        if HAS_NUMBA:
            return _postprocess_logits_2ch_numba(logits0, np.float32(border_weight))
        clipped = np.clip(logits0[:2], -30.0, 30.0)
        probs = (1.0 / (1.0 + np.exp(-clipped))).astype(np.float32)
        return np.clip(probs[0] - np.float32(border_weight) * probs[1], 0.0, 1.0).astype(np.float32)

    logits2d = np.squeeze(logits0)
    if HAS_NUMBA and logits2d.ndim == 2:
        return _postprocess_logits_1ch_numba(logits2d)
    clipped = np.clip(logits2d, -30.0, 30.0)
    return (1.0 / (1.0 + np.exp(-clipped))).astype(np.float32)


def prepare_tile_rgb_hwc(
    rgb_u8: np.ndarray,
    alpha: np.ndarray,
    min_valid_ratio: float,
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """
    Validate tile coverage from alpha and convert CHW uint8 -> masked HWC uint8 in a single pass.
    Returns (None, None) early without allocating HWC if valid pixel ratio < min_valid_ratio.
    """
    total_px = int(alpha.shape[0]) * int(alpha.shape[1])
    if total_px <= 0:
        return None, None

    if HAS_NUMBA:
        valid_count = int(np.count_nonzero(alpha))
        if (float(valid_count) / float(total_px)) < min_valid_ratio:
            return None, None
        return _chw_to_masked_hwc_numba(rgb_u8, alpha)

    valid_mask = alpha > 0
    if float(np.mean(valid_mask)) < min_valid_ratio:
        return None, None
    rgb_hwc = np.transpose(rgb_u8, (1, 2, 0)).copy()
    if not np.all(valid_mask):
        rgb_hwc[~valid_mask] = 0
    return rgb_hwc, valid_mask


def compute_vegetation_pixel_mask(
    rgb_hwc: np.ndarray,
    exg_threshold: float,
    min_green_margin: float,
) -> np.ndarray:
    """Return boolean HxW mask of bright green vegetation pixels via normalized Excess Green (ExG)."""
    if HAS_NUMBA:
        return _compute_vegetation_mask_numba(
            rgb_hwc,
            np.float32(exg_threshold),
            np.float32(min_green_margin),
        )
    rgb_f = rgb_hwc.astype(np.float32) / 255.0
    r = rgb_f[:, :, 0]
    g = rgb_f[:, :, 1]
    b = rgb_f[:, :, 2]
    total = r + g + b + 1e-6
    exg = (2.0 * g - r - b) / total
    return (exg > exg_threshold) & (g > r + min_green_margin) & (g > b + min_green_margin)


def accumulate_semantic_tile(
    prob_acc: np.ndarray,
    weight_acc: np.ndarray,
    prob_tile: np.ndarray,
    w2d: np.ndarray,
    valid_mask: np.ndarray,
    rgb_hwc: np.ndarray,
    ly0: int,
    lx0: int,
    filter_vegetation: bool,
    veg_exg_threshold: float,
    veg_min_green_margin: float,
) -> None:
    """
    Fused per-tile ExG vegetation suppression + valid-pixel gating + 2D Hann-window accumulation
    directly into global prob_acc and weight_acc buffers with zero intermediate allocations.
    """
    if HAS_NUMBA:
        _accumulate_semantic_tile_numba(
            prob_acc,
            weight_acc,
            prob_tile,
            w2d,
            valid_mask,
            rgb_hwc,
            ly0,
            lx0,
            filter_vegetation,
            np.float32(veg_exg_threshold),
            np.float32(veg_min_green_margin),
        )
        return

    th, tw = prob_tile.shape[:2]
    if filter_vegetation:
        veg_mask = compute_vegetation_pixel_mask(rgb_hwc, veg_exg_threshold, veg_min_green_margin)
        prob_tile = np.where(veg_mask, prob_tile * np.float32(0.15), prob_tile)

    tile_w_eff = w2d * valid_mask.astype(np.float32)
    prob_acc[ly0 : ly0 + th, lx0 : lx0 + tw] += prob_tile * tile_w_eff
    weight_acc[ly0 : ly0 + th, lx0 : lx0 + tw] += tile_w_eff


def finalize_prob_and_mask_inplace(
    prob_acc: np.ndarray,
    weight_acc: np.ndarray,
    prob_threshold: float,
) -> np.ndarray:
    """
    Normalize prob_acc in-place (preserving float32 instead of upcasting to float64)
    and return binary uint8 mask (prob >= prob_threshold) in a single pass.
    """
    if HAS_NUMBA:
        return _finalize_prob_and_mask_inplace_numba(
            prob_acc,
            weight_acc,
            np.float32(prob_threshold),
        )
    valid = weight_acc > np.float32(1e-5)
    np.divide(prob_acc, weight_acc, out=prob_acc, where=valid)
    prob_acc[~valid] = np.float32(0.0)
    return (prob_acc >= np.float32(prob_threshold)).astype(np.uint8)


def mean_masked_prob(
    prob_global: np.ndarray,
    bin_mask: np.ndarray,
    iy0: int,
    iy1: int,
    ix0: int,
    ix1: int,
    fallback: float,
) -> float:
    """Compute mean probability over foreground pixels inside [iy0:iy1, ix0:ix1] without copying."""
    if iy1 <= iy0 or ix1 <= ix0:
        return fallback
    if HAS_NUMBA:
        return float(_mean_masked_prob_numba(prob_global, bin_mask, iy0, iy1, ix0, ix1, fallback))
    sub_prob = prob_global[iy0:iy1, ix0:ix1]
    sub_bin = bin_mask[iy0:iy1, ix0:ix1]
    fg_vals = sub_prob[sub_bin == 1]
    return float(np.mean(fg_vals)) if fg_vals.size > 0 else fallback
