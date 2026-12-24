"""Running several LiveTranslator instances, one per config file.

The launcher and the instances are separate processes. They find each other
through named Windows objects: a mutex says which configs are running, and
events carry the commands below. Settings travel in the config file itself.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

import yaml

from core.config import AppConfig, save_config
from core.types import AudioSourceType

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = "config.yaml"
LAUNCHER = ROOT / "launcher.py"
FIRST_PORT = 8765

# Launcher -> instance
STOP = "stop"
RELOAD = "reload"  # the config file has changed
# Instance -> launcher
SHOW = "show"  # come to the front, with this config selected

_SYNCHRONIZE = 0x00100000
_EVENT_MODIFY_STATE = 0x0002
_ERROR_ALREADY_EXISTS = 183

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.restype = ctypes.c_void_p
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.OpenMutexW.restype = ctypes.c_void_p
_kernel32.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.CreateEventW.restype = ctypes.c_void_p
_kernel32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.OpenEventW.restype = ctypes.c_void_p
_kernel32.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.SetEvent.argtypes = [ctypes.c_void_p]
_kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

# Held until the process exits; Windows then releases them
_claimed = None
_events: dict[str, int] = {}


def _mutex_name(config_path: Path) -> str:
    key = os.path.normcase(Path(config_path).resolve())
    return "Local\\LiveTranslator-" + hashlib.sha1(key.encode("utf-8")).hexdigest()


def _event_name(path: Path, command: str) -> str:
    return f"{_mutex_name(path)}-{command}"


def claim(path: Path) -> bool:
    """Mark this process as the one running path (a config file, or LAUNCHER).
    False if another process already is."""
    global _claimed
    handle = _kernel32.CreateMutexW(None, False, _mutex_name(path))
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    _claimed = handle
    return True


def is_running(config_path: Path) -> bool:
    handle = _kernel32.OpenMutexW(_SYNCHRONIZE, False, _mutex_name(config_path))
    if not handle:
        return False
    _kernel32.CloseHandle(handle)
    return True


def listen(path: Path, *commands: str) -> None:
    """Start accepting commands about path from other processes."""
    for command in commands:
        name = _event_name(path, command)
        if name not in _events:
            # Auto-reset: each command is received once, even one sent before
            # received() is first called
            _events[name] = _kernel32.CreateEventW(None, False, False, name)


def received(path: Path, command: str) -> bool:
    handle = _events.get(_event_name(path, command))
    return handle is not None and _kernel32.WaitForSingleObject(handle, 0) == 0


def send(path: Path, command: str) -> bool:
    """Send a command to the process listening for it. False if there is none."""
    handle = _kernel32.OpenEventW(_EVENT_MODIFY_STATE, False, _event_name(path, command))
    if not handle:
        return False
    _kernel32.SetEvent(handle)
    _kernel32.CloseHandle(handle)
    return True


def open_launcher(config_path: Path) -> None:
    """Show the launcher with config_path selected, starting it if needed."""
    if not send(config_path, SHOW):
        _spawn(LAUNCHER, "--select", str(Path(config_path).resolve()))


def list_configs(root: Path = ROOT) -> list[Path]:
    """Config files in the project folder, the default one first."""
    return sorted(
        root.glob("config*.yaml"), key=lambda p: (p.name != DEFAULT_CONFIG, p.name.lower())
    )


def read_config(path: Path) -> AppConfig:
    """Like load_config, but raises on a broken file instead of using defaults,
    so that saving afterwards can't wipe the user's settings."""
    return AppConfig(**(yaml.safe_load(path.read_text(encoding="utf-8")) or {}))


def create_config(
    name: str, port: int, copy_from: Optional[Path] = None, root: Path = ROOT
) -> Path:
    """Create config-<name>.yaml, set up to run beside the config it copies."""
    name = name.strip()
    if not name or name.endswith(".") or re.search(r'[\\/:*?"<>|\x00-\x1f]', name):
        raise ValueError('Enter a name without \\ / : * ? " < > |')
    path = root / f"config-{name}.yaml"
    if path.exists():
        raise ValueError(f"{path.name} already exists")

    if copy_from:
        config = read_config(copy_from)
        config.display.click_through = False
        if config.display.position_x is not None and config.display.position_y is not None:
            config.display.position_x += 40
            config.display.position_y += 40
    else:
        config = AppConfig()
        config.audio.source_type = AudioSourceType.CHROME_TAB
    # Hotkeys are system-wide, so only the first config gets them
    config.hotkeys.enabled = not list_configs(root)
    config.audio.ws_port = port
    save_config(config, path)
    return path


def next_free_port(used: Iterable[int]) -> int:
    used = set(used)
    port = FIRST_PORT
    while port in used:
        port += 1
    return port


def port_is_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _spawn(script: Path, *args: str) -> subprocess.Popen:
    """Run a script in its own process, which outlives this one."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # no console window
    python = str(pythonw if pythonw.exists() else sys.executable)
    return subprocess.Popen([python, str(script), *args], cwd=ROOT)


def start(config_path: Path) -> subprocess.Popen:
    """Start LiveTranslator with a config."""
    # The default config is passed implicitly, so that it logs to app.log
    args = [] if config_path == ROOT / DEFAULT_CONFIG else ["--config", str(config_path)]
    return _spawn(ROOT / "main.py", *args)
