"""Windows Virtual-Key (VK) to USB HID Usage ID mapping."""

from __future__ import annotations

# Modifier bit masks in HID Keyboard Report byte 0
MOD_LCTRL = 0x01
MOD_LSHIFT = 0x02
MOD_LALT = 0x04
MOD_LGUI = 0x08
MOD_RCTRL = 0x10
MOD_RSHIFT = 0x20
MOD_RALT = 0x40
MOD_RGUI = 0x80

# Windows VK codes for modifier keys -> HID modifier bit
VK_TO_MODIFIER: dict[int, int] = {
    0xA2: MOD_LCTRL,   # VK_LCONTROL
    0xA0: MOD_LSHIFT,  # VK_LSHIFT
    0xA4: MOD_LALT,    # VK_LMENU
    0x5B: MOD_LGUI,    # VK_LWIN
    0xA3: MOD_RCTRL,   # VK_RCONTROL
    0xA1: MOD_RSHIFT,  # VK_RSHIFT
    0xA5: MOD_RALT,    # VK_RMENU
    0x5C: MOD_RGUI,    # VK_RWIN
    # Generic fallbacks if a driver emits non-left/right VK codes
    0x11: MOD_LCTRL,   # VK_CONTROL
    0x10: MOD_LSHIFT,  # VK_SHIFT
    0x12: MOD_LALT,    # VK_MENU
}

# Windows VK codes -> USB HID Usage ID (Page 0x07)
VK_TO_HID: dict[int, int] = {
    # Letters A-Z (0x41..0x5A) -> 0x04..0x1D
    **{0x41 + i: 0x04 + i for i in range(26)},
    # Digits 1-9 (0x31..0x39) -> 0x1E..0x26, 0 (0x30) -> 0x27
    **{0x31 + i: 0x1E + i for i in range(9)},
    0x30: 0x27,
    # Control / Editing
    0x0D: 0x28,  # VK_RETURN -> Enter
    0x1B: 0x29,  # VK_ESCAPE -> Escape
    0x08: 0x2A,  # VK_BACK -> Backspace
    0x09: 0x2B,  # VK_TAB -> Tab
    0x20: 0x2C,  # VK_SPACE -> Space
    # Punctuation / OEM keys (US layout)
    0xBD: 0x2D,  # VK_OEM_MINUS (- _)
    0xBB: 0x2E,  # VK_OEM_PLUS (= +)
    0xDB: 0x2F,  # VK_OEM_4 ([ {)
    0xDD: 0x30,  # VK_OEM_6 (] })
    0xDC: 0x31,  # VK_OEM_5 (\ |)
    0xBA: 0x33,  # VK_OEM_1 (; :)
    0xDE: 0x34,  # VK_OEM_7 (' ")
    0xC0: 0x35,  # VK_OEM_3 (` ~)
    0xBC: 0x36,  # VK_OEM_COMMA (, <)
    0xBE: 0x37,  # VK_OEM_PERIOD (. >)
    0xBF: 0x38,  # VK_OEM_2 (/ ?)
    0x14: 0x39,  # VK_CAPITAL -> Caps Lock
    # Function keys F1-F12 (0x70..0x7B) -> 0x3A..0x45
    **{0x70 + i: 0x3A + i for i in range(12)},
    # System / Navigation
    0x2C: 0x46,  # VK_SNAPSHOT -> Print Screen
    0x91: 0x47,  # VK_SCROLL -> Scroll Lock
    0x13: 0x48,  # VK_PAUSE -> Pause
    0x2D: 0x49,  # VK_INSERT -> Insert
    0x24: 0x4A,  # VK_HOME -> Home
    0x21: 0x4B,  # VK_PRIOR -> Page Up
    0x2E: 0x4C,  # VK_DELETE -> Delete
    0x23: 0x4D,  # VK_END -> End
    0x22: 0x4E,  # VK_NEXT -> Page Down
    0x27: 0x4F,  # VK_RIGHT -> Right Arrow
    0x25: 0x50,  # VK_LEFT -> Left Arrow
    0x28: 0x51,  # VK_DOWN -> Down Arrow
    0x26: 0x52,  # VK_UP -> Up Arrow
    # Numpad
    0x90: 0x53,  # VK_NUMLOCK
    0x6F: 0x54,  # VK_DIVIDE
    0x6A: 0x55,  # VK_MULTIPLY
    0x6D: 0x56,  # VK_SUBTRACT
    0x6B: 0x57,  # VK_ADD
    0x61: 0x59,  # VK_NUMPAD1
    0x62: 0x5A,  # VK_NUMPAD2
    0x63: 0x5B,  # VK_NUMPAD3
    0x64: 0x5C,  # VK_NUMPAD4
    0x65: 0x5D,  # VK_NUMPAD5
    0x66: 0x5E,  # VK_NUMPAD6
    0x67: 0x5F,  # VK_NUMPAD7
    0x68: 0x60,  # VK_NUMPAD8
    0x69: 0x61,  # VK_NUMPAD9
    0x60: 0x62,  # VK_NUMPAD0
    0x6E: 0x63,  # VK_DECIMAL
    0x5D: 0x65,  # VK_APPS (Context Menu)
}
