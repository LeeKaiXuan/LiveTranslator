from __future__ import annotations

import asyncio
import logging
import threading
from collections import deque
from typing import Optional

from audio.base import AudioSource
from audio.process_capture import _convert_48k_stereo_f32_to_16k_mono_i16

logger = logging.getLogger(__name__)


class ChromeTabCaptureSource(AudioSource):
    """Receive audio from a Chrome extension via WebSocket.

    The Chrome extension captures a single tab's audio using chrome.tabCapture,
    processes it through an AudioWorklet into 48kHz stereo float32, and sends
    binary WebSocket frames to this server.
    """

    def __init__(self, port: int = 8765) -> None:
        self._port = port
        self._active = False
        self._buffer: deque[bytes] = deque(maxlen=500)
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._connected = False
        self._client_ws = None  # the single active client connection

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self._thread = threading.Thread(target=self._server_loop, daemon=True)
        self._thread.start()
        logger.info("ChromeTabCapture WebSocket server starting on port %d", self._port)

    def _server_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._run_server())
        except Exception:
            if self._active:
                logger.exception("WebSocket server error")
        finally:
            try:
                self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            except Exception:
                pass
            self._loop.close()
            self._loop = None

    async def _run_server(self) -> None:
        import websockets.asyncio.server

        self._stop_event = asyncio.Event()

        async with websockets.asyncio.server.serve(
            self._handle_client,
            "127.0.0.1",  # the extension runs on this machine; stay off the network
            self._port,
        ) as server:
            logger.info("WebSocket server listening on ws://localhost:%d", self._port)
            await self._stop_event.wait()

    async def _handle_client(self, websocket) -> None:
        # Only one client may feed audio at a time. The newest connection
        # wins (extension reload/reconnect); actually close the old one and
        # drop its buffered audio so two streams never interleave.
        old = self._client_ws
        if old is not None:
            logger.warning("New WebSocket client connected, closing previous")
            try:
                await old.close()
            except Exception:
                pass
        self._client_ws = websocket
        with self._lock:
            self._buffer.clear()
        self._connected = True
        logger.info("Chrome extension connected")
        try:
            async for message in websocket:
                if not self._active:
                    break
                if self._client_ws is not websocket:
                    break  # superseded by a newer client
                if isinstance(message, bytes) and len(message) > 0:
                    converted = _convert_48k_stereo_f32_to_16k_mono_i16(message)
                    if len(converted) > 0:
                        with self._lock:
                            self._buffer.append(converted)
        except Exception:
            if self._active:
                logger.warning("WebSocket client disconnected")
        finally:
            if self._client_ws is websocket:
                self._client_ws = None
                self._connected = False
                logger.info("Chrome extension disconnected")

    def read_chunk(self, num_samples: int = 4800) -> Optional[bytes]:
        with self._lock:
            if not self._buffer:
                return None
            return self._buffer.popleft()

    def stop(self) -> None:
        self._active = False
        loop = self._loop
        stop_event = self._stop_event
        if loop is not None and stop_event is not None:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(stop_event.set)
            except RuntimeError:
                pass  # Loop already closed
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._connected = False
        self._client_ws = None
        self._thread = None
        self._stop_event = None
        logger.info("ChromeTabCapture stopped")

    def is_active(self) -> bool:
        return self._active

    @property
    def is_connected(self) -> bool:
        return self._connected
