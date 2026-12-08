# Evaluate: how fast is a PRG32?

**Evaluate** (**Tools → Evaluate** in the menu bar, for the open project) measures how fast a target runs the **PRG32
Evaluation** cartridge. The target can be the class's PRG32 console, PRG32-QT or QEMU on the
kit's server. Every target gets the same cartridge, built from the same source and with the
same bytes, and the same steps, repeated. Every number is kept: you can download it, check it
and draw it again.

> **Emulators are not consoles.** Times measured in PRG32-QT or QEMU depend on the computer that
> runs them. They are not the times of a PRG32 console, and a faster or slower emulator says
> nothing about the console. Compare emulators with emulators, and a console with a console.
> The page, the files and every chart say which kind each run was.

## For students and teachers

1. Press **Make the evaluation cartridge**. The kit makes a project called *PRG32 Evaluation*
   from the protocol's own source and compiles it. Its SHA-256 (a fingerprint of the bytes) is
   shown next to it.
2. Choose the **target**, press **Look at it**, choose a slot and confirm it, as in
   [Deploy](deploy.md). The cartridge replaces what is in that slot.
3. Choose how many **measured runs** (1 to 20, default 5) and **warm-up runs** (0 to 3,
   default 1), then press **Run the evaluation**. Each run starts the cartridge again. It draws
   five scenes ("cases") for 60 frames each, and the target's own clock times every frame.
   Warm-up runs are recorded but not counted.
4. When it is done you see, for each case:

| Column | Meaning |
| --- | --- |
| n | how many measured runs gave a value |
| Mean | the average of those values |
| SD | the standard deviation: how far the runs are from each other |
| 95% CI | the range where the true mean most likely is (95% Student t interval) |
| Median, Range | the middle value; the smallest and largest |

The chart shows the same numbers. Each bar is a mean and each black line its 95% interval, and
every measured run is a point, so nothing is hidden. Choose another **Measure** to see draw time,
present time, frames per second and so on.

**Compare** several evaluations, for example the same cartridge on QEMU and on PRG32-QT, by
ticking them under *Your evaluations*. Only evaluations of the same cartridge (same SHA-256) and
the same protocol version share a chart; any others are listed with the reason.

### What the five cases do

| Case | What it draws |
| --- | --- |
| clear-fill | clears the screen and fills large rectangles |
| text-overlay | lines of 8×8 text |
| sprite-storm | 36 moving sprite-sized rectangles |
| scrolling | scrolling pixels and stripes |
| mixed-gameplay | text, sprites and scrolling together |

Each frame has three parts, each timed: **update** (the game logic), **draw** (the scene) and
**present** (sending the picture to the screen). The cartridge's source is
[examples/evaluation/prg32_evaluation.c](../examples/evaluation/prg32_evaluation.c), with a
comment on every step.

## The protocol

[`contracts/prg32-evaluation-protocol-1.json`](../contracts/prg32-evaluation-protocol-1.json) is
version 1 of the protocol. It holds:

- the cartridge source and its SHA-256, the cases and their frame counts;
- the bounds on runs and warm-up runs;
- how each kind of target restarts the cartridge for a run, and how the result is read. A
  console and PRG32-QT are read with `GET /api/performance.json` every 2 seconds. QEMU is read
  once through its GDB stub, 30 seconds after the cartridge starts. The firmware is never
  stopped during the suite: a run still going at that moment is refused, and the next one waits
  longer;
- each target's timing source: the console's microsecond timer, PRG32-QT's clock (the host's
  time), QEMU's emulated timer (which follows the host's clock). From PRG32-QT `8d1871c` the
  clock depends on its **performance mode** (its Settings): *Accurate*, the default, is a
  deterministic model of the ESP32-C6 in virtual time; *Optimal* (paced at 30 FPS) and
  *Unlimited* use the host's clock. Each run records the mode PRG32-QT reported
  (`performance_mode` in the run's details), so a reader can tell modelled times from host
  times;
- the metrics and their units, and the statistics.

Anything that would change a number needs a new protocol version. Version 1 of the PRG32
performance broker (`prg32_metrics.h`) keeps one summary per case, not every frame. So a run
gives one value per case and metric, and the statistics are over runs.

## The files

| File | What it is |
| --- | --- |
| Raw data (CSV) | one row per run, case and metric: `evaluation_id, target_kind, target_name, evidence, firmware_version, cartridge_sha256, repetition, role, run_id, case, metric, value, unit`. `role` is `warm-up`, `measured` or `failed` (a run that gave no result is a row too). Numbers use a dot for decimals in every interface language |
| Raw data and provenance (JSON) | the same rows, plus the protocol, the target's identity and ABI, the cartridge, each run's details (run id, duration, memory) and the kit version |
| Chart (SVG, PDF) | the chart of the chosen measure. The SVG has a title, a description of every value and its provenance in `<metadata>`; the PDF has it in its document information |

Charts are made only from the dataset, and the same dataset always gives the same bytes. To make
them again offline, for example for a paper:

```bash
python3 tools/evaluation_charts.py dataset.json --metric frame_us_p95 --out charts/
```

Give several datasets to draw a comparison. The colours (Okabe-Ito) stay distinguishable with
colour-vision deficiencies, and each target also has its own point shape.

## Recorded runs

`tools/evaluation_evidence.py` runs the protocol on a real target through the kit's API and keeps
the dataset, the charts and a record (kit and SDK commits, the host computer for emulators):

```bash
python3 tools/evaluation_evidence.py --console http://<console address> --slot cart7 --out docs/evidence/evaluate/DATE-console
python3 tools/evaluation_evidence.py --prg32qt http://127.0.0.1:8080 --architecture esp32c6 --slot cart3 --out docs/evidence/evaluate/DATE-prg32qt
```

A console runs `esp32c6` cartridges and QEMU `qemu` cartridges, so those two can never share a
chart. PRG32-QT runs both: `--architecture esp32c6` gives it the console's very cartridge.

| Date | Target | Cartridge | Record |
| --- | --- | --- | --- |
| 2026-12-08 | **PRG32 console** (ESP32-C6 `pcb1`, over its Wi-Fi; firmware `v1.8.1-86-gef9cf39-dirty`): physical-device evidence | `esp32c6`, `1a3a9976…` | [record](evidence/evaluate/2026-12-08-console/record.json) |
| 2026-12-08 | PRG32-QT `8d1871c`, mode *Optimal* (host clock): emulator | the same | [record](evidence/evaluate/2026-12-08-prg32qt/record.json) |
| 2026-12-08 | PRG32-QT `8d1871c`, mode *Accurate* (ESP32-C6 model, virtual time): emulator | the same | [record](evidence/evaluate/2026-12-08-prg32qt-accurate/record.json) |
| 2026-12-08 | console and PRG32-QT in both modes compared (same cartridge, same protocol) | | [comparison](evidence/evaluate/2026-12-08-comparison/comparison.json) |
| 2026-10-26 | QEMU (SDK `679dfb5`) and PRG32-QT `f6d80ad`: emulators | `qemu`, `3b117163…` | [QEMU](evidence/evaluate/2026-10-26-qemu/record.json), [PRG32-QT](evidence/evaluate/2026-10-26-prg32qt/record.json), [comparison](evidence/evaluate/2026-10-26-comparison/comparison.json) |

On the console a frame of these cases takes about 0.9 to 1.3 ms, and the text case about 9.5 ms.
PRG32-QT in *Optimal* mode takes 20 to 130 µs on the reference Mac: it times the Mac, not a
console. In *Accurate* mode every case takes 2.1 to 2.6 ms, the same in every run (the model
is deterministic). That is closer to a console than the Mac's own time, but it is not a
console's time case by case: Accurate gives about twice the console's time for the drawing
cases and less than a quarter of it for the text case (2.1 ms against 9.5 ms). Use a console
when the numbers matter; use Accurate to compare two versions of a game on the same footing.

| Case (frame time, mean of 5 runs) | Console | PRG32-QT Accurate | PRG32-QT Optimal |
| --- | ---: | ---: | ---: |
| clear-fill | 936 µs | 2581 µs | 20 µs |
| text-overlay | 9547 µs | 2074 µs | 125 µs |
| sprite-storm | 1039 µs | 2223 µs | 37 µs |
| scrolling | 1147 µs | 2215 µs | 55 µs |
| mixed-gameplay | 1288 µs | 2184 µs | 49 µs |

On a chart that compares evaluations, PRG32-QT's name carries the mode its runs recorded, so
the two modes can be told apart.

> **PRG32-QT on macOS keeps its settings and cartridge slots in the user's own Library**
> (`~/Library/Preferences`, `~/Library/Application Support/riscv-prg32/PRG32/`), whatever `HOME`
> says. Run an evaluation there only with a slot you are happy to overwrite, or as a separate
> macOS user. The 2026-12-08 run wrote `cart3` of the account it ran under.
