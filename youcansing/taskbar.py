"""Tells Windows this is its own program, not "Python", so the taskbar shows its name and icon."""

import ctypes
import subprocess
import sys
from ctypes import POINTER, Structure, byref, c_uint16, c_uint32, c_ubyte, c_void_p, c_wchar_p

from . import store

ID = "YouCanSing.App"
ICON = store.ROOT / "web" / "icon.ico"
PINNED = store.ROOT / "youcansing" / "pinned.pyw"  # started from any folder, unlike -m youcansing


class Guid(Structure):
    _fields_ = [("a", c_uint32), ("b", c_uint16), ("c", c_uint16), ("d", c_ubyte * 8)]


class Key(Structure):
    _fields_ = [("group", Guid), ("number", c_uint32)]


class Value(Structure):
    _fields_ = [("kind", c_uint16), ("unused", c_uint16 * 3), ("text", c_wchar_p), ("more", c_void_p)]


def _guid(text):
    guid = Guid()
    ctypes.oledll.ole32.CLSIDFromString(text, byref(guid))
    return guid


def _describe(open_store, details):
    """Set taskbar properties: {number: text}. open_store(kind, result) opens what they belong to."""
    ctypes.windll.ole32.CoInitialize(None)
    properties = c_void_p()
    open_store(byref(_guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")), byref(properties))
    table = ctypes.cast(ctypes.cast(properties, POINTER(c_void_p))[0], POINTER(c_void_p))
    call = lambda place, *kinds: ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *kinds)(table[place])  # noqa: E731
    try:
        group = _guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")
        for number, text in details.items():
            call(6, POINTER(Key), POINTER(Value))(properties, Key(group, number), Value(31, text=text))
        call(7)(properties)
    finally:
        ctypes.WINFUNCTYPE(c_uint32, c_void_p)(table[2])(properties)


def claim():
    """Call before any window opens."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(c_wchar_p(ID))


def describe_window(handle):
    """What Windows needs to pin this window: how to open it again, its icon, and its name."""
    command = subprocess.list2cmdline([sys.executable, str(PINNED)])
    _describe(
        lambda kind, result: ctypes.oledll.shell32.SHGetPropertyStoreForWindow(c_void_p(handle), kind, result),
        {2: command, 3: f"{ICON},0", 4: "You Can Sing!", 5: ID},
    )


def describe_shortcut(path):
    """Make a pinned shortcut and the open window share one place on the taskbar."""
    _describe(
        lambda kind, result: ctypes.oledll.shell32.SHGetPropertyStoreFromParsingName(c_wchar_p(str(path)), None, 2, kind, result),
        {5: ID},
    )
