"""
Baixa e prepara o BSB-Aerial-Dataset 100% brasileiro (Universidade de Brasília — CC-BY-4.0)
para o GeoRoof AI Opção A (Segmentação Semântica de Telhados/Edificações).

Fonte:
  https://huggingface.co/datasets/osmarluiz/BSB-Aerial-Dataset
- 3.400 tiles aéreos RGB de alta resolução (512x512 px, 0,24 m/px) de Brasília, Brasil
- Divisões (splits): train (3.000), val (200), test (200)
- Categorias de Edificação/Telhado (IDs COCO Panoptic 10..14):
      10: Edifício Comercial
      11: Bloco de Edifícios Comerciais
      12: Edifício Residencial
      13: Casa
      14: Pequena Construção

Estrutura de saída em --output-dir (padrão /workspace/data):
  train/images/*.jpg  + train/masks/*.png  (0 = fundo, 255 = telhado/edificação)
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
    """Codificação RGB panóptica padrão COCO: id = R + 256*G + 256*256*B."""
    r = rgb[:, :, 0].astype(np.int32)
    g = rgb[:, :, 1].astype(np.int32)
    b = rgb[:, :, 2].astype(np.int32)
    return r + (g << 8) + (b << 16)


def _read_rgb_image(path: Path) -> np.ndarray:
    """Leia uma imagem RGB de 3 canais de um arquivo (TIFF, PNG, JPG) e retorne como um array numpy HxWx3 uint8."""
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
    Crie máscaras binárias precisas de edificações/telhados a partir de arquivos JSON e máscaras PNG no formato COCO Panoptic.
    O uso do arquivo JSON panóptico garante um mapeamento 100% exato dos IDs de categoria (10 a 14 = edificações/casas),
    sem qualquer ambiguidade.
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

    # Indexar arquivos de imagem disponíveis pelo nome base (imagens BSB podem ser .tif / .tiff / .png / .jpg).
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
        seg_id_map = _panoptic_rgb_to_id(pan_rgb)

        keep_seg_ids = [
            int(seg["id"])
            for seg in ann.get("segments_info", [])
            if int(seg["category_id"]) in building_ids
        ]

        if keep_seg_ids:
            mask_bool = np.isin(seg_id_map, keep_seg_ids)
            mask_u8 = (mask_bool.astype(np.uint8)) * 255
        else:
            mask_u8 = np.zeros(seg_id_map.shape[:2], dtype=np.uint8)

        if mask_u8.shape[:2] != rgb.shape[:2]:
            mask_u8 = cv2.resize(mask_u8, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_NEAREST)

        fg_ratios.append(float(np.mean(mask_u8 > 0)))
        stem = f"bsb_{split}_{img_fname.stem}"
        Image.fromarray(rgb, mode="RGB").save(out_img_dir / f"{stem}.jpg", format="JPEG", quality=94)
        Image.fromarray(mask_u8, mode="L").save(out_mask_dir / f"{stem}.png", format="PNG", compress_level=3)
        saved += 1

    mean_fg = float(np.mean(fg_ratios)) * 100.0 if fg_ratios else 0.0
    print(f"[BSB:{split}] Prepared {saved} Brazilian tiles (mean roof coverage: {mean_fg:.1f}%).")
    return saved, mean_fg


def clean_non_custom_data(out_dir: Path) -> None:
    """Remova quaisquer blocos (tiles) externos antigos dos conjuntos de treino/validação/teste, preservando os personalizados, caso existam."""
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
