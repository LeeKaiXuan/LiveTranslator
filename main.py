"""LiveTranslator — Real-time audio translation subtitle overlay."""

import sys
from pathlib import Path

# Ensure the project root is on the Python path
sys.path.insert(0, str(Path(__file__).parent))

from utils.log import setup_logging


def main() -> None:
    setup_logging()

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
