"""Japanese speech recognition with Haas-ja-v1.5, run by a local speech.cpp
server process (https://github.com/nyosegawa/speech.cpp)."""

from __future__ import annotations

import ctypes
import io
import logging
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Optional

import httpx
import numpy as np

from stt.segmented import SegmentedSTT
from stt.segmenter import SAMPLE_RATE

logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent.parent
STARTUP_TIMEOUT_S = 60.0


class HaasSTT(SegmentedSTT):
    def __init__(
        self,
        executable: str,
        model_path: str,
        segmenter_options: dict,
        keywords: Optional[list[str]] = None,
    ) -> None:
        super().__init__("ja", segmenter_options)
        self._executable = _resolve(executable)
        self._model_path = _resolve(model_path)
        self._keywords = keywords or []
        self._process: Optional[subprocess.Popen] = None
        self._job = None
        self._client: Optional[httpx.Client] = None
        self._lock = threading.Lock()  # guards the server against stop()

    @staticmethod
    def supported_languages() -> list[str]:
        return ["ja"]

    @staticmethod
    def available_models() -> list[str]:
        return ["haas-ja-v1.5"]

    def _load(self) -> None:
        for path, what in (
            (self._executable, "speech.cpp"),
            (self._model_path, "Haas model"),
        ):
            if not path.is_file():
                raise RuntimeError(f"{what} not found at {path} (see README: Haas + Hy-MT3)")
        with self._lock:
            self._start_server()

    def _start_server(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        logger.info("Starting speech.cpp server on port %d...", port)
        self._process = subprocess.Popen(
            [
                str(self._executable), "serve", str(self._model_path),
                "--host", "127.0.0.1", "--port", str(port),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._job = _kill_with_parent(self._process)
        log_tail: list[str] = []
        threading.Thread(
            target=_drain, args=(self._process.stderr, log_tail), daemon=True
        ).start()

        # trust_env=False: a system proxy must not intercept local requests
        self._client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}/v1", timeout=30.0, trust_env=False
        )
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise RuntimeError(
                    "speech.cpp exited at startup: " + " ".join(log_tail[-3:])
                )
            try:
                if self._client.get("/models").is_success:
                    logger.info("Haas model ready")
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.2)
        self._stop_server()
        raise RuntimeError("speech.cpp did not become ready in time")

    def _recognize(self, audio: np.ndarray) -> str:
        with self._lock:
            if not self._active:
                return ""
            try:
                return self._request(audio)
            except httpx.TransportError:
                logger.warning("speech.cpp server lost, restarting it")
                self._stop_server()
                self._start_server()
                return self._request(audio)

    def _request(self, audio: np.ndarray) -> str:
        response = self._client.post(
            "/audio/transcriptions",
            files={"file": ("utterance.wav", _to_wav(audio), "audio/wav")},
            data={"keywords[]": self._keywords} if self._keywords else None,
        )
        if response.is_error:
            raise RuntimeError(f"speech.cpp: {response.status_code} {response.text[:300]}")
        text = response.json()["text"].strip()
        logger.debug("Haas: %s", text)
        return text

    def _unload(self) -> None:
        with self._lock:
            self._stop_server()

    def _stop_server(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
        if self._process:
            self._process.terminate()
            try:
                self._process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None
        self._job = None


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


def _to_wav(audio: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(audio.astype("<i2").tobytes())
    return buffer.getvalue()


def _drain(stream, tail: list[str]) -> None:
    """Keep reading stderr: a full pipe would block the server."""
    for raw in stream:
        line = raw.decode("utf-8", errors="replace").strip()
        if line:
            tail.append(line)
            del tail[:-20]


class _JobHandle:
    def __init__(self, handle: int) -> None:
        self._handle = handle

    def __del__(self) -> None:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self._handle))


def _kill_with_parent(process: subprocess.Popen) -> Optional[_JobHandle]:
    """Tie the server to this process through a Windows job object, so that a
    crash here cannot leave it running and holding GPU memory."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    KILL_ON_JOB_CLOSE = 0x2000
    EXTENDED_LIMIT_INFORMATION = 9
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        logger.warning("Could not create a job object for speech.cpp")
        return None
    handle = _JobHandle(job)
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        ctypes.c_void_p(job), EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(limits), ctypes.sizeof(limits),
    ) and kernel32.AssignProcessToJobObject(
        ctypes.c_void_p(job), ctypes.c_void_p(int(process._handle))
    )
    if not ok:
        logger.warning("Could not tie speech.cpp to this process")
    return handle
