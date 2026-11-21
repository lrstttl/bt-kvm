"""Windows per-user autostart registry helper (no admin required)."""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import winreg

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "bt-kvm"

log = logging.getLogger(__name__)


def _launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    return f'"{Path(sys.executable).resolve()}" -m bt_kvm.main'


def is_autostart_enabled() -> bool:
    """Return True if bt-kvm is registered in HKCU Run."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    """Enable or disable per-user Windows startup for bt-kvm."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                cmd = _launch_command()
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
                log.info("已开启开机自启: %s", cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                    log.info("已关闭开机自启")
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        log.error("设置开机自启失败: %s", exc)
        return False
