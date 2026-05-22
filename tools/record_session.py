#!/usr/bin/env python3
"""
DU AI Bot -- Gameplay Recorder

Records gameplay sessions with synchronized video and metadata. Each session
is saved to a timestamped folder containing:
  - video.mp4        : Raw gameplay video
  - frames/          : Individual frame images (optional)
  - metadata.jsonl   : Per-frame metadata (health, state, decisions)
  - summary.json     : Session summary statistics

Can be used later for:
  - Manual review of bot behavior
  - Training custom YOLO models (see tools/train_yolo.py)
  - Debugging decision logic

Usage::

    python tools/record_session.py [--duration SECONDS] [--fps FPS] [--save-frames]

Examples::

    python tools/record_session.py              # Record for 60 seconds at 15 FPS
    python tools/record_session.py -d 300 -f 30  # Record 5 min at 30 FPS
    python tools/record_session.py --save-frames # Also save individual frames
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULT_DURATION: int = 60  # seconds
DEFAULT_FPS: int = 15
DEFAULT_OUTPUT_DIR: str = "sessions"
SESSION_DIR_FORMAT: str = "%Y-%m-%d_%H-%M-%S"


# ---------------------------------------------------------------------------
# GameplayRecorder
# ---------------------------------------------------------------------------
class GameplayRecorder:
    """Records gameplay sessions with video and metadata.

    Captures the screen, encodes video, and writes per-frame metadata
    in a background thread so recording doesn't block the main logic.

    Args:
        duration: Recording duration in seconds.
        fps: Target frames per second for the recording.
        save_frames: If True, also save individual frame images.
        output_dir: Root directory for session folders.
    """

    def __init__(
        self,
        duration: int = DEFAULT_DURATION,
        fps: int = DEFAULT_FPS,
        save_frames: bool = False,
        output_dir: str = DEFAULT_OUTPUT_DIR,
    ) -> None:
        self.duration = max(1, duration)
        self.fps = max(1, fps)
        self.save_frames = save_frames
        self.output_dir = Path(output_dir)

        # Session folder
        self.session_name: str = datetime.now().strftime(SESSION_DIR_FORMAT)
        self.session_dir: Path = self.output_dir / self.session_name
        self.video_path: Path = self.session_dir / "video.mp4"
        self.metadata_path: Path = self.session_dir / "metadata.jsonl"
        self.summary_path: Path = self.session_dir / "summary.json"
        self.frames_dir: Optional[Path] = (
            self.session_dir / "frames" if save_frames else None
        )

        # Video writer
        self._video_writer: Optional[cv2.VideoWriter] = None
        self._frame_size: Optional[tuple[int, int]] = None

        # Recording state
        self._recording: bool = False
        self._paused: bool = False
        self._start_time: float = 0.0
        self._frame_count: int = 0
        self._metadata_buffer: List[Dict[str, Any]] = []
        self._buffer_lock = threading.Lock()
        self._writer_thread: Optional[threading.Thread] = None

        # Statistics
        self._health_history: List[float] = []
        self._energy_history: List[float] = []
        self._state_history: List[str] = []
        self._decision_count: int = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the recording session."""
        if self._recording:
            print("[WARN] Recording is already in progress")
            return

        # Create session directory
        self.session_dir.mkdir(parents=True, exist_ok=True)
        if self.frames_dir:
            self.frames_dir.mkdir(parents=True, exist_ok=True)

        print(f"[*] Starting gameplay recording")
        print(f"    Session: {self.session_name}")
        print(f"    Duration: {self.duration}s")
        print(f"    FPS: {self.fps}")
        print(f"    Output: {self.session_dir}")

        # Open metadata file
        self._metadata_file = open(self.metadata_path, "w", encoding="utf-8")

        self._recording = True
        self._paused = False
        self._start_time = time.time()
        self._frame_count = 0
        self._metadata_buffer = []
        self._health_history = []
        self._energy_history = []
        self._state_history = []
        self._decision_count = 0

        # Start writer thread
        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            name="GameplayRecorder",
            daemon=True,
        )
        self._writer_thread.start()

        print(f"    [OK] Recording started -- press Ctrl+C to stop early")

    def stop(self) -> None:
        """Stop the recording and finalize the session."""
        if not self._recording:
            return

        print("\n[*] Stopping recording and finalizing...")
        self._recording = False

        if self._writer_thread is not None:
            self._writer_thread.join(timeout=5.0)

        # Release video writer
        if self._video_writer is not None:
            self._video_writer.release()
            self._video_writer = None

        # Flush remaining metadata
        self._flush_metadata(final=True)

        # Close metadata file
        if hasattr(self, "_metadata_file") and self._metadata_file:
            self._metadata_file.close()

        # Write summary
        self._write_summary()

        print(f"    [OK] Session saved to: {self.session_dir}")
        print(f"    Video: {self.video_path}")
        print(f"    Metadata: {self.metadata_path}")
        print(f"    Summary: {self.summary_path}")

    def pause(self) -> None:
        """Pause recording (metadata still collected, video paused)."""
        self._paused = True
        print("[INFO] Recording paused")

    def resume(self) -> None:
        """Resume a paused recording."""
        self._paused = False
        print("[INFO] Recording resumed")

    # ------------------------------------------------------------------
    # Recording methods
    # ------------------------------------------------------------------

    def record_frame(
        self,
        frame: np.ndarray,
        health_pct: float = 0.0,
        energy_pct: float = 0.0,
        state: str = "",
        strategy: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a single frame with associated metadata.

        Args:
            frame: BGR numpy array from screen capture.
            health_pct: Player health percentage (0.0-1.0).
            energy_pct: Player energy percentage (0.0-1.0).
            state: Current state-machine state name.
            strategy: Latest strategy dict with action, target, reasoning.
        """
        if not self._recording or self._paused:
            return

        timestamp = time.time()
        frame_num = self._frame_count

        # Initialize video writer on first frame
        if self._video_writer is None:
            self._init_video_writer(frame)

        # Write video frame
        if self._video_writer is not None:
            # Ensure frame size matches
            if frame.shape[:2] == (self._frame_size[1], self._frame_size[0]):
                self._video_writer.write(frame)

        # Save individual frame if requested
        if self.save_frames and self.frames_dir is not None:
            frame_path = self.frames_dir / f"frame_{frame_num:06d}.png"
            cv2.imwrite(str(frame_path), frame)

        # Build metadata entry
        metadata: Dict[str, Any] = {
            "frame": frame_num,
            "timestamp": timestamp,
            "elapsed": round(timestamp - self._start_time, 3),
            "health_pct": round(health_pct, 3),
            "energy_pct": round(energy_pct, 3),
            "state": state,
        }

        if strategy:
            metadata["strategy"] = {
                "action": strategy.get("action", ""),
                "target": strategy.get("target", ""),
                "priority": strategy.get("priority", 0),
                "reasoning": strategy.get("reasoning", "")[:100],
            }

        with self._buffer_lock:
            self._metadata_buffer.append(metadata)
            self._frame_count += 1

        # Update statistics
        self._health_history.append(health_pct)
        self._energy_history.append(energy_pct)
        if state:
            self._state_history.append(state)
        if strategy:
            self._decision_count += 1

        # Check duration
        elapsed = timestamp - self._start_time
        if elapsed >= self.duration:
            print(f"\n[INFO] Recording duration reached ({self.duration}s)")
            self.stop()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _init_video_writer(self, frame: np.ndarray) -> None:
        """Initialize the OpenCV VideoWriter with the frame dimensions."""
        h, w = frame.shape[:2]
        self._frame_size = (w, h)

        # Use mp4v codec for broad compatibility
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self._video_writer = cv2.VideoWriter(
            str(self.video_path),
            fourcc,
            self.fps,
            (w, h),
        )

        if not self._video_writer.isOpened():
            print(f"[WARN] Failed to open video writer, trying avi1 codec")
            self._video_writer.release()
            fourcc = cv2.VideoWriter_fourcc(*"XVID")
            avi_path = self.session_dir / "video.avi"
            self._video_writer = cv2.VideoWriter(
                str(avi_path),
                fourcc,
                self.fps,
                (w, h),
            )
            self.video_path = avi_path

    def _writer_loop(self) -> None:
        """Background thread that periodically flushes metadata to disk."""
        while self._recording:
            self._flush_metadata()
            time.sleep(1.0)

    def _flush_metadata(self, final: bool = False) -> None:
        """Write buffered metadata entries to the JSONL file."""
        entries: List[Dict[str, Any]] = []

        with self._buffer_lock:
            if self._metadata_buffer:
                entries = self._metadata_buffer.copy()
                self._metadata_buffer.clear()

        if entries and hasattr(self, "_metadata_file"):
            for entry in entries:
                self._metadata_file.write(json.dumps(entry) + "\n")
            self._metadata_file.flush()

        if final or (entries and self._frame_count % 30 == 0):
            elapsed = time.time() - self._start_time
            fps_actual = self._frame_count / max(elapsed, 0.001)
            print(
                f"\r    Recording: {self._frame_count} frames "
                f"({elapsed:.0f}s / {self.duration}s, "
                f"{fps_actual:.1f} FPS)",
                end="",
                flush=True,
            )

    def _write_summary(self) -> None:
        """Write the session summary JSON file."""
        elapsed = time.time() - self._start_time

        # Calculate state distribution
        state_counts: Dict[str, int] = {}
        for s in self._state_history:
            state_counts[s] = state_counts.get(s, 0) + 1

        summary: Dict[str, Any] = {
            "session_name": self.session_name,
            "session_dir": str(self.session_dir),
            "duration_seconds": round(elapsed, 1),
            "target_duration": self.duration,
            "target_fps": self.fps,
            "total_frames": self._frame_count,
            "actual_fps": round(self._frame_count / max(elapsed, 0.001), 1),

            "video": {
                "path": str(self.video_path),
                "format": self.video_path.suffix.lstrip("."),
                "resolution": list(self._frame_size) if self._frame_size else None,
            },

            "metadata": {
                "path": str(self.metadata_path),
                "entries": self._frame_count,
            },

            "statistics": {
                "avg_health": round(
                    sum(self._health_history) / max(len(self._health_history), 1), 3
                ),
                "avg_energy": round(
                    sum(self._energy_history) / max(len(self._energy_history), 1), 3
                ),
                "state_distribution": state_counts,
                "total_decisions": self._decision_count,
            },

            "files": {
                "video": str(self.video_path),
                "metadata": str(self.metadata_path),
                "summary": str(self.summary_path),
                "frames_dir": str(self.frames_dir) if self.frames_dir else None,
            },
        }

        with open(self.summary_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, default=str)

    @property
    def is_recording(self) -> bool:
        """Return True if currently recording."""
        return self._recording

    @property
    def elapsed(self) -> float:
        """Return elapsed recording time in seconds."""
        if not self._recording:
            return 0.0
        return time.time() - self._start_time

    @property
    def frame_count(self) -> int:
        """Return the number of frames recorded so far."""
        return self._frame_count


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="record_session",
        description="Record gameplay sessions with video and metadata",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python tools/record_session.py              # Record 60s at 15 FPS
  python tools/record_session.py -d 300       # Record 5 minutes
  python tools/record_session.py -f 30        # Record at 30 FPS
  python tools/record_session.py --save-frames # Save individual frames
        """,
    )
    parser.add_argument(
        "--duration",
        "-d",
        type=int,
        default=DEFAULT_DURATION,
        help=f"Recording duration in seconds (default: {DEFAULT_DURATION})",
    )
    parser.add_argument(
        "--fps",
        "-f",
        type=int,
        default=DEFAULT_FPS,
        help=f"Recording FPS (default: {DEFAULT_FPS})",
    )
    parser.add_argument(
        "--save-frames",
        action="store_true",
        help="Also save individual frame images",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output directory (default: {DEFAULT_OUTPUT_DIR})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Main entry point -- standalone recording mode."""
    args = _parse_args(argv)

    # Import screen capture from the project
    try:
        sys.path.insert(0, str(Path(__file__).parent.parent))
        from vision.capture import ScreenCapture
    except ImportError as exc:
        print(f"[ERROR] Cannot import ScreenCapture: {exc}")
        print("  Make sure you're running from the project root")
        return 1

    recorder = GameplayRecorder(
        duration=args.duration,
        fps=args.fps,
        save_frames=args.save_frames,
        output_dir=args.output,
    )

    # Initialize screen capture
    capture = ScreenCapture(target_fps=args.fps)
    capture.start()

    try:
        recorder.start()

        while recorder.is_recording:
            frame = capture.get_latest_frame()
            if frame is not None:
                recorder.record_frame(
                    frame=frame,
                    health_pct=0.0,
                    energy_pct=0.0,
                    state="RECORDING",
                )
            time.sleep(1.0 / args.fps)

    except KeyboardInterrupt:
        print("\n\n[!] Recording interrupted by user")
    finally:
        recorder.stop()
        capture.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
