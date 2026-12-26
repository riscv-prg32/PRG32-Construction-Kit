// PRG32 firmware releases in the browser: the rules a page follows before it writes a board.
//
// Pure functions (no page, no Web Serial), so tests/js/firmware.test.mjs runs them under Node.
// The page is static/js/firmware_flash.js. Release formats: PRG32 docs/usage/firmware_releases.md
// (prg32-firmware-release-1.0, ESP32-C6 only, and -1.1, where every profile names its chip); the
// same rules as the SDK's tools/prg32_flash_release.py and as the kit's server
// (prg32_construction_kit/firmware.py), checked again here because the page is the last step
// before the board.

export const RELEASE_FORMAT = 'prg32-firmware-release-1.0';
export const RELEASE_FORMAT_1_1 = 'prg32-firmware-release-1.1';
export const RELEASE_FORMATS = Object.freeze([RELEASE_FORMAT, RELEASE_FORMAT_1_1]);
export const CHIP = 'esp32c6';           // the chip of every format 1.0 manifest

// Where each part may be written (PRG32 profiles/partitions_prg32.csv; the ESP32-P4's
// partitions_prg32_p4.csv starts with the same rows and adds cart8 to cart31 after them). Each part starts at its offset and ends before the next region: NVS (0x9000, Wi-Fi
// settings and calibration), the cartridge slots (0x210000), scores and saves are never written by
// a release. These are the ESP32-C6 places; the ESP32-P4 ROM loads its bootloader from 0x2000.
export const PART_PLACES = Object.freeze({
  bootloader: Object.freeze({ start: 0x0, end: 0x8000 }),
  'partition-table': Object.freeze({ start: 0x8000, end: 0x9000 }),
  app: Object.freeze({ start: 0x10000, end: 0x210000 })
});

// The chips the page writes. label: what esptool-js reports (and the page shows); usb: the USB
// device the browser's port chooser offers: the ESP32-C6's own USB Serial/JTAG, and the WCH CH343
// USB-UART bridge of the ESP32-P4 DEV-KIT (PRG32 docs/usage/esp32p4.md).
export const CHIPS = Object.freeze({
  esp32c6: Object.freeze({
    label: 'ESP32-C6', places: PART_PLACES,
    usb: Object.freeze([Object.freeze({ usbVendorId: 0x303a, usbProductId: 0x1001 })])
  }),
  esp32p4: Object.freeze({
    label: 'ESP32-P4',
    places: Object.freeze({ ...PART_PLACES, bootloader: Object.freeze({ start: 0x2000, end: 0x8000 }) }),
    usb: Object.freeze([Object.freeze({ usbVendorId: 0x1a86, usbProductId: 0x55d3 })])
  })
});

// A profile's chip: its own (format 1.1) or the manifest's (format 1.0).
export function profileChip(manifest, profile) {
  return (profile && profile.chip) || (manifest && manifest.chip) || CHIP;
}

// Does the chip esptool-js reports ("ESP32-C6 (QFN40) (revision v0.1)") match the profile's?
// "ESP32-C61" is not an ESP32-C6.
export function chipMatches(reported, chip) {
  const known = CHIPS[chip];
  return Boolean(known) && new RegExp('^' + known.label + '(?![0-9A-Za-z])', 'i').test(String(reported || '').trim());
}

// The USB devices to offer for a chip, or for every chip the page knows.
export function usbFilters(chip) {
  if (chip) return CHIPS[chip] ? [...CHIPS[chip].usb] : [];
  return Object.values(CHIPS).flatMap(known => known.usb);
}

// Boards whose USB device is not their chip's usual one. A profile ID names its board in the third
// of five fields (brand_carrier_board_video_audio, PRG32 docs/usage/profiles.md): the Olimex
// ESP32-P4-PC is flashed through the ESP32-P4's own USB Serial/JTAG, not through a CH343 bridge.
const BOARD_USB = Object.freeze({ esp32p4pc: CHIPS.esp32c6.usb });

// The USB devices to offer for a profile: its board's, else its chip's.
export function profileUsbFilters(chip, name) {
  const fields = String(name || '').split('_');
  const board = fields.length === 5 ? BOARD_USB[fields[2]] : undefined;
  return board ? [...board] : usbFilters(chip);
}

// The ROM bootloader is reached at this speed; esptool-js changes it after loading its stub.
export const FLASH_BAUD = 460800;

export class FirmwareError extends Error {
  // code: a word the page turns into a translated sentence; values: what the sentence names.
  constructor(code, message, values = {}) {
    super(message);
    this.name = 'FirmwareError';
    this.code = code;
    this.values = values;
  }
}

function hex(bytes) {
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

export async function sha256Hex(data, subtle = globalThis.crypto.subtle) {
  return hex(new Uint8Array(await subtle.digest('SHA-256', data)));
}

export function parseOffset(value) {
  if (typeof value === 'number' && Number.isInteger(value)) return value;
  if (typeof value === 'string' && /^(0x[0-9a-fA-F]{1,8}|[0-9]{1,10})$/.test(value)) return Number(value);
  return NaN;
}

// The problems that stop a manifest from being used; [] when it can be flashed.
export function manifestProblems(manifest) {
  if (!manifest || typeof manifest !== 'object') return ['the manifest is not a JSON object'];
  if (!RELEASE_FORMATS.includes(manifest.format)) {
    return [`its format is ${manifest.format}, this page reads ${RELEASE_FORMATS.join(' and ')}`];
  }
  if (manifest.format === RELEASE_FORMAT && manifest.chip !== CHIP) return [`it is for ${manifest.chip}, not ${CHIP}`];
  if (!Array.isArray(manifest.profiles) || manifest.profiles.length === 0) return ['it lists no pin profiles'];
  const problems = [];
  for (const profile of manifest.profiles) {
    const chip = profileChip(manifest, profile);
    if (!CHIPS[chip]) {
      problems.push(`profile ${profile.name} is for ${chip}, which this page cannot write`);
      continue;
    }
    const places = CHIPS[chip].places;
    const parts = Array.isArray(profile.parts) ? profile.parts : [];
    const roles = parts.map(part => part.role).sort();
    if (roles.join(',') !== Object.keys(places).sort().join(',')) {
      problems.push(`profile ${profile.name} must have exactly a bootloader, a partition-table and an app part`);
      continue;
    }
    for (const part of parts) {
      const place = places[part.role];
      const offset = parseOffset(part.offset);
      if (offset !== place.start || !(part.size > 0) || offset + part.size > place.end) {
        problems.push(`part ${part.role} of ${profile.name} would be written outside its place`);
      }
      if (!/^[0-9a-f]{64}$/.test(String(part.sha256 || ''))) problems.push(`part ${part.role} of ${profile.name} has no SHA-256`);
      if (!/^[A-Za-z0-9][A-Za-z0-9._+-]*\.bin$/.test(String(part.file || ''))) problems.push(`part ${part.role} of ${profile.name} has no valid file name`);
    }
  }
  return problems;
}

export function findProfile(manifest, name) {
  return (manifest.profiles || []).find(profile => profile.name === name) || null;
}

// The parts of one profile in the order they are written (by offset).
export function orderedParts(profile) {
  return [...profile.parts].sort((a, b) => parseOffset(a.offset) - parseOffset(b.offset));
}

// Check downloaded bytes against the manifest: size and SHA-256 of every part.
// downloads: Map file -> Uint8Array. Returns [{part, data, offset}] in write order.
export async function verifiedImages(profile, downloads, subtle = globalThis.crypto.subtle) {
  const images = [];
  for (const part of orderedParts(profile)) {
    const data = downloads.get(part.file);
    if (!(data instanceof Uint8Array)) throw new FirmwareError('missing_part', `${part.file} was not downloaded.`, { file: part.file });
    if (data.length !== part.size) {
      throw new FirmwareError('wrong_size', `${part.file} has ${data.length} bytes, the release says ${part.size}.`,
        { file: part.file, size: data.length, expected: part.size });
    }
    const digest = await sha256Hex(data, subtle);
    if (digest !== part.sha256) {
      throw new FirmwareError('checksum_mismatch', `${part.file} does not match the SHA-256 in the release manifest.`, { file: part.file });
    }
    images.push({ part, data, offset: parseOffset(part.offset) });
  }
  return images;
}

// What esptool-js's writeFlash receives: each part at its own offset, never a merged image,
// never an erase (a full erase is a separate, explicit eraseFlash() before it).
// The flash settings are 'keep': the release's bootloader already carries them (each profile's
// own, on either chip), and the bytes written must be exactly the bytes whose SHA-256 was checked. (esptool-js 0.7.0 maps '80m' to
// 0xF for every chip; on the ESP32-C6 the right value is 0, so passing the manifest's
// flash_freq rewrote the bootloader header. Found on a breadboard1 board, 2026-11-07.)
export function writeFlashOptions(manifest, images, reportProgress) {
  return {
    fileArray: images.map(image => ({ data: image.data, address: image.offset })),
    flashMode: 'keep',
    flashFreq: 'keep',
    flashSize: 'keep',
    eraseAll: false,
    compress: true,
    reportProgress
  };
}

// Overall progress (0-100) while part `index` has `written` of `total` (compressed) bytes sent.
export function overallProgress(images, index, written, total) {
  const sizes = images.map(image => image.data.length);
  const all = sizes.reduce((sum, size) => sum + size, 0) || 1;
  const before = sizes.slice(0, index).reduce((sum, size) => sum + size, 0);
  const fraction = total > 0 ? Math.min(1, written / total) : 0;
  return Math.round(((before + fraction * (sizes[index] || 0)) * 100) / all);
}

// "v1.8.0" and "v1.8.0" match; so do "v1.8.0" and "1.8.0". HELLO reports the firmware version.
export function sameVersion(reported, expected) {
  const clean = value => String(value || '').trim().replace(/^v/, '');
  return clean(reported) !== '' && clean(reported) === clean(expected);
}
