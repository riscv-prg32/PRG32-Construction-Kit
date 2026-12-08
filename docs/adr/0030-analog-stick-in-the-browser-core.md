# ADR-0030: The analog stick in the browser core

## Status

Accepted. Amended 2026-12-08: the core is no longer patched (below).

## Context

The ABI gained `prg32_input_axis_x/y`, `prg32_input_axes_raw` and `prg32_input_has_analog` in version 1.8. PRG32-QT's
core answered them from the digital directions because its hosts have no stick. The browser does have
one: a game controller through the Gamepad API, or the on-screen stick.

## Decision

`wasm/CMakeLists.txt` patches the kit's copy of the core, as it does for the audio hooks: a new
`prg32_set_stick(present, x, y)` feeds those four calls, with the firmware's rule that a resting
stick still lets the direction buttons steer. A changed anchor line stops the build.
`static/js/prg32_controllers.js` turns controllers into a button mask and axes with the firmware's
deadzone and direction thresholds, once per frame. All controllers drive the one player.

## Consequences

- PRG32-QT's own results are unchanged while a cartridge reads no axis; the golden tests still compare.
- The kit's harnesses sweep the stick with the same script, so the native and WebAssembly builds are
  compared on these calls too.
- Multiplayer stays offline in the browser: the core has no transport there. (Amended by ADR-0031:
  windows of one browser now play together.)

## Amendment (2026-12-08)

PRG32-QT `21edf56` and later have the stick themselves: `Runtime::setAnalogStick(available, tiltX,
tiltY)`, with the firmware's deadzone (`Runtime::stickAxis`, a port of `map_axis()`). The kit no
longer patches the core: `wasm/CMakeLists.txt` compiles PRG32-QT's `src/core` as it is, and
`prg32_set_stick` passes the browser's stick to `setAnalogStick` as a tilt *before* the deadzone
(`tiltX`/`tiltY` from `prg32_controllers.js`), so the deadzone is taken out once, by the core. The
controller code keeps its own deadzone only for the direction buttons and the quick Blocks preview.
