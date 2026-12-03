"""
Download and prepare the 100% Brazilian BSB-Aerial-Dataset (Universidade de Brasília — CC-BY-4.0)
for GeoRoof AI Option A (Semantic Roof/Building Segmentation).

Source:
  https://huggingface.co/datasets/osmarluiz/BSB-Aerial-Dataset
  - 3,400 high-resolution aerial RGB tiles (512x512 px, 0.24 m/px) from Brasília, Brazil
  - Splits: train (3,000), val (200), test (200)
  - Building/Roof categories (COCO Panoptic IDs 10..14):
      10: Comm. Building
      11: Comm. Building Block
      12: Res. Building
      13: House
      14: Small Construction

Output layout under --output-dir (default /workspace/data):
  train/images/*.jpg  + train/masks/*.png  (RGB: R=eroded interior, G=instance border, B=0)
  val/images/*.jpg    + val/masks/*.png
  test/images/*.jpg   + test/masks/*.png
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import urllib.request
import warnings
import zipfile
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
import rasterio
from rasterio.errors import NotGeoreferencedWarning
from tqdm import tqdm

try:
    from numba import njit, prange
    _HAS_NUMBA = True
except ImportError:
    _HAS_NUMBA = False

warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)

BSB_ZIP_URL = "https://huggingface.co/datasets/osmarluiz/BSB-Aerial-Dataset/resolve/main/bsb_dataset.zip"
BUILDING_CATEGORY_IDS = {10, 11, 12, 13, 14}
CHUNK_BYTES = 4 * 1024 * 1024


def download_zip(url: str, target_path: Path) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() and target_path.stat().st_size > 1_000_000_000:
        print(f"[BSB] Using cached archive {target_path} ({target_path.stat().st_size / 1e6:.1f} MB)")
        return target_path

    tmp_path = target_path.with_suffix(".zip.tmp")
    req = urllib.request.Request(url, headers={"User-Agent": "GeoRoof-AI/0.4.3"})
    print(f"[BSB] Downloading BSB-Aerial-Dataset (Brasil) from {url}...")
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        pbar = tqdm(total=total, unit="B", unit_scale=True, desc="BSB-Aerial-Dataset")
        with tmp_path.open("wb") as f:
            while True:
                chunk = resp.read(CHUNK_BYTES)
                if not chunk:
                    break
                f.write(chunk)
                pbar.update(len(chunk))
        pbar.close()

    os.replace(tmp_path, target_path)
    print(f"[BSB] Download complete: {target_path.stat().st_size / 1e6:.1f} MB")
    return target_path


def _panoptic_rgb_to_id(rgb: np.ndarray) -> np.ndarray:
    """Standard COCO Panoptic RGB encoding: id = R + 256*G + 256*256*B."""
    r = rgb[:, :, 0].astype(np.int32)
    g = rgb[:, :, 1].astype(np.int32)
    b = rgb[:, :, 2].astype(np.int32)
    return r + (g << 8) + (b << 16)


if _HAS_NUMBA:

    @njit(fastmath=True)
    def _binary_search_int32(sorted_ids: np.ndarray, target: int) -> int:
        lo = 0
        hi = sorted_ids.shape[0] - 1
        while lo <= hi:
            mid = (lo + hi) >> 1
            val = sorted_ids[mid]
            if val == target:
                return mid
            if val < target:
                lo = mid + 1
            else:
                hi = mid - 1
        return -1

    @njit(parallel=True, fastmath=True)
    def _decode_and_erode_instances_numba(
        pan_rgb: np.ndarray,
        sorted_keep_ids: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        h = pan_rgb.shape[0]
        w = pan_rgb.shape[1]
        idx_map = np.full((h, w), -1, dtype=np.int32)
        for y in prange(h):
            for x in range(w):
                sid = (
                    int(pan_rgb[y, x, 0])
                    + (int(pan_rgb[y, x, 1]) << 8)
                    + (int(pan_rgb[y, x, 2]) << 16)
                )
                idx_map[y, x] = _binary_search_int32(sorted_keep_ids, sid)

        raw_eroded = np.zeros((h, w), dtype=np.uint8)
        for y in prange(h):
            y0 = y - 1 if y > 0 else 0
            y1 = y + 1 if y + 1 < h else h - 1
            for x in range(w):
                k = idx_map[y, x]
                if k < 0:
                    continue
                x0 = x - 1 if x > 0 else 0
                x1 = x + 1 if x + 1 < w else w - 1
                all_match = True
                for ny in range(y0, y1 + 1):
                    for nx in range(x0, x1 + 1):
                        if idx_map[ny, nx] != k:
                            all_match = False
                            break
                    if not all_match:
                        break
                if all_match:
                    raw_eroded[y, x] = 1

        return idx_map, raw_eroded

    @njit(fastmath=True)
    def _count_eroded_per_instance_numba(
        idx_map: np.ndarray,
        raw_eroded: np.ndarray,
        num_instances: int,
    ) -> np.ndarray:
        counts = np.zeros(num_instances, dtype=np.int32)
        h = idx_map.shape[0]
        w = idx_map.shape[1]
        for y in range(h):
            for x in range(w):
                if raw_eroded[y, x] != 0:
                    counts[idx_map[y, x]] += 1
        return counts

    @njit(parallel=True, fastmath=True)
    def _assemble_body_border_rgb_numba(
        idx_map: np.ndarray,
        raw_eroded: np.ndarray,
        eroded_counts: np.ndarray,
        min_eroded_px: int,
    ) -> np.ndarray:
        h = idx_map.shape[0]
        w = idx_map.shape[1]
        mask_rgb = np.zeros((h, w, 3), dtype=np.uint8)

        for y in prange(h):
            y0 = y - 1 if y > 0 else 0
            y1 = y + 1 if y + 1 < h else h - 1
            for x in range(w):
                k = idx_map[y, x]
                is_body = k >= 0 and (raw_eroded[y, x] != 0 or eroded_counts[k] < min_eroded_px)
                if is_body:
                    mask_rgb[y, x, 0] = 255

                x0 = x - 1 if x > 0 else 0
                x1 = x + 1 if x + 1 < w else w - 1
                is_border = False
                for ny in range(y0, y1 + 1):
                    for nx in range(x0, x1 + 1):
                        nk = idx_map[ny, nx]
                        if nk >= 0 and not (is_body and nk == k):
                            is_border = True
                            break
                    if is_border:
                        break
                if is_border:
                    mask_rgb[y, x, 1] = 255

        return mask_rgb


def build_instance_body_border_mask(
    pan_rgb: np.ndarray,
    keep_seg_ids: list[int],
    min_eroded_px: int = 16,
) -> np.ndarray:
    """
    Build RGB (H, W, 3) instance-separated mask from a panoptic RGB tile:
      - Channel R (0): eroded interior per building instance (3x3, 1 iter; keeps original if < 16 px)
      - Channel G (1): instance border (dilate(3x3) - eroded) separating touching roofs
      - Channel B (2): zeroed

    Uses single-pass parallel Numba kernels (O(H*W), independent of instance count) when available,
    falling back to an exact per-instance OpenCV implementation otherwise.
    """
    h, w = pan_rgb.shape[:2]
    if not keep_seg_ids:
        return np.zeros((h, w, 3), dtype=np.uint8)

    if _HAS_NUMBA:
        sorted_ids = np.unique(np.asarray(keep_seg_ids, dtype=np.int32))
        idx_map, raw_eroded = _decode_and_erode_instances_numba(pan_rgb, sorted_ids)
        eroded_counts = _count_eroded_per_instance_numba(idx_map, raw_eroded, sorted_ids.shape[0])
        return _assemble_body_border_rgb_numba(idx_map, raw_eroded, eroded_counts, min_eroded_px)

    seg_id_map = _panoptic_rgb_to_id(pan_rgb)
    body_mask = np.zeros((h, w), dtype=np.uint8)
    border_mask = np.zeros((h, w), dtype=np.uint8)
    kernel = np.ones((3, 3), np.uint8)

    for sid in keep_seg_ids:
        inst = (seg_id_map == sid).astype(np.uint8) * 255
        eroded = cv2.erode(inst, kernel, iterations=1)
        if np.count_nonzero(eroded) < min_eroded_px:
            eroded = inst
        border = cv2.subtract(cv2.dilate(inst, kernel, iterations=1), eroded)
        body_mask = np.maximum(body_mask, eroded)
        border_mask = np.maximum(border_mask, border)

    return np.stack([body_mask, border_mask, np.zeros_like(body_mask)], axis=-1)


def _read_rgb_image(path: Path) -> np.ndarray:
    """Read 32-bit float TIFF or 8-bit PNG/JPG aerial tile cleanly into HxWx3 uint8 RGB."""
    if path.suffix.lower() in {".tif", ".tiff"}:
        with rasterio.open(path) as src:
            arr = src.read()
        if arr.ndim == 2:
            arr = np.stack([arr, arr, arr], axis=0)
        elif arr.shape[0] > 3:
            arr = arr[:3]
        elif arr.shape[0] == 1:
            arr = np.repeat(arr, 3, axis=0)
        arr_f = np.nan_to_num(arr.astype(np.float32), nan=0.0, posinf=255.0, neginf=0.0)
        if float(arr_f.max()) <= 1.05 and float(arr_f.max()) > 0.0:
            arr_f = arr_f * 255.0
        return np.transpose(np.clip(arr_f, 0.0, 255.0).astype(np.uint8), (1, 2, 0))

    with Image.open(path) as img:
        return np.asarray(img.convert("RGB"), dtype=np.uint8)


def _find_extracted_root(extract_dir: Path) -> Path:
    if (extract_dir / "annotations").exists():
        return extract_dir
    for child in extract_dir.iterdir():
        if child.is_dir() and (child / "annotations").exists():
            return child
    raise RuntimeError(f"Could not locate BSB annotations directory inside {extract_dir}")


def prepare_split_from_panoptic(
    bsb_root: Path,
    split: str,
    out_dir: Path,
) -> tuple[int, float]:
    """
    Build 2-channel RGB (R=eroded interior, G=instance border, B=0) building/roof masks
    from COCO Panoptic JSON + panoptic PNG masks.
    Using the panoptic JSON guarantees 100% exact category ID mapping (10..14 = buildings/houses)
    with zero ambiguity and clean separation between adjacent/attached roofs.
    """
    ann_path = bsb_root / "annotations" / f"panoptic_{split}.json"
    img_src_dir = bsb_root / f"image_{split}"
    pan_src_dir = bsb_root / f"panoptic_{split}"

    if not ann_path.exists():
        raise FileNotFoundError(f"Annotation JSON missing: {ann_path}")

    data = json.loads(ann_path.read_text(encoding="utf-8"))
    cats = {int(c["id"]): c["name"] for c in data.get("categories", [])}
    building_ids = {
        cid
        for cid, name in cats.items()
        if cid in BUILDING_CATEGORY_IDS
        or any(tok in name.lower() for tok in ("house", "building", "construction"))
    }
    print(
        f"[BSB:{split}] Roof/building categories selected: "
        f"{[(cid, cats.get(cid)) for cid in sorted(building_ids)]}"
    )

    images_by_id = {int(img["id"]): img for img in data.get("images", [])}
    annotations = data.get("annotations", [])

    out_img_dir = out_dir / split / "images"
    out_mask_dir = out_dir / split / "masks"
    out_img_dir.mkdir(parents=True, exist_ok=True)
    out_mask_dir.mkdir(parents=True, exist_ok=True)

    # Index available image files by stem (BSB images may be .tif / .tiff / .png / .jpg)
    img_files_by_stem = {p.stem: p for p in img_src_dir.iterdir() if p.is_file()}
    pan_files_by_stem = {p.stem: p for p in pan_src_dir.iterdir() if p.is_file()}

    saved = 0
    fg_ratios: list[float] = []

    for ann in tqdm(annotations, desc=f"BSB {split}", unit="tile"):
        img_id = int(ann["image_id"])
        img_meta = images_by_id.get(img_id)
        if not img_meta:
            continue

        img_fname = Path(img_meta["file_name"])
        pan_fname = Path(ann["file_name"])

        img_path = img_src_dir / img_fname.name
        if not img_path.exists():
            img_path = img_files_by_stem.get(img_fname.stem)
        pan_path = pan_src_dir / pan_fname.name
        if not pan_path.exists():
            pan_path = pan_files_by_stem.get(pan_fname.stem)

        if not img_path or not img_path.exists() or not pan_path or not pan_path.exists():
            continue

        rgb = _read_rgb_image(img_path)
        pan_rgb = _read_rgb_image(pan_path)

        keep_seg_ids = [
            int(seg["id"])
            for seg in ann.get("segments_info", [])
            if int(seg["category_id"]) in building_ids
        ]

        # RGB: R=interior erodido por instância, G=borda (dilate - eroded), B=0
        mask_rgb = build_instance_body_border_mask(pan_rgb, keep_seg_ids, min_eroded_px=16)

        if mask_rgb.shape[:2] != rgb.shape[:2]:
            mask_rgb = cv2.resize(mask_rgb, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_NEAREST)

        fg_ratios.append(float(np.mean(mask_rgb[:, :, 0] > 0)))
        stem = f"bsb_{split}_{img_fname.stem}"
        Image.fromarray(rgb, mode="RGB").save(out_img_dir / f"{stem}.jpg", format="JPEG", quality=94)
        Image.fromarray(mask_rgb, mode="RGB").save(out_mask_dir / f"{stem}.png", format="PNG", compress_level=3)
        saved += 1

    mean_fg = float(np.mean(fg_ratios)) * 100.0 if fg_ratios else 0.0
    print(f"[BSB:{split}] Prepared {saved} Brazilian tiles (mean roof coverage: {mean_fg:.1f}%).")
    return saved, mean_fg


def clean_non_custom_data(out_dir: Path) -> None:
    """Remove any old foreign tiles from train/val/test while preserving custom/ if present."""
    for split in ("train", "val", "test"):
        split_dir = out_dir / split
        if split_dir.exists():
            shutil.rmtree(split_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download and prepare 100% Brazilian BSB-Aerial-Dataset for GeoRoof AI."
    )
    parser.add_argument("--output-dir", type=Path, default=Path("/workspace/data"))
    parser.add_argument("--keep-zip", action="store_true", help="Keep raw zip after extraction")
    args = parser.parse_args()

    clean_non_custom_data(args.output_dir)

    raw_dir = args.output_dir / "raw"
    extract_dir = raw_dir / "bsb_extracted"
    zip_path = raw_dir / "bsb_dataset.zip"

    already_extracted = False
    if extract_dir.exists():
        try:
            _find_extracted_root(extract_dir)
            already_extracted = True
            print(f"[BSB] Reusing already-extracted dataset in {extract_dir}")
        except RuntimeError:
            already_extracted = False

    if not already_extracted:
        zip_path = download_zip(BSB_ZIP_URL, zip_path)
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        print(f"[BSB] Extracting required images & panoptic masks from {zip_path}...")
        wanted_prefixes = (
            "annotations/panoptic_",
            "image_train/",
            "image_val/",
            "image_test/",
            "panoptic_train/",
            "panoptic_val/",
            "panoptic_test/",
        )
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = [
                m
                for m in zf.namelist()
                if not m.endswith("/")
                and any(p in m for p in wanted_prefixes)
            ]
            for member in tqdm(members, desc="Extracting BSB", unit="file"):
                zf.extract(member, extract_dir)

    bsb_root = _find_extracted_root(extract_dir)

    counts: dict[str, int] = {}
    for split in ("train", "val", "test"):
        n, _ = prepare_split_from_panoptic(bsb_root, split, args.output_dir)
        counts[split] = n

    # Clean extracted temp directory to save disk space
    shutil.rmtree(extract_dir, ignore_errors=True)
    if not args.keep_zip:
        zip_path.unlink(missing_ok=True)

    print(
        f"\n[DONE] 100% Brazilian BSB-Aerial-Dataset ready at {args.output_dir}: "
        f"train={counts['train']}, val={counts['val']}, test={counts['test']}."
    )


if __name__ == "__main__":
    main()
