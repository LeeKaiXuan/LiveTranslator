from __future__ import annotations

import logging
import os
import sys
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path(__file__).parent.parent / "logs"
MAX_LOG_FILES = 5
MAX_LOG_SIZE = 5 * 1024 * 1024  # 5MB per file


_faulthandler_fd = None  # keep alive so faulthandler's fd isn't GC'd
# Set by setup_logging(); "-<instance>" when running a named instance so
# concurrent processes never share log/marker files (Windows file locking
# breaks RotatingFileHandler rollover across processes).
_instance_suffix = ""
_log_file: Path = LOG_DIR / "app.log"


def setup_logging(level: str = "INFO", instance: str | None = None) -> None:
    """Configure structured logging with console + rotating file output.

    Args:
        instance: Optional instance name (e.g. the config file stem) giving
            this process its own log, crash, and shutdown-marker files.
    """
    global _faulthandler_fd, _instance_suffix, _log_file
    _instance_suffix = f"-{instance}" if instance else ""
    _log_file = LOG_DIR / f"app{_instance_suffix}.log"
    LOG_DIR.mkdir(exist_ok=True)

    # Detect previous unclean shutdown
    clean_marker = LOG_DIR / f".clean_shutdown{_instance_suffix}"
    if not clean_marker.exists() and _log_file.exists():
        logging.getLogger(__name__).warning(
            "Previous session did not shut down cleanly (possible native crash)"
        )
    clean_marker.unlink(missing_ok=True)

    # Enable faulthandler for native crash diagnostics (SIGSEGV, SIGABRT, etc.)
    import faulthandler
    _faulthandler_fd = open(LOG_DIR / f"native_crash{_instance_suffix}.log", "w")
    faulthandler.enable(file=_faulthandler_fd, all_threads=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)  # Capture everything; handlers filter

    formatter = logging.Formatter(
        "%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler (user-visible level)
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(getattr(logging, level.upper(), logging.INFO))
    console.setFormatter(formatter)

    # File handler (always DEBUG for crash diagnostics)
    log_file = _log_file
    file_handler = RotatingFileHandler(
        log_file, maxBytes=MAX_LOG_SIZE, backupCount=MAX_LOG_FILES, encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(file_handler)

    # Suppress noisy loggers (websockets logs every audio frame at DEBUG)
    for name in ("websockets", "urllib3", "httpcore", "httpx", "PIL", "pystray", "google_genai.models"):
        logging.getLogger(name).setLevel(logging.WARNING)

    # Install global crash handlers
    _install_crash_handlers()

    logging.info("Logging initialized — file: %s", log_file)


def _install_crash_handlers() -> None:
    """Install handlers to capture unhandled exceptions and write crash logs."""

    def _excepthook(exc_type, exc_value, exc_tb):
        """Handle uncaught exceptions in the main thread."""
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logging.critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))
        _write_crash_log(exc_type, exc_value, exc_tb)
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook

    # Handle uncaught exceptions in threads
    import threading
    _original_excepthook = threading.excepthook

    def _thread_excepthook(args):
        if args.exc_type is SystemExit:
            return
        logging.critical(
            "Unhandled exception in thread '%s'",
            args.thread.name if args.thread else "unknown",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )
        _write_crash_log(args.exc_type, args.exc_value, args.exc_traceback, thread_name=args.thread.name if args.thread else "unknown")

    threading.excepthook = _thread_excepthook


def _write_crash_log(exc_type, exc_value, exc_tb, thread_name: str = "main") -> None:
    """Write a standalone crash log file with full context."""
    try:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        crash_file = LOG_DIR / f"crash{_instance_suffix}_{timestamp}.log"

        lines = [
            f"=== CRASH REPORT ===",
            f"Time: {datetime.now().isoformat()}",
            f"Thread: {thread_name}",
            f"Exception: {exc_type.__name__}: {exc_value}",
            f"",
            f"--- Traceback ---",
            *traceback.format_exception(exc_type, exc_value, exc_tb),
            f"",
            f"--- System Info ---",
            f"Python: {sys.version}",
            f"Platform: {sys.platform}",
            f"Executable: {sys.executable}",
            f"Working Dir: {os.getcwd()}",
            f"",
        ]

        # Include recent log entries for context
        log_file = _log_file
        if log_file.exists():
            try:
                recent = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                last_lines = recent[-50:]  # Last 50 lines
                lines.append("--- Recent Log (last 50 lines) ---")
                lines.extend(last_lines)
            except Exception:
                lines.append("(Could not read recent log)")

        crash_file.write_text("\n".join(lines), encoding="utf-8")
        print(f"\n*** Crash log saved to: {crash_file} ***\n", file=sys.stderr)

    except Exception:
        # Last resort — don't let crash logging itself crash
        pass


def mark_clean_shutdown() -> None:
    """Write a marker file so the next startup knows we exited cleanly."""
    try:
        (LOG_DIR / f".clean_shutdown{_instance_suffix}").write_text("ok")
    except Exception:
        pass
