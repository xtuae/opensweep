"""
CPU temperature, without admin rights.

* macOS on Apple Silicon: the chip's own die sensors ("PMU tdie…"), read through IOKit's
  HID event system. This is not a documented Apple API, so it is used defensively: arm64
  only, sensors are matched by name, absurd values are ignored, and anything unexpected
  returns None (the UI then shows "—") instead of a wrong number.
* Linux: the kernel's thermal zones (/sys/class/thermal).
* Windows and Intel Macs: not available without admin rights or extra drivers -> None.
"""

from __future__ import annotations

import ctypes
import platform
import threading
from pathlib import Path

from . import core

_lock = threading.Lock()
_mac = None          # cached client state
_failed = False


def _mac_init():
    from ctypes import c_void_p, c_int32, c_int64, c_double, c_long, c_uint32, c_char_p, POINTER
    iokit = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/IOKit.framework/IOKit")
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFStringCreateWithCString.restype = c_void_p
    cf.CFStringCreateWithCString.argtypes = [c_void_p, c_char_p, c_uint32]
    cf.CFNumberCreate.restype = c_void_p
    cf.CFNumberCreate.argtypes = [c_void_p, c_int32, c_void_p]
    cf.CFDictionaryCreate.restype = c_void_p
    cf.CFDictionaryCreate.argtypes = [c_void_p, POINTER(c_void_p), POINTER(c_void_p), c_long, c_void_p, c_void_p]
    cf.CFArrayGetCount.restype = c_long
    cf.CFArrayGetCount.argtypes = [c_void_p]
    cf.CFArrayGetValueAtIndex.restype = c_void_p
    cf.CFArrayGetValueAtIndex.argtypes = [c_void_p, c_long]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFStringGetCString.argtypes = [c_void_p, c_char_p, c_long, c_uint32]
    cf.CFRelease.argtypes = [c_void_p]
    iokit.IOHIDEventSystemClientCreate.restype = c_void_p
    iokit.IOHIDEventSystemClientCreate.argtypes = [c_void_p]
    iokit.IOHIDEventSystemClientSetMatching.argtypes = [c_void_p, c_void_p]
    iokit.IOHIDEventSystemClientCopyServices.restype = c_void_p
    iokit.IOHIDEventSystemClientCopyServices.argtypes = [c_void_p]
    iokit.IOHIDServiceClientCopyProperty.restype = c_void_p
    iokit.IOHIDServiceClientCopyProperty.argtypes = [c_void_p, c_void_p]
    iokit.IOHIDServiceClientCopyEvent.restype = c_void_p
    iokit.IOHIDServiceClientCopyEvent.argtypes = [c_void_p, c_int64, c_int32, c_int64]
    iokit.IOHIDEventGetFloatValue.restype = c_double
    iokit.IOHIDEventGetFloatValue.argtypes = [c_void_p, c_int32]
    UTF8 = 0x08000100

    def cfstr(x):
        return cf.CFStringCreateWithCString(None, x.encode(), UTF8)

    def cfnum(v):
        i = c_int32(v)
        return cf.CFNumberCreate(None, 3, ctypes.byref(i))  # kCFNumberSInt32Type

    kcb = ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")
    vcb = ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryValueCallBacks")
    keys = (c_void_p * 2)(cfstr("PrimaryUsagePage"), cfstr("PrimaryUsage"))
    vals = (c_void_p * 2)(cfnum(0xFF00), cfnum(5))   # Apple vendor page, temperature sensors
    match = cf.CFDictionaryCreate(None, keys, vals, 2, ctypes.addressof(kcb), ctypes.addressof(vcb))
    client = iokit.IOHIDEventSystemClientCreate(None)
    if not client:
        raise OSError("no HID client")
    iokit.IOHIDEventSystemClientSetMatching(client, match)
    return {"iokit": iokit, "cf": cf, "client": client, "product": cfstr("Product"), "UTF8": UTF8}


def _mac_read() -> dict | None:
    global _mac, _failed
    if _failed:
        return None
    with _lock:
        try:
            if _mac is None:
                _mac = _mac_init()
            m = _mac
            iokit, cf = m["iokit"], m["cf"]
            services = iokit.IOHIDEventSystemClientCopyServices(m["client"])
            if not services:
                return None
            cpu, battery = [], []
            try:
                for i in range(cf.CFArrayGetCount(services)):
                    sc = cf.CFArrayGetValueAtIndex(services, i)
                    name_ref = iokit.IOHIDServiceClientCopyProperty(sc, m["product"])
                    name = ""
                    if name_ref:
                        buf = ctypes.create_string_buffer(128)
                        if cf.CFStringGetCString(name_ref, buf, 128, m["UTF8"]):
                            name = buf.value.decode(errors="replace")
                        cf.CFRelease(name_ref)
                    is_cpu = "tdie" in name
                    is_batt = "battery" in name.lower()
                    if not (is_cpu or is_batt):
                        continue
                    ev = iokit.IOHIDServiceClientCopyEvent(sc, 15, 0, 0)   # kIOHIDEventTypeTemperature
                    if not ev:
                        continue
                    t = iokit.IOHIDEventGetFloatValue(ev, 15 << 16)
                    cf.CFRelease(ev)
                    if 5 < t < 130:   # ignore uncalibrated/absurd readings
                        (cpu if is_cpu else battery).append(t)
            finally:
                cf.CFRelease(services)
            if not cpu:
                return None
            return {"cpu": round(max(cpu), 1), "cpu_avg": round(sum(cpu) / len(cpu), 1),
                    "battery": round(max(battery), 1) if battery else None}
        except Exception:
            _failed = True   # don't keep poking a private API that misbehaves
            return None


def _linux_read() -> dict | None:
    best = None
    for z in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            kind = (z / "type").read_text().strip().lower()
            t = int((z / "temp").read_text().strip()) / 1000
        except (OSError, ValueError):
            continue
        if any(k in kind for k in ("x86_pkg", "cpu", "soc", "k10temp", "coretemp", "acpitz")) and 5 < t < 130:
            best = max(best or 0, t)
    return {"cpu": round(best, 1), "cpu_avg": round(best, 1), "battery": None} if best else None


def read() -> dict | None:
    """{"cpu": °C (hottest core), "cpu_avg": °C, "battery": °C or None}, or None if unavailable."""
    try:
        if core.OS == "mac" and platform.machine() == "arm64":
            return _mac_read()
        if core.OS == "linux":
            return _linux_read()
    except Exception:
        return None
    return None


def level(t: float | None) -> str:
    if t is None:
        return "unknown"
    return "hot" if t >= 95 else "warm" if t >= 80 else "ok"
