"""The kit's proposed PRG32 SDK change (docs/upstream/) still applies and does what it says.

The kit never changes the SDK checkout: the patch is applied to a copy. (The audio frame clock
and fresh mixer, the kit's other SDK proposal, is in the SDK since 01663b7.) This proves: it applies, the SDK's generated ABI files match its ABI table, the buzzer slots
keep their indices but lose their names, no public header offers the buzzer, and every
other entry keeps its index. PRG32_REQUIRE_SDK=1 (CI's WebAssembly job) turns a missing
checkout into a failure. The SDK's own test suite is run by hand (docs/upstream/README.md).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import test_wasm_runtime

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from pinned_sdk import pinned_checkout  # noqa: E402

# The patch is made against the SDK commit the kit pins (docs/upstream/README.md, static/wasm/BUILD.json).
PATCH_BASE = "79428bb52853ee7a5296c8b1eea1cf2517a73e3b"
PRG32_SDK = test_wasm_runtime.PRG32_SDK
PATCHES = [ROOT / "docs" / "upstream" / "prg32-sdk-retire-buzzer.patch"]


@pytest.fixture(scope="module")
def patched(tmp_path_factory):
    if not (PRG32_SDK / "prg32" / "abi" / "prg32_abi.json").is_file():
        if os.environ.get("PRG32_REQUIRE_SDK") == "1":
            pytest.fail(f"no PRG32 SDK checkout at {PRG32_SDK}")
        pytest.skip(f"no PRG32 SDK checkout at {PRG32_SDK} (set PRG32_SOURCE)")
    if shutil.which("git") is None:
        pytest.skip("needs git")
    base = pinned_checkout(PRG32_SDK, PATCH_BASE)
    if base is None:
        pytest.skip(f"this SDK checkout does not have {PATCH_BASE[:7]}, the patches' base")
    globals()["PRG32_SDK"] = base
    copy = tmp_path_factory.mktemp("sdk") / "PRG32"
    shutil.copytree(base, copy, ignore=shutil.ignore_patterns(".git", "build", "build-*", "managed_components", "__pycache__"))
    for patch in PATCHES:
        applied = subprocess.run(["git", "apply", "--directory=", str(patch)], cwd=copy, capture_output=True, text=True)
        assert applied.returncode == 0, f"{patch.name} no longer applies: {applied.stderr}"
    return copy


def generated(copy: Path) -> dict:
    namespace: dict = {}
    exec(compile((copy / "prg32/abi/abi_generated.py").read_text(), "abi_generated.py", "exec"), namespace)  # noqa: S102
    return namespace


def test_the_generated_abi_files_match_the_patched_table(patched):
    result = subprocess.run([sys.executable, "-m", "prg32", "abi", "check"], cwd=patched, capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(patched)})
    assert result.returncode == 0, result.stderr


def test_the_buzzer_slots_are_retired_and_every_other_slot_keeps_its_index(patched):
    original = json.loads((PRG32_SDK / "prg32/abi/prg32_abi.json").read_text())
    table = json.loads((patched / "prg32/abi/prg32_abi.json").read_text())
    assert (table["major"], table["minor"]) == (1, 18)      # the next minor after upstream's 1.17
    assert all(fn["retired"]["since"] == "1.18" for fn in table["functions"] if fn.get("retired"))
    assert len(table["functions"]) == len(original["functions"])
    for index, (before, after) in enumerate(zip(original["functions"], table["functions"])):
        assert before["name"] == after["name"], index          # the slot's history stays readable
        assert bool(after.get("retired")) == (index in (5, 7, 8)), index
    names = generated(patched)["IMPORT_NAMES"]
    assert [index for index, name in enumerate(names) if name is None] == [5, 7, 8]
    assert not any(name and "buzzer" in name for name in names)
    # every earlier compatible hash, ending with 1.17's, still loads
    hashes = generated(patched)["COMPATIBLE_ABI_HASHES"]
    assert hashes[:5] == [0x006427C2, 0x6BE6E8D0, 0x260F6136, 0xB3845925, 0x71B93E23]
    assert hashes[-1] == 0xFE1F7DA3
    c_table = (patched / "components/prg32/prg32_abi_table.c").read_text()
    assert c_table.count("(const void *)prg32_abi_retired_silent") == 3 and "buzzer" not in c_table


def test_no_public_sdk_header_offers_the_buzzer(patched):
    for header in sorted((patched / "components").glob("*/include/*.h")):
        text = header.read_text()
        assert not re.search(r"\bprg32_buzzer_\w+\s*\(", text), header.name
        assert "prg32_note_t" not in text, header.name


def test_the_examples_use_the_audio_engine(patched):
    for source in sorted((patched / "examples").rglob("game.*")) + sorted((patched / "cartridges").rglob("*.c")):
        if source.suffix in (".c", ".S"):
            assert "prg32_buzzer" not in source.read_text(), source.relative_to(patched)
