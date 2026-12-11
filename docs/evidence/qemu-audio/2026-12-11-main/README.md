# PRG32 `main` (ABI 1.18) firmware in QEMU equals the browser core (2026-12-11)

The kit moved to PRG32 `main` `b5a0cfe` (ABI 1.18: riscv-prg32/PRG32#61 retired the buzzer) and
PRG32-QT `main` `3b30c80`. The browser core was rebuilt from both, and the PRG32 firmware's
sound in Espressif's QEMU still equals it, sample for sample, over the whole recording, in every run.
The SDK's audio engine (`components/prg32_audio`) did not change between `79428bb` and
`b5a0cfe`, and the whole-recording hashes are the same as on 2026-12-08
([`../2026-12-08-main/`](../2026-12-08-main/README.md), kept as history).

| | |
|---|---|
| Firmware | PRG32 `b5a0cfe` (`main`, ABI 1.18), no patch, ESP-IDF 5.4, QEMU profile + `tests/fixtures/audio/sdkconfig.qemu-stereo` (`firmware-sdkconfig`, identical to 2026-12-08's) |
| QEMU | 9.0.0 (esp_develop_9.0.0_20240606), SDL dummy display, no `-icount` |
| Browser core | `static/wasm`, built from PRG32 `b5a0cfe` (audio engine) and PRG32-QT `3b30c80` (core and audio port), kit `fd29bf7` plus the alignment change |
| Cartridges | the committed `tests/fixtures/audio/conformance.prg32` and `hardware/audio_check-qemu.prg32`, not rebuilt: older-ABI cartridges that the 1.18 firmware runs (its compatible hashes) |
| Recorder | `tools/qemu_audio_capture.py --firmware` |

## Results

| Recording | Buffers equal at one shift | Whole-recording SHA-256 (firmware aligned = browser) |
|---|---|---|
| `audio_check-qemu/`, 11 s | **546 of 546**, runs 1–3 (shifts 1, 2, 1) | `ae0746946ba795de223ba867769597927465c0222d7ee1cb949a961a4b470895` |
| `conformance/`, 7 s | **348 of 348**, runs 1–3 (shifts 2, 1, 2) | `96b04b184a5e5317b2e75126c446c0161ec11150c4fbafcc7b226d177b9c6f4d` |

The shift is where the recorder noticed the cartridge's start line on the serial console:
capture timing, not sound. `run2-comparison.json` and `run3-comparison.json` are the repeat
runs; `firmware.wav` and `firmware-serial.log` are from run 1.

## Checked by

`tests/test_audio_conformance.py::test_qemu_firmware_equals_the_browser_core_over_the_whole_recording`
(this folder) and `::test_the_abi_1_17_recordings_are_intact_and_sound_the_same` (2026-12-08 against
this one).

## How it was made

```bash
. $HOME/esp-idf/export.sh
# the firmware, once, from a clean clone of PRG32 at b5a0cfe (build_firmware in the tool)
python3 tools/qemu_audio_capture.py --firmware <clone>/build-qemu --sdk <clone> \
    --seconds 7 --out <dir> tests/fixtures/audio/conformance.prg32
python3 tools/qemu_audio_capture.py --firmware <clone>/build-qemu --sdk <clone> \
    --seconds 11 --out <dir> tests/fixtures/audio/hardware/audio_check-qemu.prg32
```
