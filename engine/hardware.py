import ctypes
import os
import platform
import shutil
import subprocess
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path

from .project import ROOT
from .render import FFMPEG, FFPROBE, NO_WINDOW
from .gpu_metrics import GpuMeter

_lock = threading.Lock()
_cached = None
_sample = None
_gpu_meter = None


class AdapterDescription(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar * 128), ("vendor", wintypes.UINT), ("device", wintypes.UINT),
                ("subsystem", wintypes.UINT), ("revision", wintypes.UINT),
                ("video_memory", ctypes.c_size_t), ("system_memory", ctypes.c_size_t),
                ("shared_memory", ctypes.c_size_t), ("luid", ctypes.c_int64), ("flags", wintypes.UINT)]


def com_method(pointer, slot, result, *args):
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *args)(table[slot])


def dxgi_adapters():
    adapters = []
    factory = ctypes.c_void_p()
    iid = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    try:
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0:
            return adapters
    except (AttributeError, OSError):
        return adapters
    try:
        enumerate_adapter = com_method(factory, 12, ctypes.c_long, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p))
        for index in range(12):
            adapter = ctypes.c_void_p()
            if enumerate_adapter(factory, index, ctypes.byref(adapter)) != 0:
                break
            try:
                info = AdapterDescription()
                get = com_method(adapter, 10, ctypes.c_long, ctypes.POINTER(AdapterDescription))
                if get(adapter, ctypes.byref(info)) == 0 and not info.flags & 2 and info.name not in adapters:
                    adapters.append(info.name)
            finally:
                com_method(adapter, 2, ctypes.c_ulong)(adapter)
    finally:
        com_method(factory, 2, ctypes.c_ulong)(factory)
    return adapters


def system_usage():
    global _sample
    if os.name != "nt":
        return {}
    raw = (ctypes.c_uint64 * 8)()
    raw[0] = ctypes.sizeof(raw)
    raw_cpu = [ctypes.c_uint64() for _ in range(3)]
    usage = {}
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(raw)):
        usage.update(ram_total_bytes=raw[1], ram_available_bytes=raw[2])
    with _lock:
        if ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(value) for value in raw_cpu)):
            idle, kernel, user = (item.value for item in raw_cpu)
            now = time.monotonic()
            total = kernel + user
            if _sample and now - _sample[0] < .4:
                usage["cpu_load_pct"] = _sample[3]
            else:
                value = None
                if _sample and total > _sample[2]:
                    value = round(100 * (1 - (idle - _sample[1]) / (total - _sample[2])), 1)
                _sample = (now, idle, total, value)
                usage["cpu_load_pct"] = value
    return usage


def registry_names():
    import winreg
    cpu = os.environ.get("PROCESSOR_IDENTIFIER", platform.machine())
    gpu = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0]
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\VIDEO") as key:
            for number in range(12):
                try:
                    raw = winreg.QueryValueEx(key, rf"\Device\Video{number}")[0]
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, raw.split("Machine\\", 1)[1]) as card:
                        description = winreg.QueryValueEx(card, "Device Description")[0]
                        if description not in gpu:
                            gpu.append(description)
                except (OSError, IndexError):
                    continue
    except OSError:
        pass
    return cpu, gpu


def probe_option(encoder):
    if not FFMPEG:
        return {"available": False, "reason": "missing_ffmpeg"}
    try:
        result = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error",
                                 "-f", "lavfi", "-i", "color=s=640x360:r=30:d=0.5",
                                 "-frames:v", "15", "-vf", "format=nv12", "-c:v", encoder,
                                 "-f", "null", os.devnull], timeout=12, capture_output=True,
                                encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        return {"available": result.returncode == 0, "exit_code": result.returncode,
                "detail": result.stderr.strip()}
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": "timeout"}


def hardware():
    global _cached, _gpu_meter
    if _cached is None:
        cpu, gpu = registry_names() if os.name == "nt" else (platform.machine(), [])
        if not gpu and os.name == "nt":
            gpu = dxgi_adapters()
        _cached = {"os": platform.platform(), "cpu": cpu, "logical_cores": os.cpu_count(),
                   "gpu": gpu, "ffmpeg": bool(FFMPEG), "ffprobe": bool(FFPROBE),
                   "composition": "ffmpeg-cpu",
                   "h264_qsv": probe_option("h264_qsv"), "hevc_qsv": probe_option("hevc_qsv")}
    with _lock:
        if _gpu_meter is None:
            _gpu_meter = GpuMeter()
        _gpu_meter.samples.clear()
        _gpu_meter.tick()
        value = _gpu_meter.stats()["gpu_utilization_pct"]
    return {**_cached, **system_usage(), "gpu_utilization_pct": value,
            "disk_free_bytes": shutil.disk_usage(ROOT).free}
