# PRG32 `main` (ABI 1.22) firmware in QEMU equals the browser core (2026-12-26)

The kit's branch `align/prg32-abi-1.22` moves to PRG32 `main` `a82a465` (ABI 1.22, release v1.9.6)
and PRG32-QT `bf1a29f` (branch `abi-1.22-align`). The browser core was rebuilt from both, and the
PRG32 firmware's sound in Espressif's QEMU still equals it, sample for sample, over the whole
recording, in every run. The engine sources the browser core compiles did not change between
`c234566` and `a82a465` (what changed in `components/prg32_audio` is output drivers, their pins and a
build option), and the whole-recording hashes are the same as on 2026-12-13
([`../2026-12-13-development/`](../2026-12-13-development/README.md), kept as history).

| | |
|---|---|
| Firmware | PRG32 `a82a465` (`main`, ABI 1.22), no patch, ESP-IDF 5.5.6 (5.4 for the earlier recordings), QEMU profile + `tests/fixtures/audio/sdkconfig.qemu-stereo` (`firmware-sdkconfig`) |
| QEMU | 9.0.0 (esp_develop_9.0.0_20240606), SDL dummy display, no `-icount` |
| Browser core | `static/wasm`, built from PRG32 `a82a465` (audio engine) and PRG32-QT `bf1a29f` (core and audio port), Emscripten 7.0.5 |
| Cartridges | the committed `tests/fixtures/audio/conformance.prg32` and `hardware/audio_check-qemu.prg32`, not rebuilt: older-ABI cartridges that the 1.22 firmware runs (its compatible hashes) |
| Recorder | `tools/qemu_audio_capture.py --firmware` |

## Results

| Recording | Buffers equal at one shift | Whole-recording SHA-256 (firmware aligned = browser) |
|---|---|---|
| `audio_check-qemu/`, 11 s | **546 of 546**, runs 1–3 (shifts 2, 2, 1) | `ae0746946ba795de223ba867769597927465c0222d7ee1cb949a961a4b470895` |
| `conformance/`, 7 s | **348 of 348**, runs 1–3 (shifts 2, 2, 1) | `96b04b184a5e5317b2e75126c446c0161ec11150c4fbafcc7b226d177b9c6f4d` |

The shift is where the recorder noticed the cartridge's start line on the serial console:
capture timing, not sound. `run2-comparison.json` and `run3-comparison.json` are the repeat
runs; `firmware.wav` is from run 1. All six recordings used the same flash image.

These six were made one after another. An earlier attempt that ran all six at the same time was
thrown away: one recording timed out and two started too late to hold the first buffers. Every
sample that could be compared was equal there too, but record one at a time.

## Checked by

`tests/test_audio_conformance.py::test_qemu_firmware_equals_the_browser_core_over_the_whole_recording`
(this folder) and the tests beside it that compare the kept 2026-12-08, 2026-12-11 and 2026-12-13
recordings with this one.

## How it was made

```bash
. <ESP-IDF 5.5.6>/export.sh
# the firmware, once, from a clean clone of PRG32 at a82a465 (build_firmware in the tool)
python3 tools/qemu_audio_capture.py --firmware <clone>/build-qemu --sdk <PRG32 at a82a465> \
    --seconds 7 --out <dir> tests/fixtures/audio/conformance.prg32
python3 tools/qemu_audio_capture.py --firmware <clone>/build-qemu --sdk <PRG32 at a82a465> \
    --seconds 11 --out <dir> tests/fixtures/audio/hardware/audio_check-qemu.prg32
```
