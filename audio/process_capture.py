from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import subprocess
import threading
from collections import deque
from typing import Optional

import numpy as np

from audio.base import AudioSource
from core.types import ProcessInfo

logger = logging.getLogger(__name__)

# ProcTap outputs 48kHz stereo float32; we need 16kHz mono int16
TARGET_RATE = 16000


def _convert_48k_stereo_f32_to_16k_mono_i16(data: bytes) -> bytes:
    """Convert ProcTap's 48kHz/stereo/float32 output to 16kHz/mono/int16 for STT."""
    samples = np.frombuffer(data, dtype=np.float32)
    # Stereo to mono: average channels
    if len(samples) % 2 == 0:
        samples = samples.reshape(-1, 2).mean(axis=1)
    # Resample 48kHz -> 16kHz (ratio 3:1)
    samples = samples[::3]
    # Float32 [-1,1] to int16
    samples = np.clip(samples * 32767, -32768, 32767).astype(np.int16)
    return samples.tobytes()


def list_window_processes() -> list[ProcessInfo]:
    """List visible windows with their process names and titles using Win32 API.

    Returns only processes that have visible windows with titles,
    deduplicated by PID (keeping the most descriptive title).
    """
    user32 = ctypes.windll.user32
    windows: list[tuple[int, str]] = []

    def enum_cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if title:
                    pid = ctypes.wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    windows.append((pid.value, title))
        return True

    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    user32.EnumWindows(cb_type(enum_cb), 0)

    # Get PID -> process name mapping
    pid_to_name: dict[int, str] = {}
    try:
        output = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            text=True, timeout=10, errors="replace",
        )
        for line in output.strip().split("\n"):
            parts = [p for p in line.strip().split('"') if p and p != ","]
            if len(parts) >= 2:
                try:
                    pid_to_name[int(parts[1])] = parts[0]
                except ValueError:
                    pass
    except Exception:
        logger.warning("Failed to get process names via tasklist")

    # Group window titles by PID, pick the longest/most descriptive
    pid_best_title: dict[int, str] = {}
    pid_all_titles: dict[int, list[str]] = {}
    for pid, title in windows:
        pid_all_titles.setdefault(pid, []).append(title)
        existing = pid_best_title.get(pid, "")
        if len(title) > len(existing):
            pid_best_title[pid] = title

    # Build result list
    processes = []
    for pid, title in sorted(pid_best_title.items(), key=lambda x: x[1]):
        name = pid_to_name.get(pid, "unknown")
        all_titles = pid_all_titles.get(pid, [])
        # Show count if multiple windows
        suffix = f" (+{len(all_titles)-1} windows)" if len(all_titles) > 1 else ""
        processes.append(ProcessInfo(
            pid=pid,
            name=name,
            title=f"{title}{suffix}",
        ))

    return processes


class ProcessCaptureSource(AudioSource):
    """Capture audio from a specific process using ProcTap (WASAPI per-process loopback)."""

    def __init__(self, pid: int) -> None:
        self._pid = pid
        self._active = False
        self._buffer: deque[bytes] = deque(maxlen=500)
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._capture = None

    def start(self) -> None:
        if self._active:
            return
        try:
            import proctap  # noqa: F401
        except ImportError:
            raise RuntimeError(
                "proc-tap is not installed. Install with: pip install proc-tap"
            )
        self._active = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()
        logger.info("ProcessCapture started for PID %d", self._pid)

    def _capture_loop(self) -> None:
        from proctap import ProcessAudioCapture

        try:
            capture = ProcessAudioCapture(pid=self._pid)
            self._capture = capture
            capture.start()
            logger.info("ProcTap capturing PID %d (48kHz/stereo/float32)", self._pid)

            while self._active:
                chunk = capture.read(timeout=0.5)
                if chunk is not None and len(chunk) > 0:
                    converted = _convert_48k_stereo_f32_to_16k_mono_i16(chunk)
                    if len(converted) > 0:
                        with self._lock:
                            self._buffer.append(converted)

            capture.stop()
            capture.close()
        except Exception:
            logger.exception("ProcessCapture error for PID %d", self._pid)
            self._active = False

    def read_chunk(self, num_samples: int = 4800) -> Optional[bytes]:
        with self._lock:
            if not self._buffer:
                return None
            return self._buffer.popleft()

    def stop(self) -> None:
        self._active = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._capture = None
        logger.info("ProcessCapture stopped")

    def is_active(self) -> bool:
        return self._active

    def list_audio_processes(self) -> list[ProcessInfo]:
        return list_window_processes()
