"""CPU-friendly timm fine-tuning for make/model, colour or vehicle-type crops."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import timm
import torch
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from torch import nn
from torch.utils.data import DataLoader, WeightedRandomSampler
from torchvision import datasets, transforms


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="ImageFolder root containing train/ and val/")
    parser.add_argument("--task", choices=["make_model", "color", "vehicle_type"], required=True)
    parser.add_argument("--model", default="mobilenetv3_small_100")
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--image-size", type=int, default=224)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    root = Path(args.data)
    train_dir, val_dir = root / "train", root / "val"
    if not train_dir.is_dir() or not val_dir.is_dir():
        parser.error("Expected ImageFolder structure: DATA/train/CLASS and DATA/val/CLASS")
    if args.epochs < 1 or args.batch_size < 1:
        parser.error("epochs and batch-size must be positive")

    mean, std = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
    # Preserve hue/saturation for the colour task; aggressive colour jitter corrupts its labels.
    train_ops = [transforms.Resize((args.image_size, args.image_size)),
                 transforms.RandomHorizontalFlip(p=0.5)]
    if args.task == "color":
        train_ops.append(transforms.ColorJitter(brightness=0.12, contrast=0.12))
    else:
        train_ops.append(transforms.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.08))
    train_ops.extend([transforms.ToTensor(), transforms.Normalize(mean, std)])
    train_tf = transforms.Compose(train_ops)
    val_tf = transforms.Compose([
        transforms.Resize((args.image_size, args.image_size)),
        transforms.ToTensor(),
        transforms.Normalize(mean, std),
    ])
    train_ds = datasets.ImageFolder(train_dir, transform=train_tf)
    val_ds = datasets.ImageFolder(val_dir, transform=val_tf)
    if train_ds.classes != val_ds.classes:
        parser.error("train and val class folders must match exactly")
    if len(train_ds) == 0 or len(val_ds) == 0 or len(train_ds.classes) < 2:
        parser.error("Need non-empty train/val images and at least two classes")

    # Balance the training sampler so common Pakistani models do not dominate rare classes.
    counts = torch.bincount(torch.tensor(train_ds.targets), minlength=len(train_ds.classes)).float()
    class_weights = 1.0 / counts.clamp(min=1)
    sample_weights = [float(class_weights[target]) for target in train_ds.targets]
    sampler = WeightedRandomSampler(sample_weights, num_samples=len(sample_weights), replacement=True)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, sampler=sampler, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=0)

    model = timm.create_model(args.model, pretrained=True, num_classes=len(train_ds.classes))
    model.to(torch.device("cpu"))
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.learning_rate)
    criterion = nn.CrossEntropyLoss()
    best_macro_f1 = -1.0
    output = Path(args.output or f"pakistani_vehicle_ai/runs/{args.task}_best.pth")
    output.parent.mkdir(parents=True, exist_ok=True)

    for epoch in range(1, args.epochs + 1):
        model.train()
        train_loss = 0.0
        for images, labels in train_loader:
            optimizer.zero_grad(set_to_none=True)
            logits = model(images)
            loss = criterion(logits, labels)
            loss.backward()
            optimizer.step()
            train_loss += float(loss.item()) * images.size(0)

        model.eval()
        correct, total, val_loss = 0, 0, 0.0
        truth, predictions = [], []
        with torch.no_grad():
            for images, labels in val_loader:
                logits = model(images)
                loss = criterion(logits, labels)
                predicted = logits.argmax(1)
                val_loss += float(loss.item()) * images.size(0)
                correct += int((predicted == labels).sum().item())
                total += int(labels.size(0))
                truth.extend(labels.tolist())
                predictions.extend(predicted.tolist())

        val_acc = correct / max(total, 1)
        macro_f1 = f1_score(truth, predictions, average="macro", zero_division=0)
        print(
            f"epoch={epoch}/{args.epochs} "
            f"train_loss={train_loss / len(train_ds):.4f} "
            f"val_loss={val_loss / len(val_ds):.4f} "
            f"val_accuracy={val_acc:.4f} macro_f1={macro_f1:.4f}"
        )
        if macro_f1 > best_macro_f1:
            best_macro_f1 = macro_f1
            torch.save({
                "task": args.task,
                "model_name": args.model,
                "num_classes": len(train_ds.classes),
                "class_to_idx": train_ds.class_to_idx,
                "model_state_dict": model.state_dict(),
                "image_size": args.image_size,
                "normalization": {"mean": mean, "std": std},
                "best_validation_accuracy": val_acc,
                "best_validation_macro_f1": best_macro_f1,
            }, output)
            output.with_suffix(".classes.json").write_text(
                json.dumps(train_ds.class_to_idx, indent=2), encoding="utf-8"
            )

    print("Final validation report for the last epoch (review the saved best checkpoint separately):")
    print(classification_report(truth, predictions, labels=list(range(len(train_ds.classes))),
                                target_names=train_ds.classes, zero_division=0))
    print("Confusion matrix:")
    print(confusion_matrix(truth, predictions, labels=list(range(len(train_ds.classes)))))
    print(f"Best validation macro-F1: {best_macro_f1:.4f}")
    print(f"Checkpoint saved: {output}")


if __name__ == "__main__":
    main()
