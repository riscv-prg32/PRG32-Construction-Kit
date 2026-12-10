"""The CartridgeStore the kit's cross-repository tests talk to (docs/upstream/README.md §6.1).

The kit and the Store share one account username; the Store keeps its pseudonymous public
handle apart. That contract is in the canonical Store (riscv-prg32/PRG32-CartridgeStore, named
CartridgeStore before 2026-12-10) since #34 (``2d1e44c``). The kit pins the revision in
``contracts/prg32-store-contract-1.json`` (``store_reference.checked_against``, now ``75cc443``,
which CI's Store job checks out).

``store_source()`` decides, in this order:

1. ``PRG32_CARTRIDGE_STORE_SOURCE`` set: that checkout, as it is (CI checks out the pin);
2. the Store next to the kit already has the contract (its ``tests/test_shared_identity.py``):
   that checkout, as it is;
3. otherwise a clean clone of it at the pinned revision, in
   ``build/pinned-store/<revision>`` (made once, reused after). If the Store next to the kit
   does not have that revision yet, it is fetched into the clone from the Store's own
   ``origin``;
4. if none of that works, the checkout as it is, and the tests show what it does.

The Store next to the kit is only read (``git clone``); nothing is written into it.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADJACENT = ROOT.parent / "CartridgeStore"
CONTRACT = ROOT / "contracts" / "prg32-store-contract-1.json"
CONTRACT_MARKER = Path("tests") / "test_shared_identity.py"


def pinned_revision() -> str:
    """The Store commit the contract was checked against."""
    return json.loads(CONTRACT.read_text(encoding="utf-8"))["store_reference"]["checked_against"]


def _git(path: Path, *args: str) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True,
                              timeout=300).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def pinned_clone(source: Path) -> Path | None:
    """A clean clone of ``source`` at the pinned revision; None if the revision cannot be had."""
    revision = pinned_revision()
    clone = ROOT / "build" / "pinned-store" / revision[:12]
    if (clone / CONTRACT_MARKER).is_file() and _git(clone, "rev-parse", "HEAD") == revision \
            and _git(clone, "status", "--porcelain") == "":
        return clone
    clone.parent.mkdir(parents=True, exist_ok=True)
    if not (clone / ".git").is_dir() and _git(clone.parent, "clone", "-q", "--no-hardlinks", "--no-checkout",
                                                str(source), str(clone)) is None:
        return None
    if _git(clone, "cat-file", "-e", revision + "^{commit}") is None:
        origin = _git(source, "remote", "get-url", "origin")      # read from the Store, never written
        if not origin or _git(clone, "fetch", "-q", origin, revision) is None:
            return None
    if _git(clone, "checkout", "-q", "--force", "--detach", revision) is None:
        return None
    _git(clone, "clean", "-q", "-fdx")
    return clone


def store_source() -> Path:
    chosen = os.environ.get("PRG32_CARTRIDGE_STORE_SOURCE") or os.environ.get("PRG32_STORE_SOURCE")
    if chosen:
        return Path(chosen)
    if not (ADJACENT / "cartridge_store").is_dir() or (ADJACENT / CONTRACT_MARKER).is_file():
        return ADJACENT
    return pinned_clone(ADJACENT) or ADJACENT


if __name__ == "__main__":
    print(store_source())
