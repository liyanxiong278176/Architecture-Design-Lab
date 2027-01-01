"""Memory estimates for a replacement deployment. All sizes in MiB."""

import ctypes
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from topology import kind

# Sampled JVM/database peaks with headroom, plus monitoring and one shared k6 process.
COST = dict(
    api=260,
    db=90,
    replica=90,
    redis=32,
    queue=210,
    store=180,
    worker=225,
    menu=210,
    lb=28,
    load=0,
)
BASE = 180
_lock = threading.Lock()
_snapshot = {}
_stamp = 0
_cpu = None


def command(*args):
    return subprocess.check_output(args, timeout=4, stderr=subprocess.DEVNULL).decode(
        errors="ignore"
    )


def meminfo(text):
    return int(re.search(r"MemAvailable:\s+(\d+)", text)[1]) // 1024


def host():
    global _cpu
    if os.name == "nt":
        data = (ctypes.c_ulonglong * 8)()
        data[0] = ctypes.sizeof(data)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(data):
            raise OSError()
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        busy = None
        if ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            total = kernel.value + user.value
            if _cpu and total > _cpu[1]:
                busy = round(100 * (1 - (idle.value - _cpu[0]) / (total - _cpu[1])))
            _cpu = (idle.value, total)
        return data[2] // 1048576, busy
    return meminfo(Path("/proc/meminfo").read_text()), None


def docker(project):
    total = int(command("docker", "info", "--format", "{{.MemTotal}}")) // 1048576
    remaining = None
    if os.name == "nt":
        try:
            remaining = meminfo(
                command("wsl.exe", "-d", "docker-desktop", "--", "cat", "/proc/meminfo")
            )
        except (OSError, subprocess.SubprocessError, TypeError):
            pass
    releasable = used = 0
    if command("docker", "ps", "-q").strip():
        for line in command(
            "docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"
        ).splitlines():
            match = re.match(r"(\S+) ([\d.]+)([KMG]?i?B)", line)
            if match:
                size = float(match[2]) * {"MiB": 1, "KiB": 1 / 1024, "GiB": 1024}.get(
                    match[3], 0
                )
                used += size
                if match[1].startswith(project + "-"):
                    releasable += size
    return max(
        0, min(total - int(used), remaining if remaining is not None else total)
    ), int(releasable)


def sample(project):
    global _snapshot, _stamp
    result = dict(host=None, docker=None, reclaim=0, cpu=None)
    try:
        result["host"], result["cpu"] = host()
    except (OSError, TypeError):
        pass
    try:
        result["docker"], result["reclaim"] = docker(project)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    _snapshot = result
    _stamp = time.monotonic()
    return result


def measure(project, refresh=False):
    with _lock:
        if refresh or not _snapshot or time.monotonic() - _stamp > 12:
            sample(project)
        return evaluate([], _snapshot)


def evaluate(nodes, data):
    free = [v for v in (data.get("host"), data.get("docker")) if v is not None]
    budget = min(free) + data.get("reclaim", 0) if free else None
    estimate = BASE + sum(COST[kind(n)] for n in nodes) if nodes else 0
    ratio = estimate / max(1, budget) if budget is not None else 0
    return dict(
        data,
        budget=budget,
        estimate=estimate,
        costs=COST,
        base=BASE,
        status="block" if ratio >= 0.95 else "warn" if ratio >= 0.8 else "ok",
    )


def guard(nodes, data):
    info = evaluate(nodes, data)
    if info["status"] == "block":
        raise ValueError(
            f"预计需要 {info['estimate']} MiB，达到可用预算 {info['budget']} MiB 的 95%，请释放内存或减少实例"
        )
    return info
