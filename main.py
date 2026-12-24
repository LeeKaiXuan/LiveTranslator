"""LiveTranslator — Real-time audio translation subtitle overlay."""

import argparse
import sys
from pathlib import Path

# Ensure the project root is on the Python path
sys.path.insert(0, str(Path(__file__).parent))

from core.version import VERSION
from utils.log import setup_logging


def main() -> None:
    parser = argparse.ArgumentParser(
        description="LiveTranslator — Real-time audio translation subtitle overlay."
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        default=None,
        help="Path to config YAML (default: config.yaml). "
        "Point each instance at its own file to run several at once "
        "(e.g. dual-stream translation).",
    )
    parser.add_argument("--version", action="version", version=f"LiveTranslator {VERSION}")
    args = parser.parse_args()

    instance = None
    if args.config:
        from core.config import set_config_path
        set_config_path(args.config)
        # Per-instance log/crash files so two processes never share one file
        instance = Path(args.config).stem

    # Two processes on one config would fight over its port and log files
    from core.config import get_config_path, move_api_keys
    from core.instance import RELOAD, STOP, claim, listen
    if not claim(get_config_path()):
        sys.exit(f"LiveTranslator is already running with {get_config_path()}")
    listen(get_config_path(), STOP, RELOAD)

    setup_logging(instance=instance)

    import logging
    logger = logging.getLogger(__name__)
    logger.info("LiveTranslator %s", VERSION)
    move_api_keys(get_config_path())

    try:
        from core.app import Application
        app = Application()
        app.run()
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    except SystemExit:
        pass
    except Exception:
        logger.critical("Fatal error in main", exc_info=True)
        raise


if __name__ == "__main__":
    main()
