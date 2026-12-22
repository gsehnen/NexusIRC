"""Messages explicitly shared with a single IRC conversation."""
import os
from pathlib import Path
import platform
import re
import time

from . import __version__
from .protocol import DEFAULT_QUIT


def client_message():
    return DEFAULT_QUIT.replace("IRC |", f"IRC v{__version__} |", 1)


def _field(value, limit=64):
    """Bound each free-text field in IRC wire bytes and strip control characters."""
    printable = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(printable.split()).encode("utf-8")[:limit].decode("utf-8", errors="ignore")


def cpu_details():
    """Count unique package/core pairs, not one physical core per logical CPU."""
    try:
        info = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", None
    model = ""
    cores = set()
    incomplete = False
    for record in info.split("\n\n"):
        fields = {}
        for line in record.splitlines():
            key, _, value = line.partition(":")
            if key.strip() in ("processor", "model name", "physical id", "core id"):
                fields[key.strip()] = value.strip()
        model = model or fields.get("model name", "")
        if "processor" in fields:
            package, core = fields.get("physical id", ""), fields.get("core id", "")
            if package.isdecimal() and core.isdecimal():
                cores.add((package, core))
            else:
                incomplete = True
    return _field(model, 96), len(cores) if cores and not incomplete else None


def uptime():
    try:
        minutes = int(time.clock_gettime(time.CLOCK_BOOTTIME)) // 60
    except (AttributeError, OSError, ValueError):
        return ""
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    duration = " ".join(f"{v}{unit}" for v, unit in ((days, "d"), (hours, "h"), (minutes, "min")) if v)
    return "Ligado há " + (duration or "menos de 1min")


def system_message():
    """Only generic OS and hardware details. Never collect names, paths or addresses."""
    try:
        distro = platform.freedesktop_os_release()
        name = f"{distro['NAME']} {distro.get('VERSION_ID', '')}".strip()
    except (OSError, KeyError):
        name = platform.system()
    parts = [_field(name), _field(platform.machine(), 24)]
    kernel = re.match(r"\d+(?:\.\d+)+(?:-\d+)?", platform.release())
    if kernel:
        parts.append("Kernel " + kernel.group()[:32])
    model, cores = cpu_details()
    if model:
        parts.append("CPU " + model)
    logical = os.cpu_count()
    if cores:
        parts.append(f"{cores} núcleos físicos" if cores != 1 else "1 núcleo físico")
    if logical:
        parts.append(f"{logical} CPUs lógicas" if logical != 1 else "1 CPU lógica")
    try:
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        if memory > 0:
            parts.append(f"{memory / 1024**3:.1f} GiB de RAM")
    except (AttributeError, OSError, ValueError):
        pass
    parts.extend((uptime(), f"NexusIRC v{__version__}"))
    return " | ".join(part for part in parts if part)
