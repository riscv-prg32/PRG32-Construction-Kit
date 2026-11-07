# Firmware: put a new PRG32 firmware on a board

The **Firmware** page (`/firmware`, linked from the USB card on the Deploy page) writes a
published PRG32 firmware release to an ESP32-C6 board over USB, from Chrome or Edge. It is the
browser version of the PRG32 SDK's `tools/prg32_flash_release.py`, and it follows the same
release format, `prg32-firmware-release-1.0`, described in the SDK's
[`docs/usage/firmware_releases.md`](https://github.com/riscv-prg32/PRG32/blob/main/docs/usage/firmware_releases.md).
The PRG32 Cartridge Store is meant to offer the same flashing; the SDK's
`docs/software/web_usb_deployment.md` records the state of each.

Flashing a release writes only three parts: the bootloader (at `0x0`), the partition table
(`0x8000`) and the application (`0x10000`). **Wi-Fi settings, joystick calibration, the eight
cartridge slots and scores stay on the board**, unless you ask for a full erase.

## For teachers and students

1. Plug the cable into the board's connector labelled **USB** (not **UART**). Close the Deploy
   page and any serial monitor: only one program can use the board.
2. Open **Firmware**. Choose a **release**: the newest is first, with the cartridge ABI it runs
   (for example ABI 1.8). Cartridges built for another ABI may stop running after the update.
3. Choose the **pin profile** that matches how your board is wired (`breadboard1`,
   `breadboard2` or `pcb1`; each shows a description). None is chosen for you. If you are not
   sure, ask your teacher: the wrong profile does not damage the board, but its buttons and
   screen will not work.
4. Press **Download and check**. Each part is downloaded from the kit and checked against the
   SHA-256 in the release's manifest. The table shows each part, its address and its size.
5. Press **Connect and flash**, pick the PRG32 in the browser's list, and wait. The page starts
   the chip's bootloader, writes the three parts, restarts the board and asks it for its
   version: **Done. The PRG32 now runs firmware v1.8.0.**

| You see | What to do |
| --- | --- |
| a red box under the profile (`pcb1`) | read it. `pcb1` uses GPIO13, which is USB D+: after it boots, the USB connector stops answering. Never flash it on a breadboard. Tick the box only if the board is a `pcb1` board |
| The USB port is busy | close the Deploy page, serial monitors (idf.py, PlatformIO, Arduino) and the PRG32 command line |
| The ESP32-C6 bootloader did not answer | hold **BOOT**, press and release **RESET**, release **BOOT**, then try again |
| Written. Press RESET once on the board | the chip can stay in its bootloader after the automatic restart: press **RESET**, then **Read the firmware version** |
| … does not match the SHA-256 … | the file changed on the way; nothing was written. Press **Download and check** again |

**Read the firmware version** asks a board for its version and cartridge ABI without writing
anything (firmware from October 2026 or newer answers).

**Full erase** (tick it, then confirm) erases the whole flash before writing. It **deletes the
Wi-Fi settings, the joystick calibration, all eight cartridges and the scores**. Use it only
when a board does not start any more.

## How it works

- The kit's server lists the releases of `riscv-prg32/PRG32` from the GitHub API, keeps only
  those with a `prg32-firmware.json`, and fetches the manifest and the parts for the browser.
  GitHub's download servers do not let pages on other sites read release files (no CORS), so
  the browser never contacts GitHub: it reads everything from the kit.
- The server checks every manifest (format, chip `esp32c6`, each part's place and SHA-256) and
  every part (size and SHA-256) before keeping it in its cache and before serving it. A part
  must start at its own address and end before the next region, so it can never reach NVS
  (`0x9000`) or the cartridge slots (`0x210000`).
- The browser checks the size and SHA-256 again before writing (`static/js/prg32_firmware.js`).
- The board is written by Espressif's [esptool-js](https://github.com/espressif/esptool-js)
  0.7.0, served by the kit (`static/vendor/esptool-js/`, `tools/vendor_assets.py`), never from
  a CDN. esptool-js uses its own reset sequence for the ESP32-C6 USB Serial/JTAG port to reach
  the ROM bootloader; the page never changes the DTR and RTS lines itself. Each part goes to
  its own address with `writeFlash`; nothing is erased, unless the full erase was confirmed.
  The flash settings are left as the release's bootloader has them (`keep`), so the bytes
  written are exactly the bytes whose SHA-256 was checked: esptool-js 0.7.0 would otherwise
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
| `PRG32_FIRMWARE_MIRROR` | unset | Releases kept by the school, for a classroom without internet: a folder, or the address of one `prg32-firmware.json`; several separated by commas. With a mirror, GitHub is never contacted. |
| `PRG32_FIRMWARE_CACHE` | `$PRG32_KIT_DATA/firmware-cache` | Where downloaded releases are kept. |
| `PRG32_FIRMWARE_CACHE_MB` | `64` | The cache's size limit (at least 8). The least recently used releases are removed first. |
| `PRG32_FIRMWARE_TIMEOUT` | `30` | Seconds for each request to GitHub or a mirror. |
| `PRG32_FIRMWARE_LIST_SECONDS` | `600` | How long the release list is kept before GitHub is asked again. When GitHub cannot be reached, the last list is shown, marked as such. |

GitHub's certificate is checked with the certificates named by `SSL_CERT_FILE` or
`SSL_CERT_DIR` when the server sets them (a school proxy with its own certificate authority),
otherwise with the `certifi` bundle installed with the kit's packages.

A mirror folder holds one sub-folder per release, each with the release's
`prg32-firmware.json` and its `.bin` files exactly as GitHub publishes them (the folder itself
may also be one release):

```text
/srv/prg32-firmware/
  v1.8.0/prg32-firmware.json
  v1.8.0/prg32-firmware-v1.8.0-esp32c6-breadboard1-bootloader.bin
  ...
```

A computer with internet can fill it with the SDK's flasher, which keeps the files of a release
in its cache:

```bash
python3 prg32_flash_release.py --release v1.8.0 --profile breadboard1 --download-only
```

The files land in `~/.prg32/firmware-cache/v1.8.0/`; copy them with the release's
`prg32-firmware.json` (from the GitHub release page).

## What is checked

`tests/test_firmware.py` (server, against a pretend GitHub on the loopback address:
`tests/fake_firmware.py`), `tests/js/firmware.test.mjs` (the browser rules under Node) and
`tests/test_firmware_browser.py` (the page in Chromium, with a pretend PRG32 behind Web Serial
and a pretend esptool-js that records what would be written). They cover: only releases with a
manifest, newest first, with their ABI; the token sent to the API only; the cache and its size
limit; timeouts and GitHub's request limit; refused formats, chips, and parts outside their
place; SHA-256 mismatches on the server and in the browser; the pcb1 warning and the full erase
needing a confirmation; each part written at its own address with no erase; a bootloader that
does not answer; and the HELLO after flashing.

Recorded 2026-11-07 (macOS, Python 3.12): the kit's server listed the real `v1.8.0` release
from GitHub (ABI 1.8, profiles `breadboard1`, `breadboard2`, `pcb1`, the `pcb1` warning) and
served the three `breadboard1` parts, each matching its SHA-256. No board was written.

Recorded on hardware, 2026-11-07, desktop Chrome on macOS, port picked by a person: the real `v1.8.0` release, profile `breadboard1`, flashed onto a breadboard1 ESP32-C6. The board then answered HELLO with firmware `v1.8.0`. Read back with esptool: the bootloader, partition table and app equal the release files byte for byte, and NVS, phy_init, cart0-cart7, scores and the rest of the flash equal a backup taken before. A first run that day showed one
byte of the bootloader header changed (esptool-js wrote the ESP32-C6 flash frequency wrongly
when given the manifest's `80m`); the page has written the flash settings as released (`keep`)
since then, and the second run above is with that fix. [DEP-05]
