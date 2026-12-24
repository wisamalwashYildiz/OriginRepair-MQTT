from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import psutil


@dataclass
class PeakRSSSnapshot:
    initial_rss_bytes: int
    peak_rss_bytes: int
    sample_count: int

    @property
    def initial_rss_mb(self) -> float:
        return self.initial_rss_bytes / (1024.0 * 1024.0)

    @property
    def peak_rss_mb(self) -> float:
        return self.peak_rss_bytes / (1024.0 * 1024.0)

    @property
    def peak_delta_mb(self) -> float:
        return max(0, self.peak_rss_bytes - self.initial_rss_bytes) / (1024.0 * 1024.0)


class PeakRSSMonitor:
    """Sample the RSS of the Python process that is actually executing the solver.

    This deliberately runs *inside* the worker process. On Windows, a virtual-
    environment ``python.exe`` can be a small redirector/launcher, so sampling only
    the PID returned by the parent ``subprocess.Popen`` can substantially understate
    the interpreter + native Z3 working set.
    """

    def __init__(self, interval_s: float = 0.01) -> None:
        self.interval_s = max(0.001, float(interval_s))
        self._process = psutil.Process(os.getpid())
        initial = int(self._process.memory_info().rss)
        self._initial = initial
        self._peak = initial
        self._sample_count = 1
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample_once(self) -> None:
        try:
            rss = int(self._process.memory_info().rss)
        except psutil.Error:
            return
        self._peak = max(self._peak, rss)
        self._sample_count += 1

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._sample_once()

    def start(self) -> "PeakRSSMonitor":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="originrepair-rss-monitor", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> PeakRSSSnapshot:
        self._sample_once()
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self.interval_s * 5.0))
        self._sample_once()
        return PeakRSSSnapshot(self._initial, self._peak, self._sample_count)

    def __enter__(self) -> "PeakRSSMonitor":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
