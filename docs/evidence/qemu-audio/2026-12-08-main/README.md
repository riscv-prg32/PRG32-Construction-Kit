# PRG32 `main` firmware in QEMU equals the browser core (2026-12-08)

The PRG32 firmware's sound in Espressif's QEMU equals the browser core's, sample for sample,
over the whole recording, in every run. The firmware is PRG32 `main` as released, with no kit
patch: the audio frame clock the kit proposed is upstream (`01663b7`).

| | |
|---|---|
| Firmware | PRG32 `79428bb` (`main`, ABI 1.17), no patch, ESP-IDF 5.4.0, QEMU profile + `tests/fixtures/audio/sdkconfig.qemu-stereo` (`firmware-sdkconfig`) |
| QEMU | 9.0.0 (esp_develop_9.0.0_20240606), SDL dummy display, no `-icount` (the 2026-10-21 runs used `-icount shift=3,sleep=off`) |
| Browser core | `static/wasm`, built from PRG32 `79428bb` (audio engine) and PRG32-QT `99c4803` (core and audio port), kit `5ac6d6f` plus the alignment change |
| Recorder | `tools/qemu_audio_capture.py --firmware`, which since this run also knows the new setup menu (`prg32_input_menu_live()`) and presses Enter until the cartridge picker has started the cartridge |

## Results

| Recording | Buffers equal at one shift | Whole-recording SHA-256 (firmware aligned = browser) |
|---|---|---|
| `audio_check-qemu/`, 11 s, 331 frames | **546 of 546**, runs 1–3 (shifts 3, 2, 1) | `ae0746946ba795de223ba867769597927465c0222d7ee1cb949a961a4b470895` |
| `conformance/`, 7 s, 211 frames | **348 of 348**, runs 1–3 (shifts 1, 2, 2) | `96b04b184a5e5317b2e75126c446c0161ec11150c4fbafcc7b226d177b9c6f4d` |

The hashes differ from 2026-10-21 because the engine changed in between (16-bit and
interpolated samples, 64-bit voice positions, music and SFX buses, scheduled calls): the
firmware and the browser core changed together. PRG32-QT `99c4803` (`prg32qt-headless`) renders
the console check with the browser core's PCM hash (`2c8f76576c46434a`,
`tests/test_prg32qt_firmware_audio.py`).

The shift is where the recorder noticed the cartridge's start line on the serial console. It is
capture timing, not sound: at it, every buffer is equal. Since `79428bb` RUN CARTRIDGE opens a
cartridge picker, so the start comes one Enter later and the shift varies a little more (1 to 3
buffers instead of 0 or 1). `run2-comparison.json` and `run3-comparison.json` are the repeat runs;
`firmware.wav` and `firmware-serial.log` are from run 1. The firmware recording runs 10 buffers
longer than the browser's, so the shift can still pair every buffer.

## Checked by

`tests/test_audio_conformance.py::test_qemu_firmware_equals_the_browser_core_over_the_whole_recording`:
the WAV is intact, the browser core still renders the recorded browser side, the aligned
comparison gives the recorded result, and the three runs agree. The earlier recordings
(`../2026-10-21*`) are kept as history and checked only for being intact.

## How it was made

```bash
. $HOME/esp-idf/export.sh
# the firmware, once, from a clean clone of PRG32 at 79428bb (build_firmware in the tool)
python3 tools/qemu_audio_capture.py --firmware <clone>/build-qemu --sdk <clone> \
    --seconds 7 --out <dir> tests/fixtures/audio/conformance.prg32
python3 tools/qemu_audio_capture.py --firmware <clone>/build-qemu --sdk <clone> \
    --seconds 11 --out <dir> tests/fixtures/audio/hardware/audio_check-qemu.prg32
```
