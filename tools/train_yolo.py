#!/usr/bin/env python3
"""
DU AI Bot -- YOLO Training Helper

Takes recorded gameplay sessions, helps annotate objects (with optional
semi-automated SAM assistance), exports to YOLO dataset format, runs
training with Ultralytics, and exports to TensorRT for optimized inference.

Workflow:
  1. Extract frames from recorded sessions
  2. Annotate objects (manual or semi-automated with SAM)
  3. Export YOLO dataset format (images + labels)
  4. Train with Ultralytics YOLO
  5. Export to TensorRT for optimized inference

Usage::

    python tools/train_yolo.py [--session DIR] [--model MODEL] [--epochs N]

Examples::

    python tools/train_yolo.py --session sessions/2024-01-15_10-30-00
    python tools/train_yolo.py --epochs 100 --batch 8
    python tools/train_yolo.py --export-tensorrt
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
YOLO_CLASSES: List[str] = [
    "player",
    "enemy",
    "npc",
    "health_bar",
    "energy_bar",
    "chat_box",
    "menu_button",
    "enemy_indicator",
    "player_avatar",
]

DEFAULT_MODEL: str = "yolov8n.pt"  # nano -- fast, good for real-time
DEFAULT_EPOCHS: int = 50
DEFAULT_BATCH: int = 8
DEFAULT_IMG_SIZE: int = 640
DEFAULT_DATASET_DIR: str = "yolo_dataset"


# ---------------------------------------------------------------------------
# SessionFrameExtractor
# ---------------------------------------------------------------------------
class SessionFrameExtractor:
    """Extract frames from recorded session folders.

    Args:
        session_dir: Path to a session folder (e.g., sessions/2024-01-15_10-30-00).
        sample_interval: Extract every Nth frame to avoid duplicates.
    """

    def __init__(
        self,
        session_dir: str,
        sample_interval: int = 5,
    ) -> None:
        self.session_dir = Path(session_dir)
        self.sample_interval = max(1, sample_interval)
        self.video_path: Optional[Path] = None
        self.metadata_path: Optional[Path] = None
        self._find_files()

    def _find_files(self) -> None:
        """Locate video and metadata files in the session directory."""
        # Look for video
        for ext in [".mp4", ".avi", ".mkv"]:
            candidate = self.session_dir / f"video{ext}"
            if candidate.exists():
                self.video_path = candidate
                break

        # Look for metadata
        meta = self.session_dir / "metadata.jsonl"
        if meta.exists():
            self.metadata_path = meta

    def extract_frames(
        self,
        output_dir: Path,
        max_frames: Optional[int] = None,
    ) -> List[Path]:
        """Extract frames from the session video.

        Args:
            output_dir: Directory to save extracted frames.
            max_frames: Maximum number of frames to extract.

        Returns:
            List of paths to extracted frame images.
        """
        if self.video_path is None or not self.video_path.exists():
            print(f"[ERROR] No video found in {self.session_dir}")
            return []

        output_dir.mkdir(parents=True, exist_ok=True)
        cap = cv2.VideoCapture(str(self.video_path))

        if not cap.isOpened():
            print(f"[ERROR] Cannot open video: {self.video_path}")
            return []

        extracted: List[Path] = []
        frame_idx = 0
        saved_count = 0

        print(f"[*] Extracting frames from {self.video_path.name}...")

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_idx % self.sample_interval == 0:
                frame_path = output_dir / f"frame_{saved_count:06d}.jpg"
                cv2.imwrite(str(frame_path), frame)
                extracted.append(frame_path)
                saved_count += 1

                if max_frames and saved_count >= max_frames:
                    break

            frame_idx += 1

        cap.release()
        print(f"    Extracted {saved_count} frames (every {self.sample_interval}th)")
        return extracted


# ---------------------------------------------------------------------------
# AnnotationHelper
# ---------------------------------------------------------------------------
class AnnotationHelper:
    """Helper for annotating objects in gameplay frames.

    Supports manual annotation with OpenCV and optional semi-automated
    annotation using Segment Anything Model (SAM).

    Args:
        classes: List of class names for annotation.
    """

    def __init__(self, classes: List[str] = None) -> None:
        self.classes = classes or YOLO_CLASSES
        self.class_colors: Dict[int, Tuple[int, int, int]] = {
            i: tuple(int(c) for c in np.random.randint(50, 255, 3))
            for i in range(len(self.classes))
        }
        self._sam_available = self._check_sam()

    def _check_sam(self) -> bool:
        """Check if Segment Anything is available."""
        try:
            import segment_anything
            return True
        except ImportError:
            return False

    def annotate_frame(
        self,
        frame_path: Path,
        existing_annotations: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Open an interactive window to annotate a single frame.

        Returns:
            List of annotation dicts with keys: class_id, x_center, y_center,
            width, height (all normalized 0-1).
        """
        frame = cv2.imread(str(frame_path))
        if frame is None:
            return []

        h, w = frame.shape[:2]
        annotations: List[Dict[str, Any]] = list(existing_annotations or [])
        current_class = 0
        drawing = False
        start_x, start_y = -1, -1
        end_x, end_y = -1, -1

        def mouse_callback(event: int, x: int, y: int, flags: int, param: Any) -> None:
            nonlocal drawing, start_x, start_y, end_x, end_y
            if event == cv2.EVENT_LBUTTONDOWN:
                drawing = True
                start_x, start_y = x, y
                end_x, end_y = x, y
            elif event == cv2.EVENT_MOUSEMOVE and drawing:
                end_x, end_y = x, y
            elif event == cv2.EVENT_LBUTTONUP:
                drawing = False
                end_x, end_y = x, y

        window_name = f"Annotate: {frame_path.name} (Class: {self.classes[current_class]})"
        cv2.namedWindow(window_name)
        cv2.setMouseCallback(window_name, mouse_callback)

        while True:
            display = frame.copy()

            # Draw existing annotations
            for ann in annotations:
                cx, cy = int(ann["x_center"] * w), int(ann["y_center"] * h)
                bw, bh = int(ann["width"] * w), int(ann["height"] * h)
                cls_id = ann["class_id"]
                color = self.class_colors.get(cls_id, (0, 255, 0))
                x1, y1 = cx - bw // 2, cy - bh // 2
                x2, y2 = cx + bw // 2, cy + bh // 2
                cv2.rectangle(display, (x1, y1), (x2, y2), color, 2)
                label = self.classes[cls_id] if cls_id < len(self.classes) else str(cls_id)
                cv2.putText(display, label, (x1, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

            # Draw current selection
            if drawing or (end_x > 0 and start_x >= 0):
                x1 = min(start_x, end_x)
                y1 = min(start_y, end_y)
                x2 = max(start_x, end_x)
                y2 = max(start_y, end_y)
                color = self.class_colors.get(current_class, (0, 255, 0))
                cv2.rectangle(display, (x1, y1), (x2, y2), color, 2)
                rw, rh = x2 - x1, y2 - y1
                cv2.putText(display, f"{rw}x{rh}", (x1, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

            # Controls bar
            ctrl_y = h - 30
            cv2.rectangle(display, (0, ctrl_y), (w, h), (30, 30, 30), -1)
            cv2.putText(
                display,
                f"Class {current_class}: {self.classes[current_class]} | "
                f"SPACE=Save Box | N=Next Class | U=Undo | ENTER=Done | S=Skip",
                (10, ctrl_y + 20),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (200, 200, 200),
                1,
            )

            cv2.imshow(window_name, display)
            key = cv2.waitKey(15) & 0xFF

            if key == 32:  # SPACE -- save current box
                if end_x > 0 and start_x >= 0:
                    x1 = min(start_x, end_x) / w
                    y1 = min(start_y, end_y) / h
                    x2 = max(start_x, end_x) / w
                    y2 = max(start_y, end_y) / h
                    bw = x2 - x1
                    bh = y2 - y1
                    cx = x1 + bw / 2
                    cy = y1 + bh / 2
                    if bw > 0.005 and bh > 0.005:  # Minimum size
                        annotations.append({
                            "class_id": current_class,
                            "x_center": round(cx, 6),
                            "y_center": round(cy, 6),
                            "width": round(bw, 6),
                            "height": round(bh, 6),
                        })
                        start_x, start_y, end_x, end_y = -1, -1, -1, -1

            elif key == ord("n") or key == ord("N"):  # Next class
                current_class = (current_class + 1) % len(self.classes)
                cv2.setWindowTitle(
                    window_name,
                    f"Annotate: {frame_path.name} (Class: {self.classes[current_class]})",
                )

            elif key == ord("u") or key == ord("U"):  # Undo last
                if annotations:
                    annotations.pop()

            elif key == 13:  # ENTER -- done
                break

            elif key == ord("s") or key == ord("S"):  # Skip
                annotations = []
                break

        cv2.destroyWindow(window_name)
        return annotations

    def export_yolo_labels(
        self,
        annotations: List[Dict[str, Any]],
        output_path: Path,
    ) -> None:
        """Export annotations to YOLO format label file.

        YOLO format per line: <class_id> <x_center> <y_center> <width> <height>

        Args:
            annotations: List of annotation dicts.
            output_path: Path to write the .txt label file.
        """
        with open(output_path, "w") as f:
            for ann in annotations:
                f.write(
                    f"{ann['class_id']} {ann['x_center']} "
                    f"{ann['y_center']} {ann['width']} {ann['height']}\n"
                )


# ---------------------------------------------------------------------------
# DatasetBuilder
# ---------------------------------------------------------------------------
class DatasetBuilder:
    """Build a YOLO-format dataset from annotated frames.

    Creates the standard YOLO directory structure::

        dataset/
            train/
                images/
                labels/
            val/
                images/
                labels/
            data.yaml

    Args:
        output_dir: Root directory for the dataset.
        classes: List of class names.
        val_split: Fraction of data to reserve for validation.
    """

    def __init__(
        self,
        output_dir: str = DEFAULT_DATASET_DIR,
        classes: List[str] = None,
        val_split: float = 0.2,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.classes = classes or YOLO_CLASSES
        self.val_split = val_split

        # Subdirectories
        self.train_images = self.output_dir / "train" / "images"
        self.train_labels = self.output_dir / "train" / "labels"
        self.val_images = self.output_dir / "val" / "images"
        self.val_labels = self.output_dir / "val" / "labels"

    def build(
        self,
        annotated_frames: List[Tuple[Path, Path]],
    ) -> Path:
        """Build the dataset from annotated frame/label pairs.

        Args:
            annotated_frames: List of (image_path, label_path) tuples.

        Returns:
            Path to the data.yaml configuration file.
        """
        # Create directories
        for d in [self.train_images, self.train_labels, self.val_images, self.val_labels]:
            d.mkdir(parents=True, exist_ok=True)

        # Shuffle and split
        import random
        pairs = list(annotated_frames)
        random.shuffle(pairs)
        split_idx = int(len(pairs) * (1 - self.val_split))
        train_pairs = pairs[:split_idx]
        val_pairs = pairs[split_idx:]

        # Copy files
        def copy_split(pairs: List[Tuple[Path, Path]], img_dir: Path, lbl_dir: Path) -> int:
            count = 0
            for img_path, lbl_path in pairs:
                stem = f"{img_path.stem}"
                dst_img = img_dir / f"{stem}.jpg"
                dst_lbl = lbl_dir / f"{stem}.txt"
                shutil.copy2(img_path, dst_img)
                if lbl_path.exists():
                    shutil.copy2(lbl_path, dst_lbl)
                count += 1
            return count

        train_count = copy_split(train_pairs, self.train_images, self.train_labels)
        val_count = copy_split(val_pairs, self.val_images, self.val_labels)

        print(f"[*] Dataset split: {train_count} train, {val_count} val")

        # Write data.yaml
        yaml_path = self.output_dir / "data.yaml"
        yaml_content = f"""# YOLO dataset for Dragon Universe
path: {self.output_dir.absolute()}
train: train/images
val: val/images

nc: {len(self.classes)}
names: {self.classes}
"""
        with open(yaml_path, "w") as f:
            f.write(yaml_content)

        print(f"    [OK] Dataset saved to: {self.output_dir}")
        print(f"    [OK] Config: {yaml_path}")
        return yaml_path


# ---------------------------------------------------------------------------
# YOLOTrainer
# ---------------------------------------------------------------------------
class YOLOTrainer:
    """Train a YOLO model using Ultralytics.

    Args:
        model: Base model to start from (e.g., yolov8n.pt).
        data_yaml: Path to the dataset YAML configuration.
        epochs: Number of training epochs.
        batch: Batch size.
        img_size: Input image size.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        data_yaml: str = "",
        epochs: int = DEFAULT_EPOCHS,
        batch: int = DEFAULT_BATCH,
        img_size: int = DEFAULT_IMG_SIZE,
    ) -> None:
        self.model = model
        self.data_yaml = Path(data_yaml)
        self.epochs = epochs
        self.batch = batch
        self.img_size = img_size
        self._ultralytics_available = self._check_ultralytics()

    def _check_ultralytics(self) -> bool:
        """Check if ultralytics is installed."""
        spec = importlib.util.find_spec("ultralytics")
        return spec is not None

    def train(self) -> Optional[Path]:
        """Run YOLO training.

        Returns:
            Path to the best trained weights, or None on failure.
        """
        if not self._ultralytics_available:
            print("[ERROR] ultralytics not installed")
            print("  Install: pip install ultralytics")
            return None

        if not self.data_yaml.exists():
            print(f"[ERROR] Dataset config not found: {self.data_yaml}")
            return None

        try:
            from ultralytics import YOLO

            print(f"[*] Starting YOLO training")
            print(f"    Model: {self.model}")
            print(f"    Data: {self.data_yaml}")
            print(f"    Epochs: {self.epochs}")
            print(f"    Batch: {self.batch}")
            print(f"    Image size: {self.img_size}")

            yolo_model = YOLO(self.model)
            results = yolo_model.train(
                data=str(self.data_yaml),
                epochs=self.epochs,
                batch=self.batch,
                imgsz=self.img_size,
                project="yolo_runs",
                name="du_bot",
                exist_ok=True,
            )

            # Find best weights
            best_weights = Path("yolo_runs") / "du_bot" / "weights" / "best.pt"
            if best_weights.exists():
                print(f"    [OK] Training complete -- best weights: {best_weights}")
                return best_weights
            else:
                print("[WARN] Training finished but best weights not found")
                return None

        except Exception as exc:
            print(f"[ERROR] Training failed: {exc}")
            return None

    def export_tensorrt(self, weights_path: Path) -> Optional[Path]:
        """Export trained weights to TensorRT format.

        Args:
            weights_path: Path to the .pt weights file.

        Returns:
            Path to the exported .engine file, or None on failure.
        """
        if not self._ultralytics_available:
            print("[ERROR] ultralytics not installed")
            return None

        try:
            from ultralytics import YOLO

            print(f"[*] Exporting to TensorRT: {weights_path}")
            model = YOLO(str(weights_path))
            model.export(format="engine", imgsz=self.img_size)

            engine_path = weights_path.with_suffix(".engine")
            if engine_path.exists():
                print(f"    [OK] TensorRT model: {engine_path}")
                return engine_path
            else:
                print("[WARN] TensorRT export may have failed")
                return None

        except Exception as exc:
            print(f"[ERROR] TensorRT export failed: {exc}")
            print("  Ensure you have TensorRT and CUDA installed")
            return None

    def export_onnx(self, weights_path: Path) -> Optional[Path]:
        """Export trained weights to ONNX format (more portable than TensorRT).

        Args:
            weights_path: Path to the .pt weights file.

        Returns:
            Path to the exported .onnx file, or None on failure.
        """
        if not self._ultralytics_available:
            print("[ERROR] ultralytics not installed")
            return None

        try:
            from ultralytics import YOLO

            print(f"[*] Exporting to ONNX: {weights_path}")
            model = YOLO(str(weights_path))
            model.export(format="onnx", imgsz=self.img_size)

            onnx_path = weights_path.with_suffix(".onnx")
            if onnx_path.exists():
                print(f"    [OK] ONNX model: {onnx_path}")
                return onnx_path
            return None

        except Exception as exc:
            print(f"[ERROR] ONNX export failed: {exc}")
            return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="train_yolo",
        description="YOLO training helper for DU AI Bot",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python tools/train_yolo.py --session sessions/2024-01-15_10-30-00
  python tools/train_yolo.py --epochs 100 --batch 8
  python tools/train_yolo.py --export-tensorrt --weights yolo_runs/du_bot/weights/best.pt
  python tools/train_yolo.py --annotate  # Interactive annotation mode
        """,
    )
    parser.add_argument(
        "--session",
        "-s",
        type=str,
        default=None,
        help="Session directory to extract frames from",
    )
    parser.add_argument(
        "--model",
        "-m",
        type=str,
        default=DEFAULT_MODEL,
        help=f"Base YOLO model (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--epochs",
        "-e",
        type=int,
        default=DEFAULT_EPOCHS,
        help=f"Training epochs (default: {DEFAULT_EPOCHS})",
    )
    parser.add_argument(
        "--batch",
        "-b",
        type=int,
        default=DEFAULT_BATCH,
        help=f"Batch size (default: {DEFAULT_BATCH})",
    )
    parser.add_argument(
        "--img-size",
        type=int,
        default=DEFAULT_IMG_SIZE,
        help=f"Input image size (default: {DEFAULT_IMG_SIZE})",
    )
    parser.add_argument(
        "--dataset",
        "-d",
        type=str,
        default=DEFAULT_DATASET_DIR,
        help=f"Output dataset directory (default: {DEFAULT_DATASET_DIR})",
    )
    parser.add_argument(
        "--annotate",
        "-a",
        action="store_true",
        help="Run interactive annotation mode",
    )
    parser.add_argument(
        "--export-tensorrt",
        action="store_true",
        help="Export weights to TensorRT format",
    )
    parser.add_argument(
        "--export-onnx",
        action="store_true",
        help="Export weights to ONNX format",
    )
    parser.add_argument(
        "--weights",
        "-w",
        type=str,
        default=None,
        help="Path to weights file for export",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Main entry point for the YOLO training helper."""
    args = _parse_args(argv)

    # Export modes
    if args.export_tensorrt:
        trainer = YOLOTrainer(model=args.model, img_size=args.img_size)
        weights = Path(args.weights) if args.weights else None
        if weights and weights.exists():
            trainer.export_tensorrt(weights)
        else:
            print("[ERROR] Specify --weights path for TensorRT export")
            return 1
        return 0

    if args.export_onnx:
        trainer = YOLOTrainer(model=args.model, img_size=args.img_size)
        weights = Path(args.weights) if args.weights else None
        if weights and weights.exists():
            trainer.export_onnx(weights)
        else:
            print("[ERROR] Specify --weights path for ONNX export")
            return 1
        return 0

    # Annotation mode
    if args.annotate:
        print("[*] Interactive annotation mode")
        print("    Place frames in a folder and they will be opened for annotation")

        frames_dir = input("    Frames directory [frames/]: ").strip() or "frames"
        labels_dir = input("    Labels output directory [labels/]: ").strip() or "labels"
        frames_path = Path(frames_dir)
        labels_path = Path(labels_dir)
        labels_path.mkdir(parents=True, exist_ok=True)

        helper = AnnotationHelper(classes=YOLO_CLASSES)

        frame_files = sorted(frames_path.glob("*.jpg")) + sorted(frames_path.glob("*.png"))
        print(f"    Found {len(frame_files)} frames to annotate")

        for i, frame_path in enumerate(frame_files):
            label_path = labels_path / f"{frame_path.stem}.txt"
            existing = []
            if label_path.exists():
                # Load existing annotations
                existing = []
                with open(label_path) as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) == 5:
                            existing.append({
                                "class_id": int(parts[0]),
                                "x_center": float(parts[1]),
                                "y_center": float(parts[2]),
                                "width": float(parts[3]),
                                "height": float(parts[4]),
                            })

            print(f"\n  [{i+1}/{len(frame_files)}] {frame_path.name}")
            annotations = helper.annotate_frame(frame_path, existing)
            helper.export_yolo_labels(annotations, label_path)
            print(f"      Saved {len(annotations)} annotations")

        print("\n[*] Annotation complete!")
        return 0

    # Full pipeline: extract -> annotate -> build dataset -> train
    if not args.session:
        print("[ERROR] Specify --session or use --annotate mode")
        print("  Sessions are in: sessions/YYYY-MM-DD_HH-MM-SS/")
        return 1

    # Step 1: Extract frames
    extractor = SessionFrameExtractor(session_dir=args.session)
    frames = extractor.extract_frames(
        output_dir=Path("extracted_frames"),
        max_frames=1000,
    )

    if not frames:
        print("[ERROR] No frames extracted -- aborting")
        return 1

    print(f"\n[*] Next: Annotate frames with: python tools/train_yolo.py --annotate")
    print(f"[*] Then build dataset and train with appropriate flags")

    return 0


if __name__ == "__main__":
    sys.exit(main())
