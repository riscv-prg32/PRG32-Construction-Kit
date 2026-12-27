# PRG32 feature coverage

PRG32 cartridges call the firmware through the **portable ABI table**
(`prg32/abi/prg32_abi.json` in [riscv-prg32/PRG32](https://github.com/riscv-prg32/PRG32)).
The Construction Kit gives students three ways to reach it:

- **Blocks**: the visual language, with generated C;
- **Simulator**: the browser simulator that runs Blocks projects;
- **Advanced C**: hand-written C against the full portable ABI, compiled by
  the same PRG32 toolchain (see `cartridge_build.md`).

Every portable ABI function is reachable from **Advanced C**. The table shows
which ones also have blocks.

| PRG32 feature (ABI group) | Blocks | Simulator | Advanced C only |
| --- | --- | --- | --- |
| Lifecycle `init` / `update` / `draw` | three hat blocks | yes | - |
| Input, buttons A-D, L, R and the directions (`prg32_input_read`) | *is held*, *was just pressed* | yes (keyboard, on-screen pad, game controllers) | `input_read_player`, `input_read_menu`, `controller_read`, `input_wait_released` |
| Graphics (`gfx_clear/pixel/rect/text8`) | clear, rectangle, outline, pixel, line, circle, text, number, picture | yes, same font and RGB565 colours | `gfx_present`, `set_fullscreen`, `snapshot_row_rgb565` |
| Indexed palette (`palette_set`, `*_indexed`) | 4 palette blocks | yes | `palette_get` |
| Random (`prg32_random_number`) | *set to random*, `random()` | yes (different sequence) | - |
| Time | `frame()` (deterministic frame counter) | yes | `prg32_ticks_ms` |
| Sprites (`sprite_hitbox`, `sprite_draw_8x8`) | *touches*, *draw 8x8 sprite* | yes | 16x16/24x24 RGB565, animation, indexed and bitplane sprites (Sprite Lab produces the C arrays) |
| Tiles and playfields (`tilemap`) | define tile, fill, put, `tile()`, scroll, camera, draw | yes | text-tile screen (`tile_put`, `tile_present`), `scroll_by`, `parallax`, `draw_dual`, tile flags |
| Platformer helpers (`platformer`) | - | - | `platform_actor_*`, `platform_solid_at`, camera follow |
| Audio (`audio`) | beep, MIDI note, stop, master volume | yes (the firmware's 8-voice engine) | note on/off with pan, samples, tracks, tempo, channel volume/pan |
| Status bands | *show in status band* (game info) | shown in the debug line | band modes, colours, log |
| Splash | *show splash* | yes | `splash_draw`, `splash_show_default` |
| Scores | *save high score*, *show scoreboard*, *ask the player's name* | messages only | `score_player_get/set`, `score_count/get`, `score_sync_remote` |
| Analog stick (`prg32_input_axis_x/y`, `has_analog`) | `stick_x()`, `stick_y()`, `has_stick()` | yes (game controllers, on-screen stick) | `input_axes_raw` |
| Multiplayer (`multiplayer`) | *join*, *leave*, *share my position*, *share my buttons*, `peers()`, `peer_x/y/look/flags/input/id()`, `my_id()` | offline (0 peers) | `multiplayer_available` |
| Keyboard (`keyboard`) | through *ask the player's name* | - | `keyboard_init/update/draw`, `text_input` |
| Wi-Fi (`wifi`) | - | - | `wifi_start_mode`, setup, status |
| Metrics and performance (`metrics`) | - | - | `perf_*` measurement API |
| Mouse (`read_mouse`) | - | no mouse: `prg32_read_mouse()` is 0 | `prg32_read_mouse`; a USB mouse on the ESP32-P4 |
| Console and cartridge slots | - | eight empty slots | `console_*`, `cart_*` slot services |
| Files on the microSD card (`sd_files`, new in 1.19) | - | no card: `prg32_sd_available()` is 0, the other calls return `PRG32_SD_ERR_UNAVAILABLE` | `prg32_sd_open/read/write/seek/close`, `sd_size`, `sd_delete`, `sd_list`, in the cartridge's own folder of the card; `sd_eof` new in 1.20 |
| Ctrl and Alt on typed keys (`key_modifiers`, new in 1.20) | - | - | the high byte of `prg32_read_key()`: `PRG32_KEY_MOD_CTRL`, `PRG32_KEY_MOD_ALT` |
| Cartridges on the microSD card (`sd_carts`, new in 1.21) | - | no card: `PRG32_SD_ERR_UNAVAILABLE` | `cart_card_list`, `cart_card_run` |
| Web requests and Store games (`web`, new in 1.21) | - | no network: a request ends in `PRG32_WEB_ERR_CONNECT` | `web_get/status/size/read/url/close`, `store_install` |
| Icons of stored cartridges (`cart_icon`, ABI 1.22) | - | empty slots: -1 | `cart_icon_read` |

## Feature bits

A cartridge declares the optional firmware services it needs. For Blocks
projects the kit works them out from the blocks and passes them to
`python3 -m prg32 cartridge build --required-feature ...`; multiplayer
projects also get `--multiplayer`, which sets the cartridge header flag. For
Advanced C and assembly projects the student lists them in **Required PRG32
features**, separated by commas.

| Blocks used | Feature |
| --- | --- |
| sound blocks | `audio` |
| *touches*, *draw 8x8 sprite* | `sprites` |
| tile and playfield blocks, `tile()` | `tilemap` |
| multiplayer blocks, `peers()` | `multiplayer` |

### Every feature name

A feature says what the **firmware** must be able to do, not what is plugged into the board. A game that
requires `read_mouse` starts on a board without a mouse, where `prg32_read_mouse()` answers 0; firmware too old
to know the call refuses the game with a message instead of running it wrongly. So require a feature when
your game calls it, and still check in the game that the mouse, the card or the network is there.

Firmware v1.9.6 provides all of them, on every board. The browser refuses a
game that requires `wifi`, `keyboard` or one of the ten advanced sound features marked *console only* below:
those calls do nothing there. Such a game can still be compiled and sent to a console.

| Feature | What the game may then use |
| --- | --- |
| `audio` | sound: `prg32_audio_*` |
| `audio_plus` | stereo sound (PRG32 Audio Plus) |
| `sprites` | `prg32_sprite_*` |
| `tilemap` | tiles and playfields |
| `platformer` | `prg32_platform_*` |
| `multiplayer` | `prg32_multiplayer_*` |
| `metrics` | `prg32_perf_*` measurements |
| `wifi` | `prg32_wifi_*` (*console only*) |
| `keyboard` | the on-screen keyboard, `prg32_keyboard_*` and `prg32_text_input` (*console only*) |
| `saves` | `prg32_save_*`, saved games |
| `save_min_interval` | a save changed again within one second answers `PRG32_SAVE_ERR_BUSY` |
| `audio_pcm16` | 16-bit samples in the audio block (the build adds it when needed) (*console only*) |
| `audio_long_samples` | samples of 65536 frames and more (the build adds it when needed) (*console only*) |
| `audio_buses` | volume for music and effects apart (*console only*) |
| `audio_schedule` | notes and samples started at an exact time (*console only*) |
| `audio_voices` | counting and reserving voices (*console only*) |
| `audio_mix` | mix modes and scheduled volume, pan and tempo changes (*console only*) |
| `audio_handles` | changing or stopping one voice that is playing (*console only*) |
| `audio_mod` | playing MOD music (*console only*) |
| `audio_mod_extended` | MOD files of 1 to 32 channels and more effects (*console only*) |
| `audio_mod_invert_loop` | the MOD effect EFx (*console only*) |
| `read_key` | `prg32_read_key`: typed keys; 0 without a keyboard |
| `key_modifiers` | Ctrl and Alt on those keys |
| `read_mouse` | `prg32_read_mouse`; 0 without a mouse |
| `sd_files` | `prg32_sd_*`: files on the microSD card; check `prg32_sd_available()` first |
| `sd_carts` | `prg32_cart_card_list`, `prg32_cart_card_run` |
| `web` | `prg32_web_*`, `prg32_store_install` |
| `cart_icon` | `prg32_cart_icon_read` |

## Runtimes

The same `.prg32` cartridge runs on three PRG32 runtimes. They agree on the
game logic; a few presentation details differ by design:

| Detail | ESP32-C6 firmware and QEMU | PRG32-QT | Kit simulator |
| --- | --- | --- | --- |
| Colours | RGB565 | nearest colour of a 256-colour palette | RGB565 |
| Text font | 8 x 8 firmware font | its own 5 x 7 font | 8 x 8 firmware font |
| Undefined tile | painted with black | skipped | painted with black |
| Status bands | 20-pixel bands above and below | optional, off by default | debug line |
| Audio | I2S (board), UART PCM stream (QEMU) | Qt Multimedia | the firmware's engine in WebAssembly, played as PCM |

`tools/runtime_check.py` builds every example and runs it in the simulator,
on QEMU and on PRG32-QT (see `runtime_check.md`).
