"""Starts the local Ollama server when it isn't running yet."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

STARTUP_TIMEOUT_S = 90.0  # the first start after a reboot can take 30 s


def ensure_running(base_url: str) -> bool:
    """Return whether Ollama answers at base_url, starting it if it is local.

    The server is left running afterwards, as other programs may use it too.
    It frees the GPU by itself some minutes after the last translation.
    """
    url = urlsplit(base_url)
    root = f"{url.scheme}://{url.netloc}"
    if _answers(root):
        return True
    if url.hostname not in ("127.0.0.1", "localhost"):
        return False
    executable = _find_executable()
    if executable is None:
        logger.error("Ollama is not installed")
        return False

    logger.info("Ollama is not running, starting it")
    process = subprocess.Popen(
        [executable, "serve"],
        env=os.environ | {"OLLAMA_HOST": url.netloc},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while time.monotonic() < deadline:
        if _answers(root):
            logger.info("Ollama started")
            return True
        if process.poll() is not None:
            # Possibly because another instance took the port meanwhile
            return _answers(root)
        time.sleep(0.3)
    logger.error("Ollama did not start in time")
    return False


def _answers(root: str) -> bool:
    try:
        return httpx.get(f"{root}/api/version", timeout=2.0, trust_env=False).is_success
    except httpx.HTTPError:
        return False


def _find_executable() -> Optional[str]:
    if found := shutil.which("ollama"):
        return found
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"
    return str(default) if default.is_file() else None
