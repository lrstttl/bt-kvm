"""System tray icon and menu for bt-kvm with multi-device selector."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw
import pystray


def _make_icon(fill_color: str, ring_color: str) -> Image.Image:
    """Render a clean 64x64 circular status badge for the system tray."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=ring_color)
    draw.ellipse((10, 10, 54, 54), fill=fill_color)
    draw.line([(32, 16), (32, 48)], fill="#FFFFFF", width=4)
    draw.line([(32, 16), (44, 26), (22, 38)], fill="#FFFFFF", width=3)
    draw.line([(22, 26), (44, 38), (32, 48)], fill="#FFFFFF", width=3)
    return img


class TrayController:
    """Manages the Windows system tray icon and context menu."""

    def __init__(
        self,
        log_dir: Path,
        on_toggle_mode: Callable[[], None],
        on_select_device: Callable[[str], None],
        on_refresh_adv: Callable[[], None],
        is_autostart: Callable[[], bool],
        on_toggle_autostart: Callable[[bool], None],
        on_exit: Callable[[], None],
    ) -> None:
        self._log_dir = log_dir
        self._on_toggle_mode = on_toggle_mode
        self._on_select_device = on_select_device
        self._on_refresh_adv = on_refresh_adv
        self._is_autostart = is_autostart
        self._on_toggle_autostart = on_toggle_autostart
        self._on_exit = on_exit

        self._phone_mode = False
        # [(device_id, name, is_active), ...]
        self._devices: list[tuple[str, str, bool]] = []

        self._icons = {
            "pc_disconnected": _make_icon("#4B5563", "#9CA3AF"),   # Gray
            "pc_connected": _make_icon("#16A34A", "#86EFAC"),      # Green
            "phone": _make_icon("#2563EB", "#93C5FD"),             # Blue
        }

        self._icon = pystray.Icon(
            name="bt-kvm",
            icon=self._icons["pc_disconnected"],
            title=self._build_title(),
            menu=self._build_menu(),
        )

    def _active_device_name(self) -> str | None:
        for _, name, is_active in self._devices:
            if is_active:
                return name
        return None

    def _build_title(self) -> str:
        mode_str = "手机模式" if self._phone_mode else "电脑模式"
        active_name = self._active_device_name()
        if active_name:
            conn_str = f"目标: {active_name} (共{len(self._devices)}台)"
        else:
            conn_str = "未连接设备"
        return f"蓝牙键鼠 | {mode_str} | {conn_str}"[:127]

    def _build_device_items(self):
        if not self._devices:
            yield pystray.MenuItem("(暂无已连接蓝牙设备)", None, enabled=False)
            return
        for dev_id, name, is_active in self._devices:
            def _make_handler(target_id: str):
                return lambda icon, item: self._on_select_device(target_id)

            def _make_checked(active: bool):
                return lambda item: active

            yield pystray.MenuItem(
                name,
                _make_handler(dev_id),
                checked=_make_checked(is_active),
                radio=True,
            )

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(lambda item: self._build_title(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("切换 电脑 / 手机 (Alt+·)", self._handle_toggle),
            pystray.MenuItem(
                "选择控制设备 (Alt+Shift+·)",
                pystray.Menu(self._build_device_items),
            ),
            pystray.MenuItem("刷新蓝牙广播", self._handle_refresh_adv),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "开机自动启动",
                self._handle_toggle_autostart,
                checked=lambda item: self._is_autostart(),
            ),
            pystray.MenuItem("打开日志目录", self._handle_open_logs),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self._handle_exit),
        )

    def _refresh(self) -> None:
        if self._phone_mode:
            self._icon.icon = self._icons["phone"]
        elif self._devices:
            self._icon.icon = self._icons["pc_connected"]
        else:
            self._icon.icon = self._icons["pc_disconnected"]
        self._icon.title = self._build_title()
        self._icon.update_menu()

    def set_phone_mode(self, enabled: bool) -> None:
        self._phone_mode = enabled
        self._refresh()

    def set_devices(self, devices: list[tuple[str, str, bool]]) -> None:
        self._devices = list(devices)
        self._refresh()

    def _handle_toggle(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self._on_toggle_mode()

    def _handle_refresh_adv(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self._on_refresh_adv()

    def _handle_toggle_autostart(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self._on_toggle_autostart(not self._is_autostart())
        self._icon.update_menu()

    def _handle_open_logs(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        try:
            os.startfile(str(self._log_dir))
        except Exception:
            pass

    def _handle_exit(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self._icon.stop()
        self._on_exit()

    def run(self) -> None:
        """Run the tray icon event loop (blocking on main thread)."""
        self._icon.run()

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:
            pass
