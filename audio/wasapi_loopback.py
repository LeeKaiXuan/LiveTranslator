from __future__ import annotations

import array
import logging
import struct
import threading
from collections import deque
from typing import Optional

from audio.base import AudioSource
from core.types import AudioDevice

logger = logging.getLogger(__name__)

TARGET_RATE = 16000
TARGET_CHANNELS = 1
TARGET_WIDTH = 2  # 16-bit


def _resample_linear(data: bytes, src_rate: int, dst_rate: int, channels: int) -> bytes:
    """Simple linear interpolation resampler."""
    if not data or len(data) < 2:
        return b""
    num_samples = len(data) // 2
    if num_samples == 0:
        return b""
    if src_rate == dst_rate and channels == 1:
        return data
    try:
        samples = struct.unpack(f"<{num_samples}h", data[:num_samples * 2])
    except struct.error:
        return b""
    # Convert to mono if needed
    if channels > 1:
        mono = []
        for i in range(0, len(samples) - channels + 1, channels):
            mono.append(sum(samples[i : i + channels]) // channels)
        samples = mono
    if not samples:
        return b""
    if src_rate == dst_rate:
        return struct.pack(f"<{len(samples)}h", *samples)
    ratio = src_rate / dst_rate
    out_len = int(len(samples) / ratio)
    if out_len <= 0:
        return b""
    out = array.array("h")
    for i in range(out_len):
        src_idx = i * ratio
        idx = int(src_idx)
        frac = src_idx - idx
        if idx + 1 < len(samples):
            val = int(samples[idx] * (1 - frac) + samples[idx + 1] * frac)
        elif idx < len(samples):
            val = samples[idx]
        else:
            val = 0
        val = max(-32768, min(32767, val))
        out.append(val)
    return out.tobytes()


class WasapiLoopbackSource(AudioSource):
    """Capture all system audio via WASAPI loopback using PyAudioWPatch."""

    def __init__(self, device_id: Optional[int] = None) -> None:
        self._device_id = device_id
        self._active = False
        self._buffer: deque[bytes] = deque(maxlen=500)
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._pa = None

    def start(self) -> None:
        if self._active:
            return
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            raise RuntimeError(
                "pyaudiowpatch is not installed. Install with: pip install pyaudiowpatch"
            )
        self._active = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()
        logger.info("WASAPI Loopback started")

    def _capture_loop(self) -> None:
        import pyaudiowpatch as pyaudio

        pa = None
        stream = None
        try:
            pa = pyaudio.PyAudio()
            self._pa = pa

            # Find loopback device
            if self._device_id is not None:
                device_info = pa.get_device_info_by_index(self._device_id)
            else:
                device_info = self._find_loopback_device(pa)

            if device_info is None:
                logger.error("No loopback device found")
                self._active = False
                return

            src_rate = int(device_info["defaultSampleRate"])
            src_channels = max(1, int(device_info["maxInputChannels"]))

            # Sanity check
            if src_rate <= 0 or src_rate > 192000:
                logger.error("Invalid sample rate %d from device %s", src_rate, device_info["name"])
                self._active = False
                return

            logger.info(
                "Using loopback device: %s (rate=%d, channels=%d)",
                device_info["name"],
                src_rate,
                src_channels,
            )

            frames_per_buffer = src_rate // 10
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=src_channels,
                rate=src_rate,
                input=True,
                input_device_index=int(device_info["index"]),
                frames_per_buffer=frames_per_buffer,
            )

            while self._active:
                try:
                    data = stream.read(frames_per_buffer, exception_on_overflow=False)
                    if data and len(data) > 0:
                        resampled = _resample_linear(data, src_rate, TARGET_RATE, src_channels)
                        if resampled and len(resampled) > 0:
                            with self._lock:
                                self._buffer.append(resampled)
                except OSError as e:
                    logger.debug("Audio read error: %s", e)
                    import time
                    time.sleep(0.05)
                    continue
                except Exception as e:
                    logger.warning("Audio processing error: %s", e)
                    import time
                    time.sleep(0.05)
                    continue

        except Exception:
            logger.exception("WASAPI Loopback capture error")
        finally:
            self._active = False
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
            self._pa = None

    def _find_loopback_device(self, pa) -> Optional[dict]:
        """Find the default loopback device."""
        try:
            wasapi_info = pa.get_host_api_info_by_type(
                13  # paWASAPI
            )
        except OSError:
            wasapi_info = None

        # Look for loopback devices
        for i in range(pa.get_device_count()):
            dev = pa.get_device_info_by_index(i)
            if dev.get("isLoopbackDevice", False):
                return dev

        # Fallback: look for Stereo Mix keywords
        keywords = ["stereo mix", "立體聲混音", "cable output", "what u hear", "loopback"]
        for i in range(pa.get_device_count()):
            dev = pa.get_device_info_by_index(i)
            name_lower = dev["name"].lower()
            if any(kw in name_lower for kw in keywords) and dev["maxInputChannels"] > 0:
                return dev

        return None

    def read_chunk(self, num_samples: int = 4800) -> Optional[bytes]:
        with self._lock:
            if not self._buffer:
                return None
            return self._buffer.popleft()

    def stop(self) -> None:
        self._active = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        logger.info("WASAPI Loopback stopped")

    def is_active(self) -> bool:
        return self._active

    def list_devices(self) -> list[AudioDevice]:
        devices = []
        try:
            import pyaudiowpatch as pyaudio

            pa = pyaudio.PyAudio()
            for i in range(pa.get_device_count()):
                dev = pa.get_device_info_by_index(i)
                if dev["maxInputChannels"] > 0:
                    devices.append(
                        AudioDevice(
                            index=i,
                            name=dev["name"],
                            channels=int(dev["maxInputChannels"]),
                            sample_rate=int(dev["defaultSampleRate"]),
                            is_loopback=dev.get("isLoopbackDevice", False),
                        )
                    )
            pa.terminate()
        except ImportError:
            logger.warning("pyaudiowpatch not installed")
        except Exception:
            logger.exception("Failed to list audio devices")
        return devices
