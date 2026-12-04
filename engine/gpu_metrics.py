"""Read Windows GPU Engine counters scoped to a worker PID."""
import ctypes
import os
from ctypes import wintypes

PDH_FMT_DOUBLE = 0x00000200
PDH_MORE_DATA = 0x800007D2


class Value(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]


class Entry(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("counter", Value)]


class GpuMeter:
    def __init__(self, pid=None):
        self.prefix = f"pid_{pid}_" if pid else "pid_"
        self.query = wintypes.HANDLE()
        self.counter = wintypes.HANDLE()
        self.samples = []
        self.peak_by_engine = {}
        if os.name != "nt":
            return
        self.pdh = ctypes.windll.pdh
        if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
            return
        path = r"\GPU Engine(*)\Utilization Percentage"
        if self.pdh.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(self.counter)) != 0:
            self.close()
            return
        self.pdh.PdhCollectQueryData(self.query)

    def tick(self):
        if not self.query or self.pdh.PdhCollectQueryData(self.query) != 0:
            return
        size, count = wintypes.DWORD(), wintypes.DWORD()
        status = self.pdh.PdhGetFormattedCounterArrayW(
            self.counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
        if status & 0xFFFFFFFF != PDH_MORE_DATA or not 0 < size.value <= 4 * 1024**2:
            return
        buffer = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(
                self.counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buffer) != 0:
            return
        entries = ctypes.cast(buffer, ctypes.POINTER(Entry))
        values = []
        for index in range(count.value):
            item = entries[index]
            if item.counter.status in {0, 1} and item.name.startswith(self.prefix):
                engine = item.name.split("_engtype_", 1)[-1].split("#", 1)[0].strip() or "unspecified"
                value = round(max(0, min(100, item.counter.value)), 2)
                values.append(value)
                self.peak_by_engine[engine] = max(self.peak_by_engine.get(engine, 0), value)
        if values:
            self.samples.append(max(values))

    def stats(self):
        return {"gpu_utilization_pct": max(self.samples, default=None),
                "gpu_samples": len(self.samples), "gpu_peak_by_engine_pct": self.peak_by_engine}

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = wintypes.HANDLE()
