"""The eight-voice audio engine in the browser core, on the conformance cartridge (ADR-0021).

tests/fixtures/audio/conformance.prg32 (tools/build_audio_fixtures.py) runs in the
WebAssembly core under Node (tools/audio_capture.mjs). What is checked comes from
contracts/prg32-audio-contract-1.json, not from the engine's own output:

- all 8 voices sound at once, each with its own waveform, ADSR, volume and pan;
- sustain levels are exactly sustain * 257; releases end; the attack of a slow voice lasts;
- hard left and hard right are really separate (zero energy on the other side);
- channel pan, channel volume and master volume change the sound while voices play;
- the mix clips at the 16-bit limits and never beyond; stop and release leave exact silence;
- the soundtrack in the cartridge's audio block plays instrument N on voice N;
- a note on a busy voice replaces it; an old buzzer cartridge is silent and counted;
- a damaged audio block stops the cartridge from loading, as on the console;
- the run is deterministic, equal to the native build, and to the recorded trace and hash.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "audio"
CONTRACT = json.loads((ROOT / "contracts" / "prg32-audio-contract-1.json").read_text())
EXPECTED = FIXTURES / "expected.json"
FRAMES = 170
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")


def capture(cartridge: str, frames: int = FRAMES, module: str | None = None, label: str | None = None) -> dict:
    """Run a fixture cartridge in the browser core. With PRG32_AUDIO_EVIDENCE=<folder> (CI sets it),
    its stereo PCM (WAV) and the per-frame voice trace (JSON) are kept there as evidence."""
    evidence = os.environ.get("PRG32_AUDIO_EVIDENCE")
    wav = []
    if evidence and label:
        Path(evidence).mkdir(parents=True, exist_ok=True)
        wav = [str(Path(evidence) / f"{label}.wav")]
    command = ["node", str(ROOT / "tools" / "audio_capture.mjs"), *(["--module", module] if module else []),
               str(FIXTURES / cartridge), str(frames), *wav]
    result = subprocess.run(command, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    if wav:
        (Path(evidence) / f"{label}.json").write_text(result.stdout)
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def run():
    if shutil.which("node") is None:
        pytest.skip("Node.js is not installed")
    return capture("conformance.prg32", label="conformance-wasm")


def frame(run, number):
    return run["frames"][number]


def active(run, number):
    return [voice["active"] for voice in frame(run, number)["voices"]]


def adsr_ms(value: int) -> float:
    return 0 if value == 0 else 1 + value * value * 2000 // 65025    # the contract's formula


def envelope_ms(value: int, distance: int) -> float:
    """How long a stage really takes: the level moves by a whole step per sample (contract "adsr")."""
    samples = max(1, 22050 * adsr_ms(value) // 1000)
    step = -(-distance // samples)
    return -(-distance // step) * 1000 / 22050


def test_eight_voices_sound_at_once_each_with_its_own_envelope(run):
    voices = frame(run, 2)["voices"]
    assert all(voice["active"] and voice["synth"] for voice in voices)
    assert [voice["pan"] for voice in voices] == [-64, -45, -27, -9, 9, 27, 45, 63]
    assert [voice["volume"] for voice in voices] == [255, 230, 205, 180, 155, 130, 105, 80]
    assert len({voice["state"] for voice in voices}) >= 3       # attack, decay and sustain at the same time
    assert frame(run, 2)["peakLeft"] > 0 and frame(run, 2)["peakRight"] > 0


def test_sustain_levels_are_exactly_sustain_times_257(run):
    sustains = [160, 200, 120, 60, 255, 80, 230, 255]
    voices = frame(run, 22)["voices"]                              # every voice has reached sustain
    assert all(voice["state"] == 3 for voice in voices)
    assert [voice["level"] for voice in voices] == [value * 257 for value in sustains]


def test_a_slow_attack_lasts_its_time_and_releases_end(run):
    attack_frames = envelope_ms(100, 65535) / (1000 / 30)          # voice 4: about 308 ms, 9 frames
    in_attack = [number for number in range(2, 20) if frame(run, number)["voices"][4]["state"] == 1]
    assert abs(len(in_attack) - attack_frames) <= 2
    for voice, release, sustain in ((0, 80, 160), (1, 40, 200), (2, 120, 120), (3, 30, 60)):   # released at 24
        ended = next(number for number in range(24, 40) if not active(run, number)[voice])
        assert abs(ended - 24 - envelope_ms(release, sustain * 257) / (1000 / 30)) <= 1.5, (voice, ended)
        assert frame(run, 25)["voices"][voice]["state"] in (4, 0)
    assert all(active(run, 30)[4:])                                # 4..7 still sustaining


def test_hard_left_and_hard_right_are_separate(run):
    left_only = [frame(run, number) for number in range(45, 59)]   # the sample, pan -64
    assert all(item["energyRight"] == 0 for item in left_only) and sum(item["energyLeft"] for item in left_only) > 0
    right_only = [frame(run, number) for number in range(61, 70)]  # one voice, pan 63
    assert all(item["energyLeft"] == 0 for item in right_only) and sum(item["energyRight"] for item in right_only) > 0


def test_pan_and_volume_changes_act_on_playing_voices(run):
    assert frame(run, 13)["voices"][2]["pan"] == 63                # moved hard right at frame 12
    assert frame(run, 13)["voices"][5]["volume"] == 130            # its note volume stays; the channel is turned down
    before = sum(frame(run, number)["energyLeft"] + frame(run, number)["energyRight"] for number in (16, 17))
    after = sum(frame(run, number)["energyLeft"] + frame(run, number)["energyRight"] for number in (20, 21))
    assert 0.25 < after / before < 0.5                             # master 160 -> 96: about (96/160)^2 = 0.36


def test_the_mix_clips_at_the_16_bit_limits(run):
    loud = [frame(run, number) for number in range(135, 144)]
    assert all(item["clipped"] for item in loud)
    assert all(item["peakLeft"] <= 32768 and item["peakRight"] <= 32768 for item in run["frames"])


def test_stop_and_release_leave_exact_silence(run):
    for first, last in ((41, 43), (131, 133), (145, 147), (157, FRAMES)):
        for number in range(first, last + 1):
            item = frame(run, number)
            assert item["count"] > 0 and item["peakLeft"] == 0 and item["peakRight"] == 0, number
            assert not any(active(run, number)), number


def test_the_soundtrack_plays_instrument_n_on_voice_n(run):
    voices = frame(run, 71)["voices"]
    assert active(run, 71)[:3] == [1, 1, 1]
    assert voices[2]["state"] == 1 and voices[1]["state"] in (2, 3)    # instrument 2 attacks slowly, 1 at once
    assert any(frame(run, number)["voices"][7]["active"] for number in range(80, 120))
    assert sum(frame(run, number)["energyLeft"] for number in range(71, 120)) > 0


def test_a_note_on_a_busy_voice_replaces_it(run):
    voice = frame(run, 149)["voices"][0]
    assert voice["active"] and voice["state"] == 1                 # instrument 2's attack, not instrument 1's
    assert not any(active(run, 149)[1:])


def test_the_run_is_deterministic_and_matches_the_record(run):
    again = capture("conformance.prg32")
    assert again["pcm_fnv1a"] == run["pcm_fnv1a"] == run["state"]["audio_pcm_fnv1a"]
    assert run["samples"] == 2 * sum(item["count"] for item in run["frames"]) and run["dropped"] == 0
    trace = [[[v["active"], v["state"], v["level"], v["volume"], v["pan"]] for v in item["voices"]]
             for item in run["frames"]]
    record = {"pcm_fnv1a": run["pcm_fnv1a"], "samples": run["samples"], "voice_trace": trace}
    if os.environ.get("PRG32_RECORD_AUDIO") == "1":
        EXPECTED.write_text(json.dumps(record, separators=(",", ":")) + "\n")
    assert json.loads(EXPECTED.read_text()) == record


FRAME_MS, BUFFER_MS, BUFFER_FRAMES = 33, 20, 441


def buffer_of_frame(frame: int) -> int:
    """The scheduling boundary (ADR-0021): an audio call made in frame N (from 0, with init)
    takes effect at N x 33 ms, so it sounds from the 20 ms buffer that holds that moment."""
    return frame * FRAME_MS // BUFFER_MS


def pcm_buffers(cartridge: Path, frames: int, folder: Path) -> list[bytes]:
    import wave

    wav = folder / "pcm.wav"
    result = subprocess.run(["node", str(ROOT / "tools" / "audio_capture.mjs"), str(cartridge), str(frames), str(wav)],
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    with wave.open(str(wav)) as source:
        pcm = source.readframes(source.getnframes())
    size = BUFFER_FRAMES * 4
    return [pcm[index:index + size] for index in range(0, len(pcm) - size + 1, size)]


def first_sounding(buffers: list[bytes], start: int) -> int:
    return next(index for index in range(start, len(buffers)) if any(buffers[index]))


@needs_node
def test_frame_triggered_effects_sound_from_their_frames_buffer(tmp_path):
    """The console check's drum (frame 200), held note (230) and stop (245) start exactly at
    sample buffer_of_frame(N) x 441 - not one 20 ms buffer earlier or later. The QEMU firmware
    and PRG32-QT keep the same boundary, so their recordings equal the browser core's."""
    buffers = pcm_buffers(FIXTURES / "hardware" / "audio_check-qemu.prg32", 300, tmp_path)
    drum, held, stop = buffer_of_frame(200), buffer_of_frame(230), buffer_of_frame(245)
    assert (drum, held, stop) == (330, 379, 404)
    assert not any(b"".join(buffers[drum - 20:drum])) and any(buffers[drum])    # silence, then the drum
    assert first_sounding(buffers, held - 10) == held                            # after the drum has ended
    assert all(any(buffer) for buffer in buffers[held:stop])                     # held until the stop
    assert not any(b"".join(buffers[stop:stop + 40]))                            # exact silence from the stop


@needs_node
def test_an_old_buzzer_cartridge_is_silent_and_counted():
    legacy = capture("legacy_buzzer.prg32", frames=10, label="legacy-buzzer-wasm")
    assert legacy["buzzer_calls"] == 2
    assert all(item["peakLeft"] == 0 and item["peakRight"] == 0 for item in legacy["frames"])


@needs_node
def test_a_damaged_audio_block_stops_the_cartridge_from_loading(tmp_path):
    cartridge = bytearray((FIXTURES / "conformance.prg32").read_bytes())
    block = cartridge.index(b"AUD0")
    cartridge[block + 8:block + 10] = (200).to_bytes(2, "little")   # sample_count beyond the limit (64)
    damaged = tmp_path / "damaged.prg32"
    damaged.write_bytes(bytes(cartridge))
    result = subprocess.run(["node", str(ROOT / "tools" / "audio_capture.mjs"), str(damaged), "1"],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 3 and ("AUDIO block" in result.stderr or "AUD0" in result.stderr)


def test_the_contract_numbers_the_test_relies_on():
    assert CONTRACT["voices"]["count"] == 8 and CONTRACT["output"]["sample_rate_hz"] == 22050
    assert CONTRACT["adsr"]["sustain_level"] == "sustain * 257 of 65535"
    assert adsr_ms(255) == 2001 and adsr_ms(1) == 1


def test_the_native_build_renders_the_same_samples(run, tmp_path_factory):
    """The same engine compiled natively (the golden-test harness) gives the same PCM, bit for bit."""
    from test_wasm_runtime import PRG32_SDK, PRG32QT, native_states

    if not (PRG32QT / "src" / "core" / "Runtime.cpp").is_file() or shutil.which("cmake") is None:
        pytest.skip("needs a PRG32-QT checkout and CMake")
    if not (PRG32_SDK / "components" / "prg32_audio" / "audio_synth.c").is_file():
        pytest.skip("needs a PRG32 SDK checkout")
    build = tmp_path_factory.mktemp("audio-native")
    subprocess.run(["cmake", "-S", str(ROOT / "wasm"), "-B", str(build), f"-DPRG32QT_DIR={PRG32QT}",
                    f"-DPRG32_DIR={PRG32_SDK}", "-DCMAKE_BUILD_TYPE=Release"], check=True, capture_output=True)
    subprocess.run(["cmake", "--build", str(build), "--parallel"], check=True, capture_output=True)
    native = native_states(build / "prg32-core-harness", FIXTURES / "conformance.prg32", frames=FRAMES, every=10)
    wasm = {item["frame"]: item for item in run["frames"]}
    assert native[-1]["audio_pcm_fnv1a"] == run["pcm_fnv1a"]
    assert native[-1]["frames"] == FRAMES and wasm[FRAMES]["count"] > 0


def _intact(folder: Path, name: str, cartridge: Path | None = None) -> dict:
    """A kept recording: its firmware WAV has the SHA-256 its comparison.json names."""
    import hashlib
    import wave

    report = json.loads((folder / name / "comparison.json").read_text())
    if cartridge is not None:
        assert hashlib.sha256(cartridge.read_bytes()).hexdigest() == report["cartridge"]["sha256"], name
    with wave.open(str(folder / name / "firmware.wav")) as source:
        assert hashlib.sha256(source.readframes(source.getnframes())).hexdigest() == report["firmware_pcm_sha256"], name
    return report


QEMU_CARTRIDGES = {"conformance": FIXTURES / "conformance.prg32",
                   "audio_check-qemu": FIXTURES / "hardware" / "audio_check-qemu.prg32"}


def test_the_first_qemu_recordings_are_intact():
    """docs/evidence/qemu-audio/2026-10-21: the first firmware recordings (SDK 679dfb5), kept as history.
    The browser core has followed the firmware's engine since (2026-12-08-main below)."""
    evidence = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-10-21"
    for name, cartridge in QEMU_CARTRIDGES.items():
        report = _intact(evidence, name, cartridge)
        assert report["identical_sounding_chunks"] > 0


# 2026-10-21-patched: the first SDK patch (QEMU audio on the emulated clock, a fresh mixer per
# cartridge). Whole recordings lined up at one shift but frame-triggered effects could land one
# 20 ms buffer apart, in two phases from run to run. Kept as history; its patch has moved on.
PATCHED = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-10-21-patched"
# 2026-10-21-frame-clock: the patch with the audio frame clock (ADR-0021), now in PRG32 main
# (01663b7): whole recordings equal sample for sample, in every run. Kept as history.
FRAME_CLOCK = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-10-21-frame-clock"
# 2026-12-08-main: PRG32 main 79428bb (ABI 1.17), unpatched, against the browser core built from it.
# Kept as history; the same sound as 2026-12-11.
MAIN_1_17 = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-12-08-main"
# 2026-12-11-main: PRG32 main b5a0cfe (ABI 1.18), unpatched, against the browser core built from it.
# Kept as history; the same sound as 2026-12-26.
MAIN_1_18 = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-12-11-main"
# 2026-12-13-development: PRG32 development c234566 (ABI 1.19), unpatched, against the browser core built from it.
# Kept as history; the same sound as 2026-12-26.
DEVELOPMENT_1_19 = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-12-13-development"
# 2026-12-26-main: PRG32 main a82a465 (ABI 1.22), unpatched, against the browser core built from it.
MAIN = ROOT / "docs" / "evidence" / "qemu-audio" / "2026-12-26-main"


def test_the_earlier_patched_recordings_are_intact():
    for name in ("conformance", "audio_check-qemu-phase-a", "audio_check-qemu-phase-b"):
        report = _intact(PATCHED, name)
        assert not report["aligned"]["whole_recording_equal"]          # what the frame clock fixed


@pytest.mark.parametrize("name", sorted(QEMU_CARTRIDGES))
def test_the_abi_1_17_recordings_are_intact_and_sound_the_same(name):
    """2026-12-08-main (PRG32 79428bb, ABI 1.17): kept as history. The SDK's audio engine did not change
    up to b5a0cfe (nor, in the sources compiled, up to a82a465), and the 2026-12-26 recording of the same
    cartridge has the same whole-recording hash."""
    old = _intact(MAIN_1_17, name, QEMU_CARTRIDGES[name])
    new = json.loads((MAIN / name / "comparison.json").read_text())
    assert old["firmware"]["sdk_revision"].startswith("79428bb") and old["aligned"]["whole_recording_equal"]
    assert old["aligned"]["firmware_aligned_sha256"] == new["aligned"]["firmware_aligned_sha256"]


@pytest.mark.parametrize("name", sorted(QEMU_CARTRIDGES))
def test_the_abi_1_18_recordings_are_intact_and_sound_the_same(name):
    """2026-12-11-main (PRG32 b5a0cfe, ABI 1.18): kept as history. The engine sources the firmware and the
    browser core compile did not change up to a82a465, and the 2026-12-26 recording of the same cartridge has
    the same whole-recording hash."""
    old = _intact(MAIN_1_18, name, QEMU_CARTRIDGES[name])
    new = json.loads((MAIN / name / "comparison.json").read_text())
    assert old["firmware"]["sdk_revision"].startswith("b5a0cfe") and old["aligned"]["whole_recording_equal"]
    assert old["aligned"]["firmware_aligned_sha256"] == new["aligned"]["firmware_aligned_sha256"]


@pytest.mark.parametrize("name", sorted(QEMU_CARTRIDGES))
def test_the_abi_1_19_recordings_are_intact_and_sound_the_same(name):
    """2026-12-13-development (PRG32 c234566, ABI 1.19): kept as history, the same whole-recording hash as
    the 2026-12-26 recording of the same cartridge."""
    old = _intact(DEVELOPMENT_1_19, name, QEMU_CARTRIDGES[name])
    new = json.loads((MAIN / name / "comparison.json").read_text())
    assert old["firmware"]["sdk_revision"].startswith("c234566") and old["aligned"]["whole_recording_equal"]
    assert old["aligned"]["firmware_aligned_sha256"] == new["aligned"]["firmware_aligned_sha256"]


@pytest.mark.parametrize("name", sorted(QEMU_CARTRIDGES))
def test_the_frame_clock_recordings_are_intact(name):
    """2026-10-21-frame-clock: recorded with the patch kept beside it, which changes the same lines as
    the kit's upstream patch; equal over the whole recording in every run, as recorded then."""
    import hashlib

    report = _intact(FRAME_CLOCK, name, QEMU_CARTRIDGES[name])
    recorded = FRAME_CLOCK / "prg32-sdk-audio-clock-and-reset-679dfb5.patch"
    assert report["firmware"]["patches"][0]["sha256"] == hashlib.sha256(recorded.read_bytes()).hexdigest()
    patch = ROOT / "docs" / "upstream" / "prg32-sdk-audio-clock-and-reset.patch"
    changed = [[line for line in path.read_text().splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---")]
               for path in (recorded, patch)]
    assert changed[0] == changed[1]
    assert report["aligned"]["whole_recording_equal"]


@needs_node
@pytest.mark.parametrize("name", sorted(QEMU_CARTRIDGES))
def test_qemu_firmware_equals_the_browser_core_over_the_whole_recording(name, tmp_path):
    """docs/evidence/qemu-audio/2026-12-26-main: PRG32 main, the SDK revision the browser core is built
    from (static/wasm/BUILD.json), with no kit patch, in QEMU. The firmware recording is intact; this
    browser core renders the recorded browser side; at the recorded shift every 20 ms chunk is equal,
    so the aligned firmware PCM has the browser PCM's SHA-256. Three runs."""
    import hashlib
    import sys
    import wave

    sys.path.insert(0, str(ROOT / "tools"))
    from qemu_audio_capture import aligned

    report = _intact(MAIN, name, QEMU_CARTRIDGES[name])
    build = json.loads((ROOT / "static" / "wasm" / "BUILD.json").read_text())
    assert report["firmware"]["sdk_revision"].startswith(build["audio"]["revision"][:12])
    assert report["firmware"]["patches"] == []
    with wave.open(str(MAIN / name / "firmware.wav")) as source:
        firmware = source.readframes(source.getnframes())
    wav = tmp_path / "browser.wav"
    run = subprocess.run(["node", str(ROOT / "tools" / "audio_capture.mjs"), str(QEMU_CARTRIDGES[name]),
                          str(int(report["seconds"] * 30) + 1), str(wav)], capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
    with wave.open(str(wav)) as source:
        browser = source.readframes(source.getnframes())
    assert hashlib.sha256(browser).hexdigest() == report["browser_pcm_sha256"]
    again = aligned(firmware, browser)
    assert again == report["aligned"]
    # The shift is where the recorder noticed the start line on the serial console (since 79428bb the
    # setup menu's cartridge picker takes a second Enter): capture timing, not sound.
    assert 0 <= again["shift_chunks"] <= 3 and again["whole_recording_equal"]
    assert again["compared_chunks"] == report["browser_chunks"] == len(browser) // (441 * 4)   # every chunk
    assert again["firmware_aligned_sha256"] == again["browser_sha256"] == hashlib.sha256(browser[:again["compared_chunks"] * 441 * 4]).hexdigest()
    repeats = sorted((MAIN / name).glob("run*-comparison.json"))
    assert len(repeats) == 2
    for repeat in repeats:                                  # the same in every run
        other = json.loads(repeat.read_text())
        assert other["firmware"]["flash_sha256"] == report["firmware"]["flash_sha256"]
        assert other["aligned"]["whole_recording_equal"], repeat.name
        assert other["aligned"]["firmware_aligned_sha256"] == report["aligned"]["firmware_aligned_sha256"], repeat.name


@needs_node
def test_a_one_buffer_shift_of_one_effect_breaks_whole_recording_equality():
    """The comparison itself: moving the console check's drum one 20 ms buffer later or earlier in
    the firmware recording (what the old QEMU path did) is reported as a difference."""
    import sys
    import wave

    sys.path.insert(0, str(ROOT / "tools"))
    from qemu_audio_capture import CHUNK_BYTES, aligned

    with wave.open(str(FRAME_CLOCK / "audio_check-qemu" / "firmware.wav")) as source:
        firmware = source.readframes(source.getnframes())
    report = json.loads((FRAME_CLOCK / "audio_check-qemu" / "comparison.json").read_text())
    browser = firmware[:report["aligned"]["compared_chunks"] * CHUNK_BYTES]
    assert aligned(firmware, browser)["whole_recording_equal"]
    chunks = [firmware[i:i + CHUNK_BYTES] for i in range(0, len(firmware), CHUNK_BYTES)]
    drum = buffer_of_frame(200)
    for moved in (chunks[:drum] + [bytes(CHUNK_BYTES)] + chunks[drum:-1],          # one buffer late
                  chunks[:drum - 1] + chunks[drum:] + [bytes(CHUNK_BYTES)]):       # one buffer early
        result = aligned(b"".join(moved), browser)
        assert not result["whole_recording_equal"]
        assert drum in result["differing_chunks"] or drum - 1 in result["differing_chunks"]


@pytest.mark.skipif(os.environ.get("PRG32_LIVE_QEMU") != "1",
                    reason="live QEMU firmware run is opt-in: PRG32_LIVE_QEMU=1 (needs ESP-IDF and Espressif QEMU)")
def test_live_qemu_audio_does_not_drift(tmp_path):
    """Builds the PRG32 firmware, records the console check in QEMU and fails unless the whole
    recording equals the browser core's, sample for sample. The frame clock is in the SDK since
    01663b7; an older SDK gets the kit's patch (docs/upstream/prg32-sdk-audio-clock-and-reset.patch)."""
    out = tmp_path / "evidence"
    env = {**os.environ, "PRG32_QEMU_EXTRA": "-icount shift=3,sleep=off"}
    # ESP-IDF's own Python (export.sh sets IDF_PYTHON_ENV_PATH): the firmware build runs idf.py with it.
    idf_python = Path(os.environ.get("IDF_PYTHON_ENV_PATH", "")) / "bin" / "python"
    python = str(idf_python) if idf_python.is_file() else sys.executable
    sdk = Path(os.environ.get("PRG32_SOURCE") or ROOT.parent / "PRG32")
    patch = [] if (sdk / "components/prg32_audio/include/prg32_audio_frame_clock.h").is_file() else \
        ["--patch", str(ROOT / "docs" / "upstream" / "prg32-sdk-audio-clock-and-reset.patch")]
    result = subprocess.run([python, str(ROOT / "tools" / "qemu_audio_capture.py"), "--build", *patch,
                             str(FIXTURES / "hardware" / "audio_check-qemu.prg32"), "--seconds", "11", "--out", str(out)],
                            capture_output=True, text=True, timeout=3600, env=env)
    assert result.returncode == 0, result.stderr[-3000:]
    aligned = json.loads((out / "comparison.json").read_text())["aligned"]
    assert aligned["whole_recording_equal"], aligned
