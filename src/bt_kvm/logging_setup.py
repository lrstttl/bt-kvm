"""Rotating file logging setup for bt-kvm."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import threading

LOG_MAX_BYTES = 2 * 1024 * 1024  # 2 MB per file
LOG_BACKUP_COUNT = 5             # Keep bt-kvm.log.1 .. bt-kvm.log.5


def get_app_dir() -> Path:
    """Return the directory containing the executable (or cwd in dev mode)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def get_log_dir() -> Path:
    """Return and ensure the logs directory exists."""
    log_dir = get_app_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


def setup_logging() -> Path:
    """Configure rotating file logging and uncaught exception hooks."""
    log_dir = get_log_dir()
    log_file = log_dir / "bt-kvm.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        filename=log_file,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # Also attach console handler only when running with an attached console
    if sys.stdout is not None and not getattr(sys, "frozen", False):
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)

    def _sys_excepthook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logging.getLogger("bt_kvm").critical(
            "未捕获的主线程异常", exc_info=(exc_type, exc_value, exc_tb)
        )

    def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
        logging.getLogger("bt_kvm").critical(
            "未捕获的子线程异常 (%s)",
            args.thread.name if args.thread else "unknown",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook

    return log_dir
