"""Entry point for bt-kvm: tray-only Windows app with multi-device selection and rotating logs."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import sys
import threading
import winsound

from bt_kvm.autostart import is_autostart_enabled, set_autostart
from bt_kvm.ble_hid import BleHidServer
from bt_kvm.input_hook import InputHookManager
from bt_kvm.logging_setup import setup_logging
from bt_kvm.tray import TrayController

ERROR_ALREADY_EXISTS = 183
log = logging.getLogger("bt_kvm")


def _acquire_single_instance_mutex() -> ctypes.c_void_p | None:
    """Ensure only one instance of bt-kvm runs at a time."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, "Local\\bt_kvm_single_instance")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        if handle:
            kernel32.CloseHandle(handle)
        return None
    return handle


def _beep_async(freq: int, duration_ms: int = 50) -> None:
    threading.Thread(
        target=lambda: winsound.Beep(freq, duration_ms),
        daemon=True,
    ).start()


def main() -> None:
    log_dir = setup_logging()
    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        log.warning("检测到 bt-kvm 已在运行中，本次启动退出。")
        sys.exit(0)

    log.info("bt-kvm 启动中，日志目录: %s", log_dir)

    ble_ready = threading.Event()
    ble_error: list[Exception] = []
    loop_holder: list[asyncio.AbstractEventLoop] = []
    stop_event_holder: list[asyncio.Event] = []
    queue_holder: list[asyncio.Queue[tuple[str, bytes | str]]] = []
    tray_holder: list[TrayController] = []

    def on_devices_change(devices: list[tuple[str, str, bool]]) -> None:
        if devices:
            desc = ", ".join(f"{name}{'*' if active else ''}" for _, name, active in devices)
            log.info("已连接设备列表更新: [%s]", desc)
        else:
            log.info("当前无已连接蓝牙设备，等待连接...")
        if tray_holder:
            tray_holder[0].set_devices(devices)

    def _ble_thread() -> None:
        async def _runner() -> None:
            loop = asyncio.get_running_loop()
            loop_holder.append(loop)
            queue: asyncio.Queue[tuple[str, bytes | str]] = asyncio.Queue(maxsize=256)
            queue_holder.append(queue)
            stop_event = asyncio.Event()
            stop_event_holder.append(stop_event)

            server = BleHidServer(loop=loop, on_devices_change=on_devices_change)
            try:
                await server.start()
            except Exception as exc:
                ble_error.append(exc)
                ble_ready.set()
                return

            log.info("BLE HID 服务已启动并开始广播 (0x1812)")
            ble_ready.set()

            while not stop_event.is_set():
                get_task = asyncio.create_task(queue.get())
                stop_task = asyncio.create_task(stop_event.wait())
                _, pending = await asyncio.wait(
                    {get_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
                )
                for p in pending:
                    p.cancel()
                if stop_event.is_set():
                    break
                kind, payload = get_task.result()
                try:
                    if kind == "kbd" and isinstance(payload, bytes):
                        await server.send_keyboard_report(payload)
                    elif kind == "mouse" and isinstance(payload, bytes):
                        await server.send_mouse_report(payload)
                    elif kind == "release":
                        await server.release_all()
                    elif kind == "select" and isinstance(payload, str):
                        await server.set_active_device(payload)
                    elif kind == "cycle":
                        name = await server.cycle_active_device()
                        if name:
                            _beep_async(660, 40)
                    elif kind == "refresh":
                        server.restart_advertising()
                except Exception as exc:
                    log.debug("处理蓝牙任务失败 (%s): %s", kind, exc)

            server.stop()
            log.info("BLE HID 服务已停止")

        asyncio.run(_runner())

    ble_thread = threading.Thread(target=_ble_thread, name="ble-loop", daemon=True)
    ble_thread.start()
    ble_ready.wait(timeout=10.0)

    if ble_error:
        log.error("BLE HID 初始化失败: %s", ble_error[0], exc_info=ble_error[0])
        sys.exit(1)

    if not loop_holder or not queue_holder:
        log.error("BLE 后台线程初始化超时")
        sys.exit(1)

    loop = loop_holder[0]
    queue = queue_holder[0]

    def enqueue(kind: str, payload: bytes | str) -> None:
        def _put() -> None:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait((kind, payload))

        if not loop.is_closed():
            loop.call_soon_threadsafe(_put)

    def on_mode_change(phone_mode: bool) -> None:
        if phone_mode:
            _beep_async(880, 50)
            log.info("切换至 [手机模式]")
        else:
            _beep_async(440, 50)
            log.info("切换至 [电脑模式]")
        if tray_holder:
            tray_holder[0].set_phone_mode(phone_mode)

    hooks = InputHookManager(
        on_keyboard_report=lambda r: enqueue("kbd", r),
        on_mouse_report=lambda r: enqueue("mouse", r),
        on_release_all=lambda: enqueue("release", b""),
        on_mode_change=on_mode_change,
        on_cycle_device=lambda: enqueue("cycle", ""),
    )
    hooks.start()
    log.info("全局键鼠钩子已安装 (切换: Alt+·, 换设备: Alt+Shift+·, 逃生: 3x Esc)")

    def on_exit() -> None:
        log.info("收到退出指令，正在清理资源...")
        hooks.stop()
        if stop_event_holder and not loop.is_closed():
            loop.call_soon_threadsafe(stop_event_holder[0].set)
        ble_thread.join(timeout=2.0)
        log.info("bt-kvm 已退出")

    tray = TrayController(
        log_dir=log_dir,
        on_toggle_mode=hooks.toggle_mode,
        on_select_device=lambda dev_id: enqueue("select", dev_id),
        on_refresh_adv=lambda: enqueue("refresh", ""),
        is_autostart=is_autostart_enabled,
        on_toggle_autostart=set_autostart,
        on_exit=on_exit,
    )
    tray_holder.append(tray)

    try:
        tray.run()
    finally:
        on_exit()


if __name__ == "__main__":
    main()
