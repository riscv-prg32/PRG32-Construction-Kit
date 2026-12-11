# Upstream proposals from the kit

The kit never changes the PRG32 SDK, PRG32-QT or the Cartridge Store. When kit work finds
something one of them should change, it is written here. If the kit could prove the change,
it is a patch, built and tested against a copy of that repository.

**Where the proposals stand (2026-12-10).** The Store repository is now riscv-prg32/PRG32-CartridgeStore; links below use its old name, which GitHub redirects. The kit follows PRG32 `main` `79428bb` (ABI 1.17) and
PRG32-QT `main` `8d1871c` (ABI 1.17, riscv-prg32/PRG32-QT#10 merged; `static/wasm/BUILD.json`).

| Proposal | Pull request | State |
|---|---|---|
| §1 PRG32-QT plays sound with the firmware's audio engine | [riscv-prg32/PRG32-QT#1](https://github.com/riscv-prg32/PRG32-QT/pull/1) | **merged** (`7683be1`, 2026-11-01) |
| §1.1 PRG32-QT builds against SDK `main` (`prg32-qt-sdk-main.patch`) | [riscv-prg32/PRG32-QT#2](https://github.com/riscv-prg32/PRG32-QT/pull/2) | **merged** (2026-11-05); PRG32-QT has followed the SDK since, and the kit's `wasm/audio/` is its `src/core/firmware_audio/` again |
| §2 PRG32 SDK retires the buzzer | [riscv-prg32/PRG32#61](https://github.com/riscv-prg32/PRG32/pull/61) (#45 closed without merging, 2026-11-03) | **merged** into `main` (`e763b3d`, 2026-12-10, ABI 1.18); PRG32-QT took it (#11, `main` `3b30c80`); the kit pins both and its patch is retired |
| §3 PRG32 SDK audio frame clock and fresh mixer | [riscv-prg32/PRG32#46](https://github.com/riscv-prg32/PRG32/pull/46) | the pull request was closed, but its commit is **in `main`** (`01663b7`), with later fixes by upstream (`1fa8474`) |
| §6.1 Cartridge Store shares the account username with the kit | [riscv-prg32/CartridgeStore#34](https://github.com/riscv-prg32/CartridgeStore/pull/34) | **merged** into `development` (`2d1e44c`, 2026-12-09); the kit pins it and its patch is retired |
| §6.3 Cartridge Store installs over USB on the ESP32-P4 DEV-KIT (`cartridge-store-usb-esp32p4.patch`) | [riscv-prg32/CartridgeStore#33](https://github.com/riscv-prg32/CartridgeStore/pull/33) | **merged** into `development` (`05988ea`); not yet in `main` |
| §6.4 Cartridge Store refuses a second set of files for a version, and expires API tokens | [riscv-prg32/CartridgeStore#35](https://github.com/riscv-prg32/CartridgeStore/pull/35) | **merged** into `development` (`75cc443`, 2026-12-10); the kit pins it and its patch is retired |

The kit keeps refusing the buzzer on its own side whatever the SDK does (ADR-0021,
`tests/test_no_buzzer.py`). The §1 and §3 patch files stay here unchanged: the evidence recorded
with them names them.

## 1. PRG32-QT: render sound with the PRG32 firmware's engine (patch)

**Merged** as riscv-prg32/PRG32-QT#1 (`7683be1`). What follows describes the patch as it was
proposed; the kit's `wasm/audio/` is now the same, file for file, as PRG32-QT's
`src/core/firmware_audio/` with §1.1 applied (`tests/test_prg32qt_firmware_audio.py`).

**Problem.** PRG32-QT mixes sound with its own floating-point renderer (`QtAudioEngine`). It
has no ADSR envelopes, so the desktop does not sound like the console and cannot be an audio
reference.

**Patch.** [`prg32-qt-firmware-audio.patch`](prg32-qt-firmware-audio.patch), against PRG32-QT
`b98a6aa`, compiles the SDK's `components/prg32_audio` unchanged into PRG32-QT. It uses the
same port as the kit's browser core: `src/core/firmware_audio/` is the kit's `wasm/audio/`.

- **On by default** (`PRG32QT_FIRMWARE_AUDIO=ON`). With no `PRG32_SDK_DIR`, CMake fetches
  the SDK at `PRG32_SDK_REVISION` (`1eff2e2`), sources only, so the SDK's ESP-IDF build is
  never configured. `-DPRG32QT_FIRMWARE_AUDIO=OFF` keeps the older mixer, documented as not
  an audio reference.
- It adds:
  - host-call hooks in `Runtime`;
  - `FirmwareAudio`, which drives the engine from the cartridge's audio calls;
  - in `prg32qt-headless`, `--audio-wav` and an `AUDIO … pcm_fnv1a=` line;
  - in the desktop app, the engine's PCM played through `QtAudioEngine` (resampled to the device).
- **The frame clock** (ADR-0021, §3): `FirmwareAudio::frameDone()` after every frame, run or
  stepped in the debugger. Audio calls take effect at their frame's start (N × 33 ms), so
  whole recordings equal the browser core's and the firmware's in QEMU: the console check
  over 331 frames and the conformance cartridge over 211 frames have the same SHA-256 in all
  three (`a035b9ed…`, `a5af4874…`).
- **Output device test.** `prg32qt_audio_device_check` (a CTest test, skipped without an
  output device) runs a cartridge in real time and plays it through the default output
  device. It checks the device processed the time, and that the frames the device pulled are
  exactly the engine's samples.

**Proof:**

| Check | Result |
|---|---|
| Clean PRG32-QT `b98a6aa` with the patch, default options (SDK fetched from GitHub at `1eff2e2`), 2026-11-01, macOS, Homebrew Qt 6.11.2 | builds with no warnings |
| PRG32-QT's CTest suite (default options, desktop app included) | 5/5, including the device test |
| Same, `-DPRG32QT_FIRMWARE_AUDIO=OFF` | 4/4 (no device test) |
| Device test on macOS 26.6.2, Qt 6.11.2, *LG UltraFine Display Audio* (2026-10-21, on `f6d80ad`) | Bach 2.68 s and the console check 3.67 s processed; the device's frames equal the engine's samples (`docs/evidence/prg32qt-audio/2026-10-21/`) |
| `tests/test_prg32qt_firmware_audio.py` (kit, in CI; rerun on `b98a6aa` + the SDK at `1eff2e2`) | the patch applies; the default build of `prg32qt-headless` gives the browser core's hashes for the conformance fixture and the console check; old buzzer cartridges are silent and counted |

The device test proves what the device takes, not what a listener hears.

```bash
cd PRG32-QT && git apply ../PRG32-Construction-Kit/docs/upstream/prg32-qt-firmware-audio.patch
cmake -S . -B build && cmake --build build && (cd build && ctest)
```

### 1.1 PRG32-QT: build against SDK `main` (patch)

**Problem.** PRG32-QT `7683be1` fetches the SDK at `679dfb5`. With SDK `main` (`1fa8474`) its
firmware audio build stops: the engine's `audio.c` now includes `esp_log.h` and creates a binary
semaphore (`xSemaphoreCreateBinary`), and the port's shim has neither.

**Patch** (riscv-prg32/PRG32-QT#2, open, with a `docs/TESTING.md` entry as well). [`prg32-qt-sdk-main.patch`](prg32-qt-sdk-main.patch), against PRG32-QT `7683be1`:
`src/core/firmware_audio/shim/esp_log.h` (the four log macros, doing nothing), one line in
`shim/freertos/semphr.h`, and `PRG32_SDK_REVISION` moved to `1fa8474`.

| Check (2026-11-04, macOS, clean clones) | Result |
|---|---|
| PRG32-QT `7683be1`, unpatched, `-DPRG32_SDK_DIR=` SDK `1fa8474` | does not build (`'esp_log.h' file not found`) |
| Same with the patch, `prg32qt-headless` and the core library | builds, no warnings |
| PRG32-QT's CTest suite (`-DPRG32QT_BUILD_APP=OFF`) | 4/4 |
| Conformance cartridge, 170 frames | `pcm_fnv1a=2e6c5af207d3d5f2`, the browser core's |
| `tests/test_prg32qt_firmware_audio.py` (kit) | 5 passed: the kit's port equals PRG32-QT's with the patch; conformance, console check and old buzzer cartridges as the browser core |

## 2. PRG32 SDK: retire the buzzer from the portable ABI (merged)

**Merged 2026-12-10** as riscv-prg32/PRG32#61 (`e763b3d`, ABI 1.18, hash `0x09996dc8`), with upstream
review changes (`b9fea29`: an agent rule that an ABI entry leaves the API only by being retired, and
doc notes). PRG32-QT took the new hash in riscv-prg32/PRG32-QT#11, in its `main` since #13 (`3b30c80`,
2026-12-11). On 2026-12-11 the kit moved to PRG32 `main` `b5a0cfe` and PRG32-QT `main` `3b30c80`: the
browser core is rebuilt from them, `project_format.SDK_ABI` is 1.18 (1.17's hash compatible), the
language index and the debug fixtures are regenerated, and `tests/test_upstream_sdk_patches.py` checks
the pinned SDK itself. The audio fixtures are not rebuilt: they are older-ABI cartridges the firmware
still runs, and the QEMU evidence records them by hash; `legacy_buzzer.prg32` could not be rebuilt
anyway, since 1.18 no longer declares the calls. The patch file is removed; what follows describes it
as proposed.

**Re-proposed 2026-12-09 as [riscv-prg32/PRG32#61](https://github.com/riscv-prg32/PRG32/pull/61).** riscv-prg32/PRG32#45 (ABI 1.7, later 1.9) was closed without merging
on 2026-11-03, with no review comments. Upstream has since added ABI minors 1.9 to 1.17, so the
patch was rebased onto PRG32 `main` `79428bb` as **ABI 1.18**:
`prg32-sdk-retire-buzzer.patch` (removed after the merge) implemented this policy:

- **ABI 1.18.** Entries 5, 7 and 8 (`prg32_buzzer_tone`, `_play_notes`, `_sample_u8`) are
  marked `"retired"` (`"since": "1.18"`) in `prg32_abi.json`. They keep their slot, so the other
  179 entries never move, and point at one silent stub, `prg32_abi_retired_silent`, which returns 0.
  They have no import name (`IMPORT_NAMES` holds `None`), and the generator writes
  `PRG32_ABI_FN_RETIRED_n`. `abi_gen.py` and its users understand retired slots. The new hash
  is `0x09996dc8`.
- **Old cartridges.** The 1.17 hash (`0xfe1f7da3`) joins `compatible_hashes`, so every cartridge
  that loads today still loads, and its buzzer calls do nothing. No call is reinterpreted as a
  synthesizer call. The SDK's prefix tests recompute every compatible hash from the table with
  the retired marks removed.
- **New source.** `prg32.h` no longer declares the calls or `prg32_note_t`. C calling them
  fails to compile, and assembly calling them fails to link (the portable stubs have no
  symbol). The firmware keeps its own PWM driver for boards with a buzzer pin, in a private
  header (`components/prg32/prg32_buzzer.h`), for the setup menu and the splash.
- **Examples and docs.** 4 C games, 13 assembly files and `devicedemo` play
  `prg32_audio_note` or `prg32_audio_notes`, with the nearest MIDI note in a comment. The
  sound lab, the tutorial, the framework manual and the audio pages say what to use instead;
  `docs/software/abi.md` describes minor 18.
- **The converter** (new in this rebase): `tools/prg32_audio_convert.py` writes a MIDI melody as
  `prg32_midi_note_t` for `prg32_audio_notes`, in C and in assembly with the same layout
  (before, it wrote a `prg32_note_t` melody, which no longer compiled).

**Proof (2026-12-09, macOS, Python 3.15, clean clone of `79428bb`):**

| Check | Result |
|---|---|
| The SDK's own tests, unpatched | 690 passed; 9 failed and 1 error, all needing this Mac's missing `pyserial` (7) or a host linker set-up (3) |
| The same, patched | 694 passed; the same 9 failed and 1 error |
| `python3 -m prg32 abi check` | generated files match |
| Golden vectors (`tests/golden/golden.py --update`) | only `cart_storage.txt` changes: the ABI hash in one message and in the stored cartridges' headers |
| The 18 changed example and cartridge sources, built with the RISC-V toolchain (`--portable`) | 18 built, each with hash `0x09996dc8` |
| A C file calling `prg32_buzzer_tone` | does not compile (implicit declaration) |
| The same call in assembly | does not link (`undefined reference`) |
| The converter's melody, C and assembly | the C builds as a cartridge playing it; both give the same bytes |
| ESP32-C6 firmware | not built here (no ESP-IDF on this Mac); the SDK's CI builds it (`esp-idf-build`) |

`tests/test_upstream_sdk_patches.py` (in CI) applied the patch to a copy of the pinned SDK and
repeated the ABI, header and example checks; since the merge it runs them on the pinned SDK itself.

**When it lands upstream** (done 2026-12-11, except step 4 for the audio fixtures, see above):

1. PRG32-QT must accept the 1.18 hash `0x09996dc8` (`src/core/Runtime.h`, `CurrentAbiHash`, with
   `0xfe1f7da3` moved to `CompatibleAbiHashes`), and the kit's browser core rebuilt from it.
   Until then a 1.18 cartridge is refused there as an incompatible ABI.
2. Set `project_format.SDK_ABI` to 1.18 and `0x09996dc8`, and add `0xfe1f7da3` to
   `SDK_COMPATIBLE_ABI_HASHES`.
3. Run `tools/build_language_index.py`.
4. Rebuild the fixtures (`build_audio_fixtures.py`, `build_debug_fixtures.py`,
   `build_hardware_audio_check.py`): new cartridges carry the 1.18 hash.
5. Move `static/wasm/BUILD.json` `audio.revision` to the new SDK commit.

**The first proposal (2026-11, ABI 1.9 on `1eff2e2`).** Checked in clean clones of `1eff2e2` (2026-11-01, macOS):

| Check | Result |
|---|---|
| The SDK's own tests (with `pyserial`), 2 new tests (retired slots, no public buzzer, stub offsets) | 191 passed, 3 skipped (189 before) |
| `python3 -m prg32 abi check` | generated files match |
| The 18 changed example and cartridge sources, built with the RISC-V toolchain (`--portable`) | 18 built, each with hash `0xa9f89cec` |
| A C file calling `prg32_buzzer_tone` | does not compile (implicit declaration) |
| The same call in assembly | does not link (`undefined reference`) |
| QEMU firmware with both patches, the kit's 1.6 `legacy_buzzer.prg32` | loads; 3 s of exact silence, equal to the browser core |
| Same firmware, a cartridge built with the unpatched SDK (1.8) calling all three buzzer calls, then a note | loads; the buzzer calls do nothing; 150 of 150 buffers equal to the browser core |
| ESP32-C6 firmware with both patches (`pcb1` profile) | builds; no warnings from PRG32's sources |

QEMU evidence: `docs/evidence/qemu-audio/2026-11-03-rebased/`.

**How the kit's tests reach the Store.** The Store tests (`test_store_contract.py`,
`test_store_live.py`, `test_sso_with_cartridge_store.py`, `tools/run_live_suites.py`) take it
from [`tools/pinned_store.py`](../../tools/pinned_store.py): `PRG32_CARTRIDGE_STORE_SOURCE` when it
is set (CI's own pin), else the Store next to the kit when it has the contract
(`tests/test_shared_identity.py`), else a clean clone of it at the pinned `2d1e44c` in
`build/pinned-store/2d1e44c8e707`, fetched from the Store's `origin` if the checkout does not
have that commit yet. The Store next to the kit is only read, never changed.


## 3. PRG32 SDK: the audio frame clock in QEMU, and a fresh mixer per cartridge (patch)

**In `main`** since `01663b7` (the commit of riscv-prg32/PRG32#46), followed by upstream's own
fixes in `1fa8474`: the audio task waits for the old task's exit without a time limit, runs at
`tskIDLE_PRIORITY + 6`, and stops waiting for the QEMU audio player after 500 ms without one. The
kit's browser core is built from that engine. The text below describes the patch as proposed.

[`prg32-sdk-audio-clock-and-reset.patch`](prg32-sdk-audio-clock-and-reset.patch), against
PRG32 SDK `1eff2e2`, changes `components/prg32_audio` and `main/main.c`:

- **One scheduling boundary (QEMU path only).** While a cartridge runs, its frames drive
  the audio. Frame N (from 0, run together with init) starts at N × 33 ms, and every audio
  call made by init or by that frame takes effect at its start. After each frame
  (`prg32_audio_cartridge_frame(33)`, in `main.c`) the audio task renders the whole 20 ms
  buffers up to the next frame's start and the cartridge waits for them. The waits inside
  `prg32_audio_notes` are rendered the same way. A sound started in frame N sounds from
  buffer ⌊N × 33 / 20⌋ on every run. The kit's browser core and PRG32-QT (§1) follow the
  same rule (ADR-0021). The rule is declared in a new header,
  `prg32_audio_frame_clock.h`.
- **Outside a cartridge** (setup menu, QEMU path), the engine advances by the audio it
  renders, 20 ms per buffer, on the emulated clock (`vTaskDelayUntil`).
- **On the console nothing changes.** The I2S DMA paces the audio task there, and the
  three `prg32_audio_cartridge_*` calls do nothing.
- **Cartridge start** (`prg32_audio_load_block`, `prg32_audio_clear_assets`) stops the voices
  and the tracker, and sets channel volumes to 255 and pans to centre. Without this, sounds
  played before a cartridge, such as the setup menu's, change how loud its soundtrack notes
  are on the console.

Result in QEMU (`-icount shift=3,sleep=off`): **the whole recordings equal the browser core's,
sample for sample, in every run.** Three runs of each, with the same aligned SHA-256:

| Recording | Before the patch | First version of the patch | Now |
|---|---|---|---|
| Console check, 11 s | 120 of 540 chunks | 531 of 546 (two phases) | **546 of 546** |
| Conformance, 7 s | 117 of 348 | 279 of 348 | **348 of 348** |

Evidence: `docs/evidence/qemu-audio/2026-10-21-frame-clock/`, recorded at `679dfb5` with the
patch kept beside it (`tests/test_audio_conformance.py` checks that today's patch changes exactly
the same lines). Rerun on `1eff2e2` with the rebased patch (`docs/evidence/qemu-audio/2026-11-03-rebased/`):
the console check gives 546 of 546 buffers and the conformance cartridge, with §2 as well, 348 of
348, with the same SHA-256 as above; the SDK's own tests pass (189; 191 with §2). On 2026-10-21 the
patched SDK's own tests passed (87; 89 together with §2), the firmware builds for the ESP32-C6 console with no warnings, and the kit's browser core built from the
patched audio sources gives the recorded hashes (`2e6c5af207d3d5f2`, `a3d2c6520ba8aea2`).

The background, before the patch:

On the QEMU path (`PRG32_QEMU_AUDIO_REDIRECT`), `audio_task` advances the tracker and envelopes
by the emulated clock (`esp_timer`), about 28 ms per loop. Each loop still sends exactly 20 ms
of samples and then waits for an acknowledgement. Events therefore land in earlier chunks than
on the console (`docs/evidence/qemu-audio/`). Advancing by the samples rendered (20 ms per
chunk) on that path would make QEMU sound like the console.

## 4. PRG32 SDK: QEMU audio set-up and headless runs

- The QEMU profile sets the I2S pins to −1. `detect_audio_output` then refuses to start audio,
  although QEMU sends the sound over UART1. The kit's overlay
  (`tests/fixtures/audio/sdkconfig.qemu-stereo`) works around it.
- The `esp_lcd_qemu_rgb` panel only finishes a frame when QEMU draws its display. With
  `-display none` the firmware hangs in `rgb_qemu_draw_bitmap`; SDL's dummy video driver works.
- QEMU boots into the setup menu even with one cartridge; RUN CARTRIDGE has to be chosen.

## 5. PRG32 SDK: smaller audio findings

- `tools/midi2prg32audio.py` writes the MIDI meaning of `delta` (wait before the event). The
  firmware's tracker waits after it (contract `tracker.delta`), so converted songs play one
  gap early.
- `audio_config.h` falls back to 6 voices when `CONFIG_PRG32_AUDIO_MAX_VOICES` is missing; the
  profiles say 8.
- The shipped profiles are mono. The stereo check (`docs/hardware_audio_check.md`) needs
  `CONFIG_PRG32_AUDIO_MODE_STEREO=y`.

## 6. Cartridge Store

### 6.1 Shared identity with the kit (merged)

**Merged** as riscv-prg32/CartridgeStore#34 (`2d1e44c`, 2026-12-09, into `development`). The kit
pins that commit (`contracts/prg32-store-contract-1.json`, `store_reference.checked_against`;
CI's Store job checks it out), and its Store suite passes against it **unpatched**: 96 passed
(2026-12-10, macOS, Python 3.15, a fresh clone). The patch file is removed; what follows
describes it as it was proposed.

**Problem.** From `4a3138b` (GDPR remediation) the Store's `/api/me` returned its new public
handle (`player-…`) as `username`. The kit documents one shared username, so a kit user
signed in to the Store saw another name. The same commit also redirected `/api/me` and
every other `/api/` call to the privacy-notice page until it was acknowledged, and answered
an unsigned `POST /api/…` with a CSRF `400` instead of `401`. Authentication itself was
never weakened.

**Chosen model (2026-10-22, raffmont): shared username, private handle.**

- The **account username** is the sign-in name both services share. It is private: the
  Store returns it only to its owner (`/api/me`), and the kit as today.
- The Store's **public handle** is the only name other people see (catalog, scores,
  reviews, multiplayer). It is pseudonymous and is never made from the username or email
  for an account that arrives over SSO.
- **Same email = same person.** Accounts are matched by email over SSO, never by username
  or handle. If the Store already has another account with the kit's username, the kit's
  account gets its own Store account named by its email; the two are never joined.
- The SSO protocol (`sso_protocol.py`, ABI unchanged) and its tickets, issuer/subject
  identities, roles and scopes are unchanged.

**Patch** (`cartridge-store-shared-identity.patch`, removed after the merge), against CartridgeStore `development` `05988ea` (`git am`; first made against `4a3138b`, rebased on
2026-12-09 with one conflict: upstream's new multiplayer error code kept, the error's `user` is
`public_dict()` so it carries no email):

- `Principal.as_dict()` (`/api/me`) gives `username` = the account username and
  `public_handle` beside it (`name` stays the handle); `public_dict()` is what other people
  see, and multiplayer errors use it (they no longer carry the email);
- SSO sign-in shows the Store's privacy notice once per notice version, as a local sign-in
  does (before, every SSO sign-in asked again);
- while the notice is pending, `/api/me` answers with `"privacy_notice_pending": true` and
  other `/api/` routes answer `403 privacy_notice_required` in JSON, not an HTML redirect;
- an `/api/` `POST` with no signed-in session and no Bearer token gets `401`; a signed-in
  browser still needs its CSRF token;
- the Store's `tests/test_privacy.py` reads the handle from `public_handle`; the new
  `tests/test_shared_identity.py` covers the contract, a username collision, a rename onto a
  taken username, a handle equal to another username, migration of pre-handle accounts, the
  notice gate and the CSRF order. Its `docs/api.md` and `docs/gdpr.md` describe the model.

**Kit side** (this repository): `tests/test_sso_with_cartridge_store.py` adds the contract
and the collision test; `tests/test_store_live.py` and `tests/test_sso_live.py` sign in on
the Store's forms as a browser does (the CSRF token from `<meta name="csrf-token">`, then
the notice acknowledged once). They pass against both Store revisions.

**Proof (2026-10-22, macOS, Python 3.12.10):**

| Store revision | Store's own tests | Kit cross-repository suite* |
|---|---|---|
| `820f74b` (the kit's CI pin, `contracts/prg32-store-contract-1.json`) | n/a | 89 passed |
| `4a3138b` (Store `main`), unpatched | 81 passed† | 6 failed, 83 passed |
| `4a3138b` + this patch | 91 passed | 89 passed |

\* `PRG32_CARTRIDGE_STORE_SOURCE=<clone> PRG32_LIVE_STORE=local PRG32_REQUIRE_STORE=1 python3 -m pytest -q
tests/test_store_contract.py tests/test_store_live.py tests/test_sso_with_cartridge_store.py
tests/test_sso.py tests/test_sso_live.py tests/test_publish_authorization.py`, each Store a
fresh clone of the canonical repository. † Without the new `test_shared_identity.py`.

The unpatched failures are the username (3 tests), the notice redirect of `/api/me`, the
CSRF `400` on the SSO live test's role change, and the unsigned upload getting `400`.

**Rerun after the rebase (2026-12-09, macOS, Python 3.15), fresh clones of the canonical Store:**

| Store revision | Store's own tests | Kit cross-repository suite‡ |
|---|---|---|
| `development` `05988ea`, unpatched | n/a | 6 failed, 90 passed |
| `05988ea` + this patch | 150 passed, 1 skipped | 96 passed |

‡ The suite above plus `tests/test_usb_deploy.py`. Unpatched, the same six fail as before: the
shared username and the never-joined collision (`test_sso_with_cartridge_store.py`, 3), both
directions of single sign-on and the unsigned upload (`test_sso_live.py`, 3).

**After the merge (2026-12-10):** `store_reference.checked_against` moved from `820f74b` to
`2d1e44c`; `tools/build_contract_fixtures.py` gives the same fixtures; the contract's two known
Store gaps (a duplicate pending id/version is accepted, API tokens never expire) still hold
there, proven by `tests/test_store_live.py`.

### 6.2 Other records

- API tokens had no expiry, and the Store accepted the same cartridge id and version twice,
  up to `2d1e44c`; both are closed since §6.4 (`75cc443`). The kit keeps refusing tokens
  older than `PRG32_STORE_TOKEN_MAX_DAYS` and sending one bundle per id and version.
- `POST /api/publish/bundle` asks only for a signed-in user, not the publisher role, and the
  submission does not record who sent it. The kit's publisher check is what stops a student;
  `tests/test_sso_live.py::test_store_bundle_upload_checks_sign_in_only` fails when the Store
  changes this, so the record can be updated.

### 6.3 USB install on the ESP32-P4 DEV-KIT (patch)

**Problem.** `static/js/prg32_usb_protocol.js`, which the kit and the Store share byte for byte,
offered only the ESP32-C6's USB Serial/JTAG (`303a:1001`) in the port chooser. The ESP32-P4
DEV-KIT speaks `prg32-io-1.0` on UART0 through its WCH CH343 bridge (`1a86:55d3`; PRG32
`docs/hardware/profiles/p4devkit1.md`), so it could not be chosen, although the same portable
cartridges run on it.

**Patch.** [`cartridge-store-usb-esp32p4.patch`](cartridge-store-usb-esp32p4.patch), against
CartridgeStore `development` `3e7d411` (`git am`): the kit's new copy of the file (both ports in
`USB_FILTERS`, the modem-line rule noted for the CH343 too) and the Store's two USB tests expecting
both ports. The kit's `tests/test_usb_deploy.py::test_the_protocol_module_is_the_shared_store_copy`
fails against a Store checkout without it.

**Proof (2026-12-08, macOS, Python 3.15):** a clean clone of CartridgeStore `3e7d411` with the
patch: `tests/test_usb_install.py` and `tests/test_usb_install_browser.py` (real Chromium,
`PRG32_REQUIRE_BROWSER=1`) 11 passed; the whole suite 146 passed. Not tried on a board.

### 6.4 One set of files per version, and API tokens that expire (merged)

**Merged** as [riscv-prg32/CartridgeStore#35](https://github.com/riscv-prg32/CartridgeStore/pull/35)
(`75cc443`, 2026-12-10), with one upstream follow-up (`c4f006b`: an invalid lifetime answers a fixed
message). The kit pins `75cc443`, the contract records the new behaviour (`store_refuses_duplicate`,
the token lifetime, no `"proposed"` marks, `store_rule` in place of the two gap notes), and the
kit's Store suite passes against it unpatched: 102 passed (2026-12-10). The patch file is
removed; what follows describes it as proposed. The Store repository is now
**riscv-prg32/PRG32-CartridgeStore**; the contract and CI's checkout use that name.

**Problem** (contract `versioning.known_store_gap` and `tokens.known_store_gap`, still true in
`2d1e44c`): the Store accepts a second pending submission with the same id and version, and
approving it replaces that version's published files; its API tokens never expire.

**Patch** (`cartridge-store-versions-and-tokens.patch`, removed after the merge), against CartridgeStore `development` `2d1e44c` (`git am`), does what the contract's two
`store_proposal` entries ask:

- **Versions.** A submission records a digest of what was uploaded (each architecture's
  cartridge file, which carries the metadata, and the preview; repacking the zip does not
  change it). For an id and version already published or pending, the same files answer `200`
  with `"duplicate": true` and the earlier submission (nothing stored); other files answer `409`
  with `"code": "duplicate_version"`. Rejected submissions do not count; a version published
  without a submission takes no upload; an editor cannot verify a pending duplicate of a
  published version.
- **Tokens.** `POST /auth/tokens` takes `expires_in_days` (1 to 365, default 180); the answer
  and `GET /auth/tokens` give `expires_at`. An expired token gets `401`, `"code":
  "token_expired"`, `API token has expired` (the text the kit's contract rule matches). Tokens
  made before the upgrade get 180 days from it.
- 14 Store tests (`tests/test_versions_and_token_expiry.py`) and `docs/api.md`.

**Kit side.** `tests/test_store_live.py` probes the duplicate rule with a bundle the Store sees
as different (another title) and reads the token expiry the contract records, so both tests
pass against the pinned Store and flag the change against a patched one.

**Proof (2026-12-10, macOS, Python 3.15, fresh clones of the canonical Store):**

| Store | Store's own tests | Kit's Store suite* |
|---|---|---|
| `2d1e44c` (the pin), contract as committed | 150 passed, 1 skipped | 96 passed |
| `2d1e44c` + this patch, contract as committed | 164 passed, 1 skipped | 94 passed, 2 failed: the duplicate and token tests saying the Store changed |
| `2d1e44c` + this patch, contract after the merge† | — | 96 passed |

\* `tests/test_store_contract.py`, `test_store_live.py`, `test_sso_with_cartridge_store.py`,
`test_sso_live.py`, `test_sso.py`, `test_publish_authorization.py`, `test_usb_deploy.py` with
`PRG32_REQUIRE_STORE=1 PRG32_LIVE_STORE=local`. † `versioning.duplicate_identity_version`
`store_refuses_duplicate` and `tokens.expiry` set to the new lifetime.

**When it lands upstream:** pin the merged commit (`store_reference.checked_against`), set
`versioning.duplicate_identity_version` to `store_refuses_duplicate` and `tokens.expiry` to the
lifetime, drop the two `known_store_gap` notes and the `"proposed"` marks on the
`token_expired` and `duplicate_version` error rules, regenerate `tests/fixtures/contract/`,
and run the suite above. The kit's own token age limit and one-bundle-per-version rule stay.

