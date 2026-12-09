"""Does anything besides the kit run under the kit's user id? (SEC-01, ADR-0010 amendment 2026-12-09)

Every build runs as the kit's user id outside its namespaces. Builds are kept apart by mounts,
but the kernel charges every process of that user id on the whole host to the build's process
limit, and a program that escaped a sandbox would act as that user. So the user id must belong
to the kit alone: no other container, service or person on the host may use it.

This module measures that, on Linux:

- ``kernel``: how many processes (threads included) the kernel charges to this user id, on the
  whole host (``build_guard.processes_the_kernel_counts``);
- ``visible``: how many of them this process can see in /proc;
- ``own``: the visible ones that belong to the kit. In a container (the init process of this
  process namespace runs as this user) that is every visible one; on a host it is the kit's own
  process trees: this process's (from its topmost ancestor with this user id) and those of
  processes working in the kit's folder (the server, when an operator runs a tool beside it);
- ``foreign``: everything else: visible processes outside the kit's tree, plus the processes
  the kernel counts but /proc does not show (other containers of the same user id).

The user id is "own" when ``foreign`` is at most ``TOLERANCE`` (processes that start or end
while we count), "shared" when it is more, and "unknown" where it cannot be measured (macOS,
no /proc). /proc is read before and after the kernel's count, and the larger number used, so a
build ending during the count is never taken for a foreign process.

``PRG32_BUILD_SHARED_UID`` says what a shared user id does to builds: ``refuse`` (the default
on a production server: builds are refused until the operator gives the kit a user id of its
own) or ``warn`` (builds go on; the check and the admin's build check say so).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

TOLERANCE = 4               # processes that may start or end while we count
CACHE_SECONDS = 30.0        # a build reuses a measurement this recent (it costs about 20 forks)
POLICIES = ("refuse", "warn")
PROC = "/proc"              # where processes are listed (tests point it at a pretend one)


@dataclass(frozen=True)
class Measurement:
    uid: int
    verdict: str                        # own | shared | unknown
    kernel: int | None = None           # processes the kernel charges to this uid, host-wide
    visible: int | None = None          # of those, the ones /proc shows here
    own: int | None = None              # the kit's own
    foreign_visible: int | None = None  # visible, but not the kit's
    hidden: int | None = None           # counted by the kernel, not visible here
    in_container: bool | None = None
    reason: str = ""

    @property
    def foreign(self) -> int | None:
        if self.foreign_visible is None or self.hidden is None:
            return None
        return self.foreign_visible + self.hidden

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "foreign": self.foreign}


def _status(pid: str) -> dict[str, str] | None:
    try:
        with open(f"{PROC}/{pid}/status", encoding="ascii", errors="replace") as handle:
            return {key: value.strip() for key, value in (line.split(":", 1) for line in handle if ":" in line)}
    except OSError:
        return None


def _processes(uid: int) -> dict[int, tuple[int, int]]:
    """pid -> (parent pid, threads) for every process of ``uid`` that /proc shows."""
    found: dict[int, tuple[int, int]] = {}
    for entry in os.listdir(PROC):
        if not entry.isdigit():
            continue
        fields = _status(entry)
        if not fields or fields.get("Uid", "").split()[:1] != [str(uid)]:
            continue
        try:
            found[int(entry)] = (int(fields.get("PPid", "0") or 0), int(fields.get("Threads", "1") or 1))
        except ValueError:
            continue
    return found


def _uid_of(pid: int) -> int | None:
    fields = _status(str(pid))
    try:
        return int(fields["Uid"].split()[0]) if fields else None
    except (KeyError, IndexError, ValueError):
        return None


def _kit_root(uid: int) -> int:
    """The topmost ancestor of this process that runs as ``uid`` (the kit's server, its service)."""
    pid = os.getpid()
    while True:
        fields = _status(str(pid))
        parent = int(fields.get("PPid", "0") or 0) if fields else 0
        if parent <= 0 or _uid_of(parent) != uid:
            return pid
        pid = parent


KIT_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _works_in(pid: int, folder: str) -> bool:
    """Is the process's working folder ``folder`` or inside it?"""
    try:
        cwd = os.readlink(f"{PROC}/{pid}/cwd")
    except OSError:
        return False
    return cwd == folder or cwd.startswith(folder.rstrip("/") + "/")


def _tree(processes: dict[int, tuple[int, int]], root: int) -> set[int]:
    children: dict[int, list[int]] = {}
    for pid, (parent, _threads) in processes.items():
        children.setdefault(parent, []).append(pid)
    found, stack = set(), [root]
    while stack:
        pid = stack.pop()
        if pid in found:
            continue
        found.add(pid)
        stack.extend(children.get(pid, []))
    return found


def measure() -> Measurement:
    """Measure now (Linux only; elsewhere the verdict is "unknown")."""
    uid = os.getuid()
    if not sys.platform.startswith("linux") or not os.path.isdir(f"{PROC}/1"):
        return Measurement(uid, "unknown", reason="only Linux can tell (no /proc here)")
    if uid == 0:
        return Measurement(uid, "unknown", reason="the kit runs as root, which no process limit binds")
    before = _processes(uid)
    kernel = kernel_count()
    after = _processes(uid)
    if kernel is None:
        return Measurement(uid, "unknown", reason="the kernel refused a process even at the current limit")
    seen = before if sum(t for _p, t in before.values()) >= sum(t for _p, t in after.values()) else after
    visible = sum(threads for _parent, threads in seen.values())
    in_container = _uid_of(1) == uid
    if in_container:
        own_pids = set(seen)
    else:
        own_pids = set()
        for root in [_kit_root(uid), *(pid for pid in seen if _works_in(pid, KIT_FOLDER))]:
            own_pids |= _tree(seen, root)
    own = sum(seen[pid][1] for pid in own_pids if pid in seen)
    foreign_visible = visible - own
    hidden = max(0, kernel - visible)
    foreign = foreign_visible + hidden
    verdict = "shared" if foreign > TOLERANCE else "own"
    reason = ("no other process uses this user id" if verdict == "own" else
              f"{foreign} processes of user id {uid} are not the kit's "
              f"({hidden} outside this container or namespace, {foreign_visible} beside the kit)")
    return Measurement(uid, verdict, kernel, visible, own, foreign_visible, hidden, in_container, reason)


def kernel_count() -> int | None:
    from .build_guard import processes_the_kernel_counts

    return processes_the_kernel_counts()


_cache: tuple[float, Measurement] | None = None
_lock = threading.Lock()


def measure_apart() -> Measurement:
    """measure() in a child process. The kernel count lowers RLIMIT_NPROC for a moment, and that
    limit is the whole process's: in the server, a compile starting in another thread could be
    refused. A child process has its own limits, and it is still the kit's (same user, same tree)."""
    import json
    import subprocess

    program = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
               "from prg32_construction_kit import uid_isolation; "
               "print(json.dumps(uid_isolation.measure().as_dict()))")
    # Popen rather than subprocess.run: the check is not a build, so a test that replaces
    # subprocess.run to record the compiler commands must not see it.
    try:
        with subprocess.Popen([sys.executable, "-c", program, KIT_FOLDER], cwd=KIT_FOLDER, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                out, _err = child.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
        if child.returncode != 0:
            raise subprocess.CalledProcessError(child.returncode, "uid_isolation.measure")
        fields = json.loads(out)
        fields.pop("foreign", None)
        return Measurement(**fields)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        return Measurement(os.getuid(), "unknown", reason=f"the check could not run ({type(exc).__name__})")


def recent() -> Measurement:
    """A measurement at most CACHE_SECONDS old, made apart from the server (measure_apart)."""
    global _cache
    with _lock:
        if _cache is None or time.monotonic() - _cache[0] > CACHE_SECONDS:
            _cache = (time.monotonic(), measure_apart())
        return _cache[1]


def forget() -> None:
    """Drop the cached measurement (tests, and after the operator changes the server)."""
    global _cache
    with _lock:
        _cache = None


def policy(value: Any, production: bool) -> str:
    """``refuse`` or ``warn`` from PRG32_BUILD_SHARED_UID; empty means refuse in production, warn elsewhere."""
    text = str(value or "").strip().lower()
    if not text:
        return "refuse" if production else "warn"
    if text not in POLICIES:
        raise ValueError(f"PRG32_BUILD_SHARED_UID must be refuse or warn, not {text!r}")
    return text


def refusal(measurement: Measurement) -> str:
    """What the operator reads when builds are refused."""
    return (f"Cartridge builds are refused: the kit's user id ({measurement.uid}) is shared with other "
            f"programs on this server ({measurement.reason}). Give the kit a user id of its own "
            "(docs/build_sandbox.md, \"A user id for the kit alone\"), or set PRG32_BUILD_SHARED_UID=warn "
            "to accept the risk.")
