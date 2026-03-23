from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any

from core.events import EventBus

logger = logging.getLogger(__name__)

PLUGINS_DIR = Path("plugins/user")


def load_plugins(event_bus: EventBus) -> list[Any]:
    """Discover and load user plugins from the plugins/user directory."""
    loaded = []
    if not PLUGINS_DIR.exists():
        return loaded

    for plugin_file in sorted(PLUGINS_DIR.glob("*.py")):
        if plugin_file.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                f"plugins.user.{plugin_file.stem}", plugin_file
            )
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                if hasattr(module, "register"):
                    module.register(event_bus)
                    loaded.append(module)
                    logger.info("Loaded plugin: %s", plugin_file.name)
        except Exception:
            logger.exception("Failed to load plugin: %s", plugin_file.name)
    return loaded
