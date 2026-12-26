# Deploy: put your game on a PRG32

**Deploy** (in the menu of an open project) puts a compiled PRG32 cartridge on the class's PRG32
console, in PRG32-QT, or in QEMU on the kit's server, and shows you that it started.

Only a PRG32 console is a physical device. A game that runs in PRG32-QT or QEMU works in an
emulator: that is good to know, but it does not prove that the game works on the console. The
page and every record say which one it was.

## For students

1. In the editor, press **Compile**. Deploy uses the compiled cartridge, never unsaved work. If
   you change the project afterwards, Deploy asks you to compile again.
2. Open **Deploy**. Your project and its newest cartridge are already chosen.
3. Choose the **target** and press **Look at it**. You see who the target is (its firmware and
   the cartridge ABI it runs) and what each **slot** holds now. A slot that the cartridge does
   not fit in cannot be chosen.
4. Choose a slot. What is in it will be replaced, so pick one nobody needs. Tick **Replace what
   is in cart3 (…) on …** and press **Deploy**.
5. Watch the steps: checking the target, sending, starting, checking that it runs. At the end
   you see a screenshot from the target. **Cancel** stops before the next step.

If something goes wrong, the page says why and what the target holds now. For example, "cart3
holds this cartridge, but it did not start" or "Nothing was sent: the target is as it was".

| You see | What to do |
| --- | --- |
| The project changed after this cartridge was compiled | press **Compile**, then deploy again |
| holds something else now than when you looked | somebody used that slot meanwhile: **Look at it** again |
| The target is not the one you looked at | its firmware changed: **Look at it** again |
| The cartridge needs ABI … / was built for ABI … | the target's firmware is from another PRG32 version: ask your teacher |
| does not fit / takes at most … | the game is too big for that target |
| The target does not answer | is it switched on, and on the same network as the kit? |

## For teachers and administrators

### Direct USB from the browser

Chrome and Edge can deploy the selected `esp32c6` PRG32 cartridge directly to an ESP32-C6 or an
ESP32-P4 board over USB; it is a portable cartridge, so the same file runs on both. Plug the cable
into:

- on an ESP32-C6 board, the connector labelled **USB** (not **UART**). A `pcb1` board has no
  USB deploy: its firmware uses GPIO13, the USB D+ line, so the connector stops answering once
  the board starts. Send games to a `pcb1` over its Wi-Fi (register it as a PRG32 console, below);
- on the ESP32-P4 DEV-KIT, the **USB-UART** connector of its CH343 bridge, the one used to flash
  the firmware (the P4's other USB ports are for game controllers, keyboards and mice).

On the Deploy page, choose the project and compiled cartridge, then use **USB device**:

1. choose a slot, `cart0` through `cart7` (none is chosen for you: pick one whose game nobody
   needs), select **store**, **run**, **performance**, or **debug**, and
   confirm that the slot may be replaced. An ESP32-P4 has 32 slots since firmware `v1.9.2`; over USB
   the page offers the first eight, and over Wi-Fi every slot the board lists;
2. press **Connect and deploy over USB**. The browser lists only PRG32 ports: the ESP32-C6's
   native USB (`303a:1001`) and the ESP32-P4 DEV-KIT's CH343 bridge (`1a86:55d3`); a PRG32 you
   already allowed is reused without asking again;
3. the page verifies the artifact SHA-256 and `PRG2` header, asks the device for its capabilities,
   and checks the cartridge ABI, its size and the chosen command against them. A cartridge the
   device cannot take is refused here, and nothing is written;
4. it sends the cartridge metadata and CRC-protected payload in the chunk size the device offers
   (4096 bytes on current firmware), showing the device's own progress;
5. the firmware detects the first `prg32-io-1.0` frame automatically, shows the cartridge name,
   slot and progress bar, verifies the slot, reports success or failure, and returns to setup after
   **store**. **run** and **performance** start the cartridge.

A 24 KB cartridge takes under two seconds. If the cable is pulled during a transfer, the page says
the PRG32 was disconnected and that the slot may now be empty or hold half a cartridge. A
half-written cartridge never starts: the console checks every cartridge's CRC before running it
and refuses it ("cartridge payload CRC mismatch"). If the console keeps running (it has its own
power) it also shows UPLOAD TIMED OUT within ten seconds, erases the slot and returns to setup. A
console powered only by the USB cable restarts instead, and the half-written slot stays until the
next deploy replaces it.

To update the PRG32 firmware itself (not a cartridge), use the **Firmware** page linked from the
USB card: [firmware.md](firmware.md). It keeps the cartridges and Wi-Fi settings.

Use **Retrieve performance results** to read the latest performance JSON through the same USB
connection. **debug** starts the cartridge under PRG32-QT's debugger. Physical PRG32 firmware
advertises that instruction debugging is unavailable, so the page refuses the operation before it
erases the chosen slot and explains that PRG32-QT is required.

Web Serial requires HTTPS, except that browsers also allow `localhost`. The normal USB path uses a
small receiver in the resident PRG32 firmware and does not replace the firmware, settings, scores or
other cartridges. `prg32-io-1.0` uses self-synchronising 24-byte binary headers, request IDs and
CRC-32 on every payload. The firmware accepts only `cart0` through `cart7`, bounds the payload to the
partition, requires ordered chunks, and launches it only after the normal cartridge validator succeeds.

The page never changes the serial DTR and RTS lines. On an ESP32-C6, and on the ESP32-P4 DEV-KIT
through its CH343 bridge, changing them one at a time restarts the console, which would stop the
running game. Other USB tools must follow the same rule. The P4 receives at 115200 baud over its
UART, so a large cartridge takes longer than on the C6's native USB (about 12 seconds for a full
128 KiB slot).

| You see | What to do |
| --- | --- |
| The USB port is busy | close serial monitors (idf.py, PlatformIO, Arduino) and the PRG32 command line, then try again |
| The PRG32 was disconnected | check the cable and plug it in again; if it happened during the transfer, deploy again |
| The PRG32 device did not answer | use a data cable, the **USB** connector (ESP32-C6) or the **USB-UART** connector (ESP32-P4 DEV-KIT), and PRG32 firmware from October 2026 or newer (December 2026, `v1.9.0`, for the ESP32-P4). A `pcb1` board never answers over USB: use its Wi-Fi |
| The cartridge needs ABI … but this PRG32 runs ABI … | the console's firmware is from another PRG32 version: ask your teacher |

On the current `prototype1` profile, the Down button uses GPIO0 so GPIO12/GPIO13 remain available to
native USB Serial/JTAG. The ESP32-C6 ROM bootloader remains a firmware-recovery path, but it cannot
draw cartridge upload progress. The onboard RGB LED also shares GPIO8
with LCD D/C: its cyan boot flashes are intentional, while brief green or white flashes during display
updates are an unavoidable electrical side effect and do not indicate a failed deployment. Do not
move the canonical prototype1 pins to hide these effects.

The framing, message definitions and browser rules are maintained in the PRG32 SDK's
[`docs/software/usb_protocol.md`](https://github.com/riscv-prg32/PRG32/blob/development-c6/docs/software/usb_protocol.md) and
[`docs/software/web_usb_deployment.md`](https://github.com/riscv-prg32/PRG32/blob/development-c6/docs/software/web_usb_deployment.md).
The client, `static/js/prg32_usb_protocol.js`, is shared byte for byte with the Cartridge Store
(the ESP32-P4 port is proposed to it as `docs/upstream/cartridge-store-usb-esp32p4.patch`);
cartridge validation and execution policy stay on the device.

The browser library is pinned in `static/vendor/` and the page makes no CDN request.

Recorded 2026-10-29 in desktop Chrome on macOS, with a person picking the port: a DeviceDemo build
deployed to `cart5` with **run**; the page reported it running and the console did not restart.
Chrome closes its port chooser at once when the button is pressed by browser automation, so this
step needs a person.

To check the client on a real console without a browser (a person must otherwise pick the port),
run the same module under Node. It writes the slot you name:

```bash
node tools/usb_device_check.mjs /dev/cu.usbmodem101 build/game.prg32 cart7 store
```

The last word can be **store**, **run** or **performance**. With **performance**, give it a
cartridge that measures itself, such as the kit's `examples/evaluation/prg32_evaluation.c` built
as an Advanced C project: the tool waits until the console has results and checks them. With
**store** or **run** it only checks that the console answers a performance request ("no
performance test results" is the right answer for a game that measures nothing).

Recorded 2026-10-29 with this tool on the physical ESP32-C6 (firmware `5202077-dirty`): all 32
`esp32c6` cartridges published at `https://store.prg32.uniparthenope.it` were downloaded, matched
their catalog SHA-256 and size, and were stored in `cart7` with 8/8 checks each, from 2,317 to
62,679 bytes in 1.50-2.05 s; the largest, Cockroaches, then went to `cart7` with **run** and was
reported running. That record's "performance retrieval" check only proved that the console
answered: the tool then accepted any JSON, including "no performance test results".

Recorded 2026-11-04 and 2026-11-05 on the physical ESP32-C6 (firmware `1fa8474`, PRG32 `main`): 66 cartridges
built by the kit for `esp32c6` (the six ways of writing a game and every bundled example, as C and
as assembly where it has both) were stored and run in `cart7` with this tool, 8/8 checks each, in
1.49-1.63 s (6.9 s when Feature Tour was running before: a cartridge in a multiplayer room waits
up to five seconds for its network to close). In desktop Chrome with the port picked by a person,
the Deploy page stored and ran Pong, refused **debug** before writing, and ran the evaluation
cartridge with **performance**; **Retrieve performance results** returned 5 cases, 300 frames,
9.0 fps. With this tool's **performance** command the same cartridge gave 5 cases, 300 frames,
9.02 fps. A cable pulled halfway through an upload restarted that console, and the half-written
slot was refused on its CRC; an upload stopped halfway with the cable in was erased by the
firmware's timeout.

Recorded 2026-12-08 on the physical ESP32-P4 DEV-KIT through its CH343 bridge (firmware
`v1.8.1-86-gef9cf39-dirty`, PRG32 `main`): the six cartridges `tools/check_build.py` builds (Blocks,
Advanced C, handwritten assembly and Python, as C and as assembly) were stored and run in `cart7`
with this tool, 8/8 checks each, in 1.73-1.78 s. The tool now sets 115200 baud on the port as the
browser does; before, it left the port's own rate and the P4 never answered. An ESP32-C6 plugged
into its **UART** connector (a CP2102N bridge) did not answer, as expected: that board is a `pcb1`,
which takes games over Wi-Fi only, so it was not checked over USB. The same
day in desktop Chrome (Italian interface, the port picked once by a person and then reused), the
Deploy page ran Hello Blocks in `cart7` on the P4, stored it with **store**, refused **debug**
before writing, and ran the evaluation cartridge with **performance**; **Retrieve performance
results** returned 5 cases, 300 frames, 786 fps. Asked before any measured run, the page now says
that the PRG32 has no results yet instead of reporting success, and it gives the refusals in the
reader's language.

Recorded 2026-12-08 over Wi-Fi on the physical ESP32-C6 `pcb1` console (firmware
`v1.8.1-86-gef9cf39-dirty`, on the local network): `tools/deploy_evidence.py --console` took the
kit's own Deploy route, refused every wrong request before sending, then stored Pong in `cart7`;
the console reported it running and its screenshot shows the game
(`docs/evidence/deploy/2026-12-08-console`). `tools/delivery_check.py` stored and started the six
cartridges of the USB check the same way (`docs/evidence/delivery/2026-12-08-console-wifi`).

Register each target once, at the bottom of the Deploy page (administrators only):

- **PRG32 console**: its Wi-Fi address, usually `http://192.168.4.1`. The computer that runs
  the kit must be on the console's network (join its Wi-Fi).
- **PRG32-QT**: `http://<the computer>:8080` (PRG32-QT offers the console's web API there).

The kit talks only to these addresses, never to one a student types. Only consoles and
PRG32-QT computers can be registered.

**QEMU on the server** (operators): build the firmware folder once, then point the kit at it.
The tool uses the SDK's QEMU profile with one change, `tools/qemu/sdkconfig.deploy`: the firmware
boots the stored cartridge instead of its setup menu, so no key needs pressing.

```bash
. $HOME/esp-idf/export.sh
python3 tools/build_qemu_firmware.py --sdk ../PRG32 --revision 679dfb5 --out data/qemu-firmware
```

```bash
PRG32_QEMU_FIRMWARE=data/qemu-firmware python3 app.py
```

`PRG32_QEMU` names Espressif's `qemu-system-riscv32` (default: the one under `~/.espressif`), and
`PRG32_QEMU_GDB` its `riscv32-esp-elf-gdb`, which is used for screenshots. One QEMU runs at a
time. Each deployment boots a fresh copy of the firmware with the cartridge in `cart0`, so
nothing is overwritten.

## What is checked, every time

Before anything is sent:

- the cartridge is one this kit built, and its file still has the SHA-256 recorded at build time;
- it was built from the project as it is saved now;
- the target runs this architecture (console: `esp32c6`, QEMU: `qemu`, PRG32-QT: both);
- the target is the one you looked at, and the slot holds what you saw;
- the target's ABI (major version, ABI hash, features) accepts the cartridge, and the cartridge
  fits in its size and RAM limits.

Then the cartridge is sent (a broken connection is tried again twice). The slot is started, and
the target must report this cartridge running, by name and code size, with frames advancing.

## Recording evidence

`tools/deploy_evidence.py` deploys the Pong example to a real target through these same API
routes. It runs the refusals above against that target (no slot, slot changed, stale build,
changed file, wrong architecture), then deploys for real. It keeps `record.json` and the
screenshot:

```bash
python3 tools/deploy_evidence.py --prg32qt http://127.0.0.1:8080 --slot cart3 --out docs/evidence/deploy/DATE-prg32qt
```

Recorded runs: [QEMU](evidence/deploy/2026-10-24-qemu/record.json) and
[PRG32-QT](evidence/deploy/2026-10-24-prg32qt/record.json), both 2026-10-24. No PRG32 console
was available, so there is no physical-device record yet.

See also [delivery.md](delivery.md) (other ways to get a cartridge onto a PRG32) and
[ADR-0028](adr/0028-one-deploy-tool.md).
