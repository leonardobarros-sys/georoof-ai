"""
Train a semantic roof/building segmentation model (Option A — GeoRoof AI) on NVIDIA RTX 5060
(CUDA 12.8 / bfloat16) and automatically export an optimized ONNX model ready for fast CPU
inference on the Intel Xeon E-2436 production server.

Architecture: U-Net++ (ResNet34 ImageNet backbone) — crisp architectural boundaries,
rock-solid ONNX opset 17 export, and fast AVX2/VNNI inference on Xeon CPU.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
import albumentations as A
import cv2
import numpy as np
import onnx
import onnxruntime as ort
import segmentation_models_pytorch as smp
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
_IMAGENET_SCALE = np.array([1.0 / (255.0 * s) for s in IMAGENET_STD], dtype=np.float32)
_IMAGENET_BIAS = np.array([-m / s for m, s in zip(IMAGENET_MEAN, IMAGENET_STD)], dtype=np.float32)


def collect_pairs(data_dirs: list[Path], split: str) -> list[tuple[Path, Path]]:
    pairs: list[tuple[Path, Path]] = []
    for root in data_dirs:
        img_dir = root / split / "images"
        mask_dir = root / split / "masks"
        if not img_dir.exists() or not mask_dir.exists():
            continue
        for img_path in sorted(img_dir.iterdir()):
            if img_path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                continue
            mask_path = mask_dir / f"{img_path.stem}.png"
            if mask_path.exists():
                pairs.append((img_path, mask_path))
    return pairs


class RoofSegmentationDataset(Dataset):
    def __init__(self, pairs: list[tuple[Path, Path]], transform: A.Compose) -> None:
        self.pairs = pairs
        self.transform = transform

    def __len__(self) -> int:
        return len(self.pairs)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, torch.Tensor]:
        img_path, mask_path = self.pairs[idx]
        img_bgr = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
        if img_bgr is None:
            raise RuntimeError(f"Failed to read image {img_path}")
        img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)

        mask_bgr = cv2.imread(str(mask_path), cv2.IMREAD_COLOR)
        if mask_bgr is None:
            raise RuntimeError(f"Failed to read mask {mask_path}")
        mask_rgb = cv2.cvtColor(mask_bgr, cv2.COLOR_BGR2RGB)
        mask_2ch = (mask_rgb[:, :, :2] > 127).astype(np.float32)

        augmented = self.transform(image=img_rgb, mask=mask_2ch)
        image_norm = augmented["image"].astype(np.float32)
        image_norm *= _IMAGENET_SCALE
        image_norm += _IMAGENET_BIAS

        image_tensor = torch.from_numpy(np.ascontiguousarray(np.transpose(image_norm, (2, 0, 1))))
        mask_tensor = torch.from_numpy(
            np.ascontiguousarray(np.transpose(augmented["mask"].astype(np.float32), (2, 0, 1)))
        )
        return image_tensor, mask_tensor


def build_transforms(img_size: int, is_train: bool) -> A.Compose:
    if is_train:
        return A.Compose(
            [
                A.Resize(img_size, img_size, interpolation=cv2.INTER_LINEAR),
                A.HorizontalFlip(p=0.5),
                A.VerticalFlip(p=0.5),
                A.RandomRotate90(p=0.5),
                A.ShiftScaleRotate(
                    shift_limit=0.08,
                    scale_limit=0.25,
                    rotate_limit=30,
                    border_mode=cv2.BORDER_REFLECT_101,
                    p=0.65,
                ),
                # Strong color/lighting jitter to generalize to Brazilian terracotta clay, asbestos, zinc & shadows
                A.OneOf(
                    [
                        A.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.25, hue=0.05, p=1.0),
                        A.HueSaturationValue(hue_shift_limit=12, sat_shift_limit=28, val_shift_limit=24, p=1.0),
                        A.RandomBrightnessContrast(brightness_limit=0.25, contrast_limit=0.25, p=1.0),
                    ],
                    p=0.75,
                ),
                A.RandomShadow(shadow_roi=(0, 0, 1, 1), num_shadows_limit=(1, 3), shadow_dimension=5, p=0.45),
                A.RandomGamma(gamma_limit=(75, 130), p=0.3),
                A.GaussianBlur(blur_limit=(3, 5), p=0.15),
            ]
        )
    return A.Compose([A.Resize(img_size, img_size, interpolation=cv2.INTER_LINEAR)])


class FocalDiceLoss(nn.Module):
    def __init__(self, focal_weight: float = 0.5, smooth: float = 1.0) -> None:
        super().__init__()
        self.focal_weight = focal_weight
        self.smooth = smooth
        self.focal = smp.losses.FocalLoss(mode="multilabel", alpha=0.25, gamma=2.0)

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        logits_f = logits.float()
        targets_f = targets.float()
        focal_loss = self.focal(logits_f, targets_f)
        probs = torch.sigmoid(logits_f)
        dims = (2, 3)
        intersection = (probs * targets_f).sum(dim=dims)
        union = probs.sum(dim=dims) + targets_f.sum(dim=dims)
        dice_per_ch = 1.0 - (2.0 * intersection + self.smooth) / (union + self.smooth)
        dice_loss = (dice_per_ch[:, 0].mean() + 1.5 * dice_per_ch[:, 1].mean()) / 2.5
        return self.focal_weight * focal_loss + (1.0 - self.focal_weight) * dice_loss

@torch.no_grad()
def evaluate(
    model: nn.Module,
    loader: DataLoader,
    criterion: nn.Module,
    device: torch.device,
    use_bf16: bool,
) -> dict[str, float]:
    model.eval()
    total_loss = 0.0
    tp = 0.0
    fp = 0.0
    fn = 0.0
    batches = 0

    for images, masks in loader:
        images = images.to(device, non_blocking=True)
        masks = masks.to(device, non_blocking=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16):
            logits = model(images)
            loss = criterion(logits, masks)

        total_loss += float(loss.item())
        batches += 1

        preds = (torch.sigmoid(logits[:, 0:1].float()) >= 0.5).float()
        target_body = masks[:, 0:1].float()
        tp += float((preds * target_body).sum().item())
        fp += float((preds * (1.0 - target_body)).sum().item())
        fn += float(((1.0 - preds) * target_body).sum().item())

    eps = 1e-7
    precision = tp / (tp + fp + eps)
    recall = tp / (tp + fn + eps)
    f1 = 2.0 * tp / (2.0 * tp + fp + fn + eps)
    iou = tp / (tp + fp + fn + eps)
    return {
        "val_loss": total_loss / max(batches, 1),
        "iou": iou,
        "f1": f1,
        "precision": precision,
        "recall": recall,
    }


def export_to_onnx(model: nn.Module, export_path: Path, img_size: int) -> None:
    export_path.parent.mkdir(parents=True, exist_ok=True)
    model_cpu = model.to("cpu").eval()
    dummy = torch.randn(1, 3, img_size, img_size, dtype=torch.float32)

    print(f"[ONNX] Exporting model to {export_path} (opset 17, dynamic H/W)...")
    torch.onnx.export(
        model_cpu,
        dummy,
        str(export_path),
        export_params=True,
        opset_version=17,
        do_constant_folding=True,
        input_names=["image"],
        output_names=["logits"],
        dynamic_axes={
            "image": {0: "batch", 2: "height", 3: "width"},
            "logits": {0: "batch", 2: "height", 3: "width"},
        },
    )
    onnx_model = onnx.load(str(export_path))
    onnx.checker.check_model(onnx_model)

    # Smoke-test ONNX Runtime CPU inference speed
    sess = ort.InferenceSession(str(export_path), providers=["CPUExecutionProvider"])
    t0 = time.perf_counter()
    out = sess.run(["logits"], {"image": dummy.numpy()})[0]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    size_mb = export_path.stat().st_size / (1024 * 1024)
    print(
        f"[ONNX] Verified OK! File={size_mb:.1f} MB, output={out.shape}, "
        f"CPU single-tile latency={elapsed_ms:.1f} ms"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Train GeoRoof AI semantic roof segmentation model.")
    parser.add_argument("--data-dir", type=Path, default=Path("/workspace/data"))
    parser.add_argument("--custom-dir", type=Path, default=Path("/workspace/data/custom"))
    parser.add_argument("--custom-repeat", type=int, default=4, help="Oversample local Brazilian custom tiles")
    parser.add_argument("--output-dir", type=Path, default=Path("/workspace/runs/semantic_v1"))
    parser.add_argument("--export-onnx", type=Path, default=Path("/storage/models/georoof-semantic-v1.onnx"))
    parser.add_argument("--encoder", type=str, default="resnet34")
    parser.add_argument("--img-size", type=int, default=512)
    parser.add_argument("--epochs", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--grad-accum", type=int, default=2)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--resume", type=Path, default=None)
    args = parser.parse_args()

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU não detectada! Execute o container com '--gpus all'.")

    device = torch.device("cuda")
    gpu_name = torch.cuda.get_device_name(0)
    use_bf16 = torch.cuda.is_bf16_supported()
    torch.backends.cudnn.benchmark = True
    print(f"[GPU] Using {gpu_name} | CUDA={torch.version.cuda} | PyTorch={torch.__version__} | bf16={use_bf16}")

    train_pairs = collect_pairs([args.data_dir], "train")
    val_pairs = collect_pairs([args.data_dir], "val")
    custom_train = collect_pairs([args.custom_dir], "train")
    custom_val = collect_pairs([args.custom_dir], "val")
    if custom_train:
        train_pairs.extend(custom_train * max(1, args.custom_repeat))
        print(f"[DATA] Added {len(custom_train)} custom Brazilian train tiles (x{args.custom_repeat}).")
    if custom_val:
        val_pairs.extend(custom_val)
        print(f"[DATA] Added {len(custom_val)} custom Brazilian val tiles.")

    if not train_pairs or not val_pairs:
        raise RuntimeError(f"Dataset vazio em {args.data_dir}. Execute download_datasets.py primeiro.")

    print(f"[DATA] Train tiles: {len(train_pairs)} | Val tiles: {len(val_pairs)} | ImgSize: {args.img_size}")

    train_ds = RoofSegmentationDataset(train_pairs, build_transforms(args.img_size, is_train=True))
    val_ds = RoofSegmentationDataset(val_pairs, build_transforms(args.img_size, is_train=False))

    use_persistent = args.workers > 0
    train_loader = DataLoader(
        train_ds,
        batch_size=args.batch_size,
        shuffle=True,
        num_workers=args.workers,
        pin_memory=True,
        drop_last=True,
        persistent_workers=use_persistent,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=args.batch_size,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
        persistent_workers=use_persistent,
    )

    model = smp.UnetPlusPlus(
        encoder_name=args.encoder,
        encoder_weights="imagenet",
        in_channels=3,
        classes=2,
    ).to(device)

    if args.resume and args.resume.exists():
        print(f"[INIT] Resuming weights from {args.resume}")
        model.load_state_dict(torch.load(args.resume, map_location=device, weights_only=True))

    criterion = FocalDiceLoss(focal_weight=0.5)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-6)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    best_pt = args.output_dir / "best.pt"
    best_iou = -1.0
    history: list[dict[str, float]] = []

    accum_steps = max(1, int(args.grad_accum))
    train_start = time.time()
    for epoch in range(1, args.epochs + 1):
        ep_t0 = time.time()
        model.train()
        running_loss = 0.0
        steps = 0
        optimizer.zero_grad(set_to_none=True)

        for batch_idx, (images, masks) in enumerate(train_loader, start=1):
            images = images.to(device, non_blocking=True)
            masks = masks.to(device, non_blocking=True)

            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16):
                logits = model(images)
                loss = criterion(logits, masks)

            (loss / accum_steps).backward()

            if batch_idx % accum_steps == 0 or batch_idx == len(train_loader):
                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=2.0)
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)

            running_loss += float(loss.item())
            steps += 1

        scheduler.step()
        train_loss = running_loss / max(steps, 1)
        metrics = evaluate(model, val_loader, criterion, device, use_bf16)
        ep_sec = time.time() - ep_t0

        row = {
            "epoch": epoch,
            "train_loss": round(train_loss, 4),
            "val_loss": round(metrics["val_loss"], 4),
            "iou": round(metrics["iou"], 4),
            "f1": round(metrics["f1"], 4),
            "precision": round(metrics["precision"], 4),
            "recall": round(metrics["recall"], 4),
            "lr": round(optimizer.param_groups[0]["lr"], 6),
            "seconds": round(ep_sec, 1),
        }
        history.append(row)

        marker = ""
        if metrics["iou"] > best_iou:
            best_iou = metrics["iou"]
            torch.save(model.state_dict(), best_pt)
            marker = "  <-- BEST"

        print(
            f"Epoch {epoch:02d}/{args.epochs:02d} ({ep_sec:4.1f}s) | "
            f"loss={train_loss:.4f} val_loss={metrics['val_loss']:.4f} | "
            f"IoU={metrics['iou']:.4f} F1={metrics['f1']:.4f} "
            f"P={metrics['precision']:.4f} R={metrics['recall']:.4f}{marker}",
            flush=True,
        )

    total_min = (time.time() - train_start) / 60.0
    print(f"\n[DONE] Training finished in {total_min:.1f} min. Best Val IoU={best_iou:.4f}")

    # Load best checkpoint, run final evaluation on held-out test split if present, and export ONNX
    model.load_state_dict(torch.load(best_pt, map_location=device, weights_only=True))
    test_metrics: dict[str, float] | None = None
    test_pairs = collect_pairs([args.data_dir], "test")
    if test_pairs:
        test_ds = RoofSegmentationDataset(test_pairs, build_transforms(args.img_size, is_train=False))
        test_loader = DataLoader(
            test_ds,
            batch_size=args.batch_size,
            shuffle=False,
            num_workers=args.workers,
            pin_memory=True,
        )
        test_metrics = evaluate(model, test_loader, criterion, device, use_bf16)
        print(
            f"[TEST] Held-out Brazilian test ({len(test_pairs)} tiles) | "
            f"IoU={test_metrics['iou']:.4f} F1={test_metrics['f1']:.4f} "
            f"P={test_metrics['precision']:.4f} R={test_metrics['recall']:.4f}",
            flush=True,
        )

    export_to_onnx(model, args.export_onnx, img_size=args.img_size)

    meta = {
        "model_name": f"georoof-unetpp-{args.encoder}",
        "model_version": "semantic-br-v2",
        "architecture": "UnetPlusPlus",
        "encoder": args.encoder,
        "num_classes": 2,
        "channels": ["body", "border"],
        "dataset": "BSB-Aerial-Dataset (Brasil)",
        "img_size": args.img_size,
        "mean": list(IMAGENET_MEAN),
        "std": list(IMAGENET_STD),
        "best_val_iou": round(best_iou, 4),
        "test_metrics": {k: round(v, 4) for k, v in test_metrics.items()} if test_metrics else None,
        "train_tiles": len(train_pairs),
        "val_tiles": len(val_pairs),
        "test_tiles": len(test_pairs),
        "trained_on_gpu": gpu_name,
        "history": history,
    }
    meta_path = args.export_onnx.with_suffix(".json")
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (args.output_dir / "metrics.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"[META] Saved model metadata to {meta_path}")


if __name__ == "__main__":
    main()
