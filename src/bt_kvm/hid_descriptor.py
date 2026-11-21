"""USB HID Composite Report Descriptor and report builders for Keyboard + Mouse."""

from __future__ import annotations

import struct

# Report IDs
REPORT_ID_KEYBOARD = 1
REPORT_ID_MOUSE = 2

# Standard USB HID Composite Report Descriptor (Keyboard + Mouse)
# Compatible with Windows, Android, and iOS/iPadOS (HOGP).
HID_REPORT_MAP = bytes([
    # ---------------- Keyboard (Report ID 1) ----------------
    0x05, 0x01,        # Usage Page (Generic Desktop Ctrls)
    0x09, 0x06,        # Usage (Keyboard)
    0xA1, 0x01,        # Collection (Application)
    0x85, REPORT_ID_KEYBOARD,  # Report ID (1)
    # Modifier byte (8 bits: LCtrl, LShift, LAlt, LGui, RCtrl, RShift, RAlt, RGui)
    0x05, 0x07,        #   Usage Page (Kbrd/Keypad)
    0x19, 0xE0,        #   Usage Minimum (0xE0)
    0x29, 0xE7,        #   Usage Maximum (0xE7)
    0x15, 0x00,        #   Logical Minimum (0)
    0x25, 0x01,        #   Logical Maximum (1)
    0x75, 0x01,        #   Report Size (1)
    0x95, 0x08,        #   Report Count (8)
    0x81, 0x02,        #   Input (Data,Var,Abs)
    # Reserved byte
    0x95, 0x01,        #   Report Count (1)
    0x75, 0x08,        #   Report Size (8)
    0x81, 0x01,        #   Input (Const,Array,Abs)
    # LEDs output report (5 bits + 3 bits padding)
    0x95, 0x05,        #   Report Count (5)
    0x75, 0x01,        #   Report Size (1)
    0x05, 0x08,        #   Usage Page (LEDs)
    0x19, 0x01,        #   Usage Minimum (Num Lock)
    0x29, 0x05,        #   Usage Maximum (Kana)
    0x91, 0x02,        #   Output (Data,Var,Abs)
    0x95, 0x01,        #   Report Count (1)
    0x75, 0x03,        #   Report Size (3)
    0x91, 0x01,        #   Output (Const,Array,Abs)
    # 6-key rollover array
    0x95, 0x06,        #   Report Count (6)
    0x75, 0x08,        #   Report Size (8)
    0x15, 0x00,        #   Logical Minimum (0)
    0x25, 0x65,        #   Logical Maximum (101)
    0x05, 0x07,        #   Usage Page (Kbrd/Keypad)
    0x19, 0x00,        #   Usage Minimum (0x00)
    0x29, 0x65,        #   Usage Maximum (0x65)
    0x81, 0x00,        #   Input (Data,Array,Abs)
    0xC0,              # End Collection

    # ---------------- Mouse (Report ID 2) ----------------
    0x05, 0x01,        # Usage Page (Generic Desktop Ctrls)
    0x09, 0x02,        # Usage (Mouse)
    0xA1, 0x01,        # Collection (Application)
    0x85, REPORT_ID_MOUSE,     # Report ID (2)
    0x09, 0x01,        #   Usage (Pointer)
    0xA1, 0x00,        #   Collection (Physical)
    # 5 Mouse Buttons (Left, Right, Middle, Back/X1, Forward/X2) + 3 bits padding
    0x05, 0x09,        #     Usage Page (Button)
    0x19, 0x01,        #     Usage Minimum (0x01)
    0x29, 0x05,        #     Usage Maximum (0x05)
    0x15, 0x00,        #     Logical Minimum (0)
    0x25, 0x01,        #     Logical Maximum (1)
    0x95, 0x05,        #     Report Count (5)
    0x75, 0x01,        #     Report Size (1)
    0x81, 0x02,        #     Input (Data,Var,Abs)
    0x95, 0x01,        #     Report Count (1)
    0x75, 0x03,        #     Report Size (3)
    0x81, 0x01,        #     Input (Const,Array,Abs)
    # X, Y, Wheel (relative signed 8-bit: -127..127)
    0x05, 0x01,        #     Usage Page (Generic Desktop Ctrls)
    0x09, 0x30,        #     Usage (X)
    0x09, 0x31,        #     Usage (Y)
    0x09, 0x38,        #     Usage (Wheel)
    0x15, 0x81,        #     Logical Minimum (-127)
    0x25, 0x7F,        #     Logical Maximum (127)
    0x75, 0x08,        #     Report Size (8)
    0x95, 0x03,        #     Report Count (3)
    0x81, 0x06,        #     Input (Data,Var,Rel)
    0xC0,              #   End Collection
    0xC0,              # End Collection
])


def build_keyboard_report(modifiers: int, keys: list[int]) -> bytes:
    """Build an 8-byte HID keyboard input report (excluding Report ID)."""
    padded = (keys[:6] + [0] * 6)[:6]
    return bytes([modifiers & 0xFF, 0x00, *padded])


def build_mouse_report(buttons: int, dx: int, dy: int, wheel: int = 0) -> bytes:
    """Build a 4-byte HID mouse input report (excluding Report ID)."""
    dx_c = max(-127, min(127, dx))
    dy_c = max(-127, min(127, dy))
    wheel_c = max(-127, min(127, wheel))
    return struct.pack("<Bbbb", buttons & 0x1F, dx_c, dy_c, wheel_c)
