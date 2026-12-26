# Firmware: put a new PRG32 firmware on a board

The **Firmware** page (`/firmware`, linked from the USB card on the Deploy page) writes a
published PRG32 firmware release to an ESP32-C6 board, or to an ESP32-P4 DEV-KIT, over USB, from
Chrome or Edge. It is the browser version of the PRG32 SDK's `tools/prg32_flash_release.py`, and
it reads the same release formats, described in the SDK's
[`docs/usage/firmware_releases.md`](https://github.com/riscv-prg32/PRG32/blob/main/docs/usage/firmware_releases.md):
`prg32-firmware-release-1.1` (`prg32-firmware-1.1.json`, every chip, since PRG32 `v1.9.0`),
read first, and `prg32-firmware-release-1.0` (`prg32-firmware.json`, the ESP32-C6 only, the
only manifest of earlier releases).
The PRG32 Cartridge Store is meant to offer the same flashing; the SDK's
`docs/software/web_usb_deployment.md` records the state of each.

Flashing a release writes only three parts: the bootloader (at `0x0` on the ESP32-C6, `0x2000`
on the ESP32-P4), the partition table (`0x8000`) and the application (`0x10000`). **Wi-Fi
settings, joystick calibration, the cartridge slots (eight; 32 on the
ESP32-P4), scores and saves stay on the board**,
unless you ask for a full erase.

## For teachers and students

1. Plug the cable into the board's connector labelled **USB** (not **UART**); on the ESP32-P4
   DEV-KIT, into its **USB-UART** connector (the other USB port is for gamepads). Close the
   Deploy page and any serial monitor: only one program can use the board.
2. Open **Firmware**. Choose a **release**: the newest is first, with the cartridge ABI it runs
   (for example ABI 1.22). Cartridges built for another ABI may stop running after the update.
3. Choose the **pin profile** that matches how your board is wired; each shows its chip and a
   description (the names are [below](#pin-profile-names)). None is chosen for you. If you are not
   sure, ask your teacher: the wrong profile does not damage the board, but its buttons and
   screen will not work.
4. Press **Download and check**. Each part is downloaded from the kit and checked against the
   SHA-256 in the release's manifest. The table shows each part, its address and its size.
5. Press **Connect and flash**, pick the PRG32 in the browser's list, and wait. The list shows
   only the profile's USB device: the own USB port of an ESP32-C6 or an Olimex ESP32-P4-PC, or the
   DEV-KIT's WCH CH343 USB-UART bridge. The page starts the chip's bootloader, checks that the chip is the profile's,
   writes the three parts, restarts the board and asks it for its version: **Done. The PRG32 now
   runs firmware v1.9.0.**

| You see | What to do |
| --- | --- |
| a red box under the profile (`pcb1`, `prg32_pcb1_…`) | read it. `pcb1` uses GPIO13, which is USB D+: after it boots, the USB connector stops answering. Never flash it on a breadboard. Tick the box only if the board is a `pcb1` board |
| a blue **Note** under the profile (ESP32-P4 boards) | read it; it needs no tick. Its `--port` and `--erase-all` are the SDK flasher's words: here the browser's list is the port, and **Full erase** is the erase. A DEV-KIT that ran other firmware before needs one full erase |
| This board is a …, not an ESP32-P4 (or ESP32-C6) | the board and the profile are for different chips; nothing was written. Choose the board's profile |
| The USB port is busy | close the Deploy page, serial monitors (idf.py, PlatformIO, Arduino) and the PRG32 command line |
| The ESP32-C6 (or ESP32-P4) bootloader did not answer | hold **BOOT**, press and release **RESET**, release **BOOT**, then try again |
| Written. Press RESET once on the board | the chip can stay in its bootloader after the automatic restart: press **RESET**, then **Read the firmware version** |
| … does not match the SHA-256 … | the file changed on the way; nothing was written. Press **Download and check** again |

**Read the firmware version** asks a board for its version and cartridge format without writing
anything (firmware from October 2026 or newer answers). The cartridge format (1.1 on `v1.9.0`) is
the layout of a cartridge file; it is not the ABI the release list shows (1.17), so the two numbers
differ.

**Full erase** (tick it, then confirm) erases the whole flash before writing. It **deletes the
Wi-Fi settings, the joystick calibration, all cartridges and the scores**. Use it only
when a board does not start any more.

### Pin profile names

Releases since `v1.9.2` name a profile by its **profile ID**: brand, carrier, board, video and audio,
joined by underscores (PRG32 `docs/usage/profiles.md`). Older releases use the short name.

| Your board | Profile ID (since `v1.9.2`) | Short name (up to `v1.9.1`) |
| --- | --- | --- |
| first breadboard | `prg32_breadboard1_esp32c6devkit_ili9341_max98357a` | `breadboard1` |
| second breadboard | `prg32_breadboard2_esp32c6devkit_ili9341_max98357a` | `breadboard2` |
| PRG32 PCB 0.1 | `prg32_pcb1_esp32c6devkit_ili9341_max98357a` | `pcb1` |
| PRG32-pad | `prg32_pad_esp32c6devkit_ili9341_max98357a` | `prg32-pad` |
| Waveshare ESP32-P4 DEV-KIT, ILI9341 display | `waveshare_none_esp32p4devkit_ili9341_es8311` | `p4devkit1` |
| Olimex ESP32-P4-PC (HDMI; its USB-C connector) | `olimex_none_esp32p4pc_lt8912b_es8311` | - |

## How it works

- The kit's server lists the releases of `riscv-prg32/PRG32` from the GitHub API, keeps only
  those with a manifest, and fetches the manifest (`prg32-firmware-1.1.json` when the release has
  one, else `prg32-firmware.json`) and the parts for the browser.
  GitHub's download servers do not let pages on other sites read release files (no CORS), so
  the browser never contacts GitHub: it reads everything from the kit.
- The server checks every manifest (format; each profile's chip, `esp32c6` or `esp32p4`, a
  profile for another chip being left out; each part's place and SHA-256) and every part (size
  and SHA-256) before keeping it in its cache and before serving it. A part must start at its
  own address and end before the next region, so it can never reach NVS (`0x9000`) or the
  cartridge slots (`0x210000`). It hands the page one shape for both formats: every profile with
  its `chip` and `flash`.
- The browser checks the size and SHA-256 again before writing (`static/js/prg32_firmware.js`).
- The board is written by Espressif's [esptool-js](https://github.com/espressif/esptool-js)
  0.7.0, served by the kit (`static/vendor/esptool-js/`, `tools/vendor_assets.py`), never from
  a CDN. esptool-js uses its own reset sequence to reach the ROM bootloader (the ESP32-C6 USB
  Serial/JTAG port, or the DTR/RTS auto-reset behind the DEV-KIT's USB-UART bridge); the page
  never changes the DTR and RTS lines itself. To restart the board after writing, it gives
  esptool-js a whole reset pulse (`custom_reset` `D0|R1|W200|R0`: EN held low for 200 ms, the boot
  strap released): esptool-js 0.7.0's `hard_reset` only releases RTS, which left the DEV-KIT in
  the flasher until someone pressed RESET. esptool-js picks the flasher stub for the chip's
  revision: the DEV-KIT's ESP32-P4 v1.x uses its `esp32p4-rev1` stub. The chip it reports must
  be the profile's (`CHIPS` and `chipMatches` in `static/js/prg32_firmware.js`), or nothing is
  written. Each part goes to
  its own address with `writeFlash`; nothing is erased, unless the full erase was confirmed.
  The flash settings are left as the release's bootloader has them (`keep`), so the bytes
  written are exactly the bytes whose SHA-256 was checked and each profile keeps its own flash
  settings (4 MB on the ESP32-C6, 16 MB on the ESP32-P4): esptool-js 0.7.0 would otherwise
  write the wrong flash-frequency value into an ESP32-C6 bootloader header.
- Before flashing, a port the page still holds is closed. After flashing, the page waits for
  the board to restart and sends one `prg32-io-1.0` HELLO (`static/js/prg32_usb_protocol.js`,
  the same client as the Deploy page) to read the new version.

The page is `templates/firmware.html` with `static/js/firmware_flash.js`; the server is
`prg32_construction_kit/firmware.py`. Its routes are in [api.md](api.md#firmware-releases).
Every signed-in user can open the page; it is not part of the guest workspace.

## For administrators

The kit contacts GitHub only when someone opens the Firmware page, and only these addresses:
`api.github.com` (the release list) and `github.com` release downloads (which redirect to
GitHub's download servers). No personal data is sent: only the kit's own address and its name
as the user agent. Set these in the server's environment (they are on the Settings page's
**Server only** tab, read-only):

| Variable | Default | Meaning |
| --- | --- | --- |
| `PRG32_FIRMWARE_REPO` | `riscv-prg32/PRG32` | The GitHub repository whose releases are offered. |
| `GITHUB_TOKEN` or `PRG32_FIRMWARE_GITHUB_TOKEN` | unset | A GitHub token (no scopes needed for a public repository). GitHub allows 60 requests per hour without one, for the whole school if it shares one address. Sent to `api.github.com` only, never to downloads. |
| `PRG32_FIRMWARE_MIRROR` | unset | Releases kept by the school, for a classroom without internet: a folder, or the address of one `prg32-firmware-1.1.json` or `prg32-firmware.json`; several separated by commas. With a mirror, GitHub is never contacted. |
| `PRG32_FIRMWARE_CACHE` | `$PRG32_KIT_DATA/firmware-cache` | Where downloaded releases are kept. |
| `PRG32_FIRMWARE_CACHE_MB` | `64` | The cache's size limit (at least 8). The least recently used releases are removed first. |
| `PRG32_FIRMWARE_TIMEOUT` | `30` | Seconds for each request to GitHub or a mirror. |
| `PRG32_FIRMWARE_LIST_SECONDS` | `600` | How long the release list is kept before GitHub is asked again. When GitHub cannot be reached, the last list is shown, marked as such. |

GitHub's certificate is checked with the certificates named by `SSL_CERT_FILE` or
`SSL_CERT_DIR` when the server sets them (a school proxy with its own certificate authority),
otherwise with the `certifi` bundle installed with the kit's packages.

A mirror folder holds one sub-folder per release, each with the release's manifest
(`prg32-firmware-1.1.json`, which the kit reads first, and/or `prg32-firmware.json`) and its
`.bin` files exactly as GitHub publishes them (the folder itself may also be one release):

```text
/srv/prg32-firmware/
  v1.9.0/prg32-firmware-1.1.json
  v1.9.0/prg32-firmware-v1.9.0-esp32p4-p4devkit1-bootloader.bin
  ...
  v1.8.0/prg32-firmware.json
  v1.8.0/prg32-firmware-v1.8.0-esp32c6-breadboard1-bootloader.bin
  ...
```

A computer with internet can fill it with the SDK's flasher, which keeps the files of a release
in its cache:

```bash
python3 prg32_flash_release.py --release v1.8.0 --profile breadboard1 --download-only
```

The files land in `~/.prg32/firmware-cache/v1.8.0/`; copy them with the release's manifest
(from the GitHub release page).

## What is checked

`tests/test_firmware.py` (server, against a pretend GitHub on the loopback address:
`tests/fake_firmware.py`), `tests/js/firmware.test.mjs` (the browser rules under Node) and
`tests/test_firmware_browser.py` (the page in Chromium, with a pretend PRG32 behind Web Serial
and a pretend esptool-js that records what would be written). They cover: only releases with a
manifest, newest first, with their ABI; the token sent to the API only; the cache and its size
limit; timeouts and GitHub's request limit; refused formats, chips, and parts outside their
place; SHA-256 mismatches on the server and in the browser; the pcb1 warning and the full erase
needing a confirmation; each part written at its own address with no erase; a bootloader that
does not answer; and the HELLO after flashing. For format 1.1: the 1.1 manifest read before the
1.0 one, a profile for an unknown chip left out, the ESP32-P4 bootloader only at `0x2000`, the
ESP32-P4 note shown without a confirmation, the port chooser offering the CH343 (`1a86:55d3`) for
`p4devkit1` and the USB Serial/JTAG (`303a:1001`) for an ESP32-C6 profile, and an ESP32-C6 board
refused for the ESP32-P4 profile.

Recorded 2026-11-07 (macOS, Python 3.12): the kit's server listed the real `v1.8.0` release
from GitHub (its ABI was 1.8; profiles `breadboard1`, `breadboard2`, `pcb1`, the `pcb1` warning) and
served the three `breadboard1` parts, each matching its SHA-256. No board was written.

Recorded on hardware, 2026-11-07, desktop Chrome on macOS, port picked by a person: the real `v1.8.0` release, profile `breadboard1`, flashed onto a breadboard1 ESP32-C6. The board then answered HELLO with firmware `v1.8.0`. Read back with esptool: the bootloader, partition table and app equal the release files byte for byte, and NVS, phy_init, cart0-cart7, scores and the rest of the flash equal a backup taken before. A first run that day showed one
byte of the bootloader header changed (esptool-js wrote the ESP32-C6 flash frequency wrongly
when given the manifest's `80m`); the page has written the flash settings as released (`keep`)
since then, and the second run above is with that fix. [DEP-05]

Recorded 2026-12-07 (macOS, Python 3.12): the kit's server listed the real `v1.9.0` release
from GitHub through its `prg32-firmware-1.1.json` (cartridge ABI `1.17` in its manifest, chips `esp32c6` and `esp32p4`,
profiles `breadboard1`, `breadboard2`, `pcb1`, `prg32-pad`, `p4devkit1`) and `v1.8.1` and
`v1.8.0` through their `prg32-firmware.json`, and served all fifteen `v1.9.0` parts, each
matching its SHA-256 (the `p4devkit1` bootloader at `0x2000`). No board was written: flashing an
ESP32-P4 DEV-KIT from the page still needs a person at Chrome's port chooser. [DEP-05]

Recorded on hardware, 2026-12-08, desktop Chrome on macOS (Italian interface), the port picked once
by a person: the ESP32-P4 DEV-KIT on `v1.8.1-86-gef9cf39-dirty` was read without writing, then
flashed with the real `v1.9.0` release, profile `p4devkit1`, without a full erase (three parts,
each SHA-256 checked; the 1.61 MiB app written in 20 s at 460800 baud). With esptool-js's
`hard_reset` the board stayed silent in the flasher and the page asked for RESET; after one press
it answered `v1.9.0`. With the reset pulse above, the same flash ended with **Done. The PRG32 now
runs firmware v1.9.0.** and no button pressed. The six cartridges `tools/check_build.py` builds then
ran in `cart7` on `v1.9.0`, 8/8 checks each. The ESP32-C6's restart was not checked again that day. [DEP-05]
