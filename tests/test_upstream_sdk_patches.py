"""The kit's SDK proposal, the buzzer's retirement, is in the pinned PRG32 SDK and does what it said.

riscv-prg32/PRG32#61 merged it as ABI 1.18 (e763b3d, 2026-12-10); the kit pins the SDK from
static/wasm/BUILD.json (b5a0cfe). (The audio frame clock and fresh mixer, the kit's other SDK
proposal, is in the SDK since 01663b7.) This proves, on a clean checkout of the pinned SDK: the
generated ABI files match its ABI table, the buzzer slots keep their indices and names in the
table but lose their import names, no public header offers the buzzer, and 1.17's hash still loads.
PRG32_REQUIRE_SDK=1 (CI's WebAssembly job) turns a missing checkout into a failure.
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
from pinned_sdk import pinned_checkout, pinned_revision  # noqa: E402

PRG32_SDK = test_wasm_runtime.PRG32_SDK


@pytest.fixture(scope="module")
def sdk():
    if not (PRG32_SDK / "prg32" / "abi" / "prg32_abi.json").is_file():
        if os.environ.get("PRG32_REQUIRE_SDK") == "1":
            pytest.fail(f"no PRG32 SDK checkout at {PRG32_SDK}")
        pytest.skip(f"no PRG32 SDK checkout at {PRG32_SDK} (set PRG32_SOURCE)")
    if shutil.which("git") is None:
        pytest.skip("needs git")
    checkout = pinned_checkout(PRG32_SDK)
    if checkout is None:
        pytest.skip(f"this SDK checkout does not have {pinned_revision()[:7]}, the kit's pin")
    return checkout


def generated(copy: Path) -> dict:
    namespace: dict = {}
    exec(compile((copy / "prg32/abi/abi_generated.py").read_text(), "abi_generated.py", "exec"), namespace)  # noqa: S102
    return namespace


def test_the_generated_abi_files_match_the_table(sdk):
    result = subprocess.run([sys.executable, "-m", "prg32", "abi", "check"], cwd=sdk, capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(sdk)})
    assert result.returncode == 0, result.stderr


def test_the_buzzer_slots_are_retired_and_every_other_slot_keeps_its_index(sdk):
    table = json.loads((sdk / "prg32/abi/prg32_abi.json").read_text())
    # PRG32#61 retired them in 1.18; 1.19 to 1.22 (microSD files and cartridges, web, icons)
    # only appended entries 182-201.
    assert (table["major"], table["minor"]) == (1, 22)
    assert all(fn["retired"]["since"] == "1.18" for fn in table["functions"] if fn.get("retired"))
    assert len(table["functions"]) == 202                   # no slot removed: every index stays
    retired = {index: fn["name"] for index, fn in enumerate(table["functions"]) if fn.get("retired")}
    # the slot's history stays readable in the table
    assert retired == {5: "prg32_buzzer_tone", 7: "prg32_buzzer_play_notes", 8: "prg32_buzzer_sample_u8"}
    names = generated(sdk)["IMPORT_NAMES"]
    assert [index for index, name in enumerate(names) if name is None] == [5, 7, 8]
    assert not any(name and "buzzer" in name for name in names)
    # every earlier compatible hash, 1.17's to 1.21's last, still loads
    hashes = generated(sdk)["COMPATIBLE_ABI_HASHES"]
    assert hashes[:5] == [0x006427C2, 0x6BE6E8D0, 0x260F6136, 0xB3845925, 0x71B93E23]
    assert hashes[-5:] == [0xFE1F7DA3, 0x09996DC8, 0x23D9DDA4, 0x5AA3DFDD, 0xE87FA0C4]
    c_table = (sdk / "components/prg32/prg32_abi_table.c").read_text()
    assert c_table.count("(const void *)prg32_abi_retired_silent") == 3 and "buzzer" not in c_table


def test_no_public_sdk_header_offers_the_buzzer(sdk):
    for header in sorted((sdk / "components").glob("*/include/*.h")):
        text = header.read_text()
        assert not re.search(r"\bprg32_buzzer_\w+\s*\(", text), header.name
        assert "prg32_note_t" not in text, header.name


def test_the_examples_use_the_audio_engine(sdk):
    for source in sorted((sdk / "examples").rglob("game.*")) + sorted((sdk / "cartridges").rglob("*.c")):
        if source.suffix in (".c", ".S"):
            assert "prg32_buzzer" not in source.read_text(), source.relative_to(sdk)
