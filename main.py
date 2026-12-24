"""LiveTranslator — Real-time audio translation subtitle overlay."""

import argparse
import sys
from pathlib import Path

# Ensure the project root is on the Python path
sys.path.insert(0, str(Path(__file__).parent))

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
    args = parser.parse_args()

    instance = None
    if args.config:
        from core.config import set_config_path
        set_config_path(args.config)
        # Per-instance log/crash files so two processes never share one file
        instance = Path(args.config).stem

    setup_logging(instance=instance)

    import logging
    logger = logging.getLogger(__name__)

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
