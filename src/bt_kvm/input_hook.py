"""Windows low-level keyboard and mouse hooks with Alt+` toggle and fail-safe."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading
import time
from typing import Callable

from bt_kvm.hid_descriptor import build_keyboard_report, build_mouse_report
from bt_kvm.keymap import VK_TO_HID, VK_TO_MODIFIER

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C

VK_SHIFT = 0x10
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_ESCAPE = 0x1B
VK_OEM_3 = 0xC0  # ` / ~ / · key
LLKHF_ALTDOWN = 0x20
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL


class InputHookManager:
    """Captures global keyboard & mouse input and routes to phone when toggled."""

    def __init__(
        self,
        on_keyboard_report: Callable[[bytes], None],
        on_mouse_report: Callable[[bytes], None],
        on_release_all: Callable[[], None],
        on_mode_change: Callable[[bool], None],
        on_cycle_device: Callable[[], None] | None = None,
    ) -> None:
        self._on_keyboard_report = on_keyboard_report
        self._on_mouse_report = on_mouse_report
        self._on_release_all = on_release_all
        self._on_mode_change = on_mode_change
        self._on_cycle_device = on_cycle_device

        self._phone_mode = False
        self._suppress_tilde_up = False
        self._tilde_down = False
        self._esc_timestamps: list[float] = []

        self._modifiers = 0
        self._pressed_keys: list[int] = []
        self._mouse_buttons = 0
        self._anchor_x = 0
        self._anchor_y = 0

        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._kbd_hook: wintypes.HHOOK | None = None
        self._mouse_hook: wintypes.HHOOK | None = None
        self._kbd_proc: HOOKPROC | None = None
        self._mouse_proc: HOOKPROC | None = None
        self._ready = threading.Event()
        self._start_error: Exception | None = None

    @property
    def phone_mode(self) -> bool:
        return self._phone_mode

    def toggle_mode(self) -> None:
        """Toggle between PC and phone mode (safe to call from tray menu)."""
        self._set_phone_mode(not self._phone_mode)

    def start(self) -> None:
        """Start the Win32 message-pump thread and install hooks."""
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass
        self._thread = threading.Thread(target=self._run_loop, name="win32-hooks", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)
        if self._start_error is not None:
            raise self._start_error

    def stop(self) -> None:
        """Remove hooks and stop the message-pump thread."""
        if self._phone_mode:
            self._set_phone_mode(False)
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run_loop(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        self._kbd_proc = HOOKPROC(self._keyboard_proc)
        self._mouse_proc = HOOKPROC(self._mouse_proc_fn)

        self._kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc, None, 0)
        self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, None, 0)

        if not self._kbd_hook or not self._mouse_hook:
            err = ctypes.get_last_error()
            self._cleanup_hooks()
            self._start_error = OSError(err, f"安装全局键鼠钩子失败 (WinError {err})")
            self._ready.set()
            return

        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self._cleanup_hooks()

    def _cleanup_hooks(self) -> None:
        if self._kbd_hook:
            user32.UnhookWindowsHookEx(self._kbd_hook)
            self._kbd_hook = None
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None

    def _set_phone_mode(self, enabled: bool) -> None:
        if self._phone_mode == enabled:
            return
        self._phone_mode = enabled
        self._modifiers = 0
        self._pressed_keys.clear()
        self._mouse_buttons = 0

        if enabled:
            pt = wintypes.POINT()
            if user32.GetCursorPos(ctypes.byref(pt)):
                self._anchor_x = pt.x
                self._anchor_y = pt.y
        else:
            self._on_release_all()

        self._on_mode_change(enabled)

    def _keyboard_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code < 0:
            return user32.CallNextHookEx(self._kbd_hook, n_code, w_param, l_param)

        kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if kb.flags & LLKHF_INJECTED:
            return user32.CallNextHookEx(self._kbd_hook, n_code, w_param, l_param)

        is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)
        vk = kb.vkCode
        alt_down = bool(kb.flags & LLKHF_ALTDOWN)

        # Hotkeys:
        #   Alt + ·        -> Toggle PC / Phone mode
        #   Alt + Shift + · -> Cycle active Bluetooth target device
        if vk == VK_OEM_3:
            if is_down and alt_down:
                if not self._tilde_down:
                    self._tilde_down = True
                    self._suppress_tilde_up = True
                    shift_down = bool(
                        (user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                        or (user32.GetAsyncKeyState(VK_LSHIFT) & 0x8000)
                        or (user32.GetAsyncKeyState(VK_RSHIFT) & 0x8000)
                    )
                    if shift_down and self._on_cycle_device is not None:
                        self._on_cycle_device()
                    else:
                        self._set_phone_mode(not self._phone_mode)
                return 1
            if is_up:
                self._tilde_down = False
                if self._suppress_tilde_up:
                    self._suppress_tilde_up = False
                    return 1

        # Fail-safe: 3x Esc within 1.2s forces return to PC mode
        if vk == VK_ESCAPE and is_down and self._phone_mode:
            now = time.monotonic()
            self._esc_timestamps = [t for t in self._esc_timestamps if now - t <= 1.2]
            self._esc_timestamps.append(now)
            if len(self._esc_timestamps) >= 3:
                self._esc_timestamps.clear()
                self._set_phone_mode(False)
                return 1

        if not self._phone_mode:
            return user32.CallNextHookEx(self._kbd_hook, n_code, w_param, l_param)

        # Ignore physical Alt keyup right after toggling into phone_mode so PC doesn't stick Alt
        if is_up and vk in (0xA4, 0xA5, 0x12) and not (self._modifiers & VK_TO_MODIFIER[vk]):
            return user32.CallNextHookEx(self._kbd_hook, n_code, w_param, l_param)

        changed = False
        if vk in VK_TO_MODIFIER:
            bit = VK_TO_MODIFIER[vk]
            if is_down and not (self._modifiers & bit):
                self._modifiers |= bit
                changed = True
            elif is_up and (self._modifiers & bit):
                self._modifiers &= ~bit
                changed = True
        elif vk in VK_TO_HID:
            hid = VK_TO_HID[vk]
            if is_down and hid not in self._pressed_keys:
                if len(self._pressed_keys) < 6:
                    self._pressed_keys.append(hid)
                    changed = True
            elif is_up and hid in self._pressed_keys:
                self._pressed_keys.remove(hid)
                changed = True

        if changed:
            self._on_keyboard_report(build_keyboard_report(self._modifiers, self._pressed_keys))

        return 1

    def _mouse_proc_fn(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code < 0 or not self._phone_mode:
            return user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param)

        ms = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        if ms.flags & LLMHF_INJECTED:
            return user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param)

        if w_param == WM_MOUSEMOVE:
            dx = ms.pt.x - self._anchor_x
            dy = ms.pt.y - self._anchor_y
            while dx != 0 or dy != 0:
                step_x = max(-127, min(127, dx))
                step_y = max(-127, min(127, dy))
                self._on_mouse_report(build_mouse_report(self._mouse_buttons, step_x, step_y, 0))
                dx -= step_x
                dy -= step_y
            return 1

        btn_map = {
            WM_LBUTTONDOWN: (0x01, True),
            WM_LBUTTONUP: (0x01, False),
            WM_RBUTTONDOWN: (0x02, True),
            WM_RBUTTONUP: (0x02, False),
            WM_MBUTTONDOWN: (0x04, True),
            WM_MBUTTONUP: (0x04, False),
        }
        if w_param in btn_map:
            mask, down = btn_map[w_param]
            if down:
                self._mouse_buttons |= mask
            else:
                self._mouse_buttons &= ~mask
            self._on_mouse_report(build_mouse_report(self._mouse_buttons, 0, 0, 0))
            return 1

        if w_param in (WM_XBUTTONDOWN, WM_XBUTTONUP):
            xbtn = (ms.mouseData >> 16) & 0xFFFF
            mask = 0x08 if xbtn == 1 else (0x10 if xbtn == 2 else 0)
            if mask:
                if w_param == WM_XBUTTONDOWN:
                    self._mouse_buttons |= mask
                else:
                    self._mouse_buttons &= ~mask
                self._on_mouse_report(build_mouse_report(self._mouse_buttons, 0, 0, 0))
            return 1

        if w_param == WM_MOUSEWHEEL:
            raw_delta = ctypes.c_short(ms.mouseData >> 16).value
            wheel = int(round(raw_delta / 120.0))
            if wheel == 0 and raw_delta != 0:
                wheel = 1 if raw_delta > 0 else -1
            if wheel != 0:
                self._on_mouse_report(build_mouse_report(self._mouse_buttons, 0, 0, wheel))
            return 1

        return user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param)
