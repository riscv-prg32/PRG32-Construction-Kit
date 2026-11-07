// Behaviour of static/js/prg32_firmware.js: the rules the Firmware page follows before writing a board.
// Run: node --test tests/js/firmware.test.mjs   (tests/test_usb_protocol_js.py runs it under pytest)
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import {
  FirmwareError, PART_PLACES, findProfile, manifestProblems, orderedParts, overallProgress, parseOffset,
  sameVersion, sha256Hex, verifiedImages, writeFlashOptions
} from '../../static/js/prg32_firmware.js';

function bytes(size, seed) {
  const data = new Uint8Array(size);
  for (let i = 0; i < size; i += 1) data[i] = (i * 31 + seed) & 0xff;
  return data;
}

function sha(data) {
  return createHash('sha256').update(data).digest('hex');
}

function release() {
  const downloads = new Map();
  const parts = [
    ['app', '0x10000', 5000, 3], ['bootloader', '0x0', 2000, 1], ['partition-table', '0x8000', 3072, 2]
  ].map(([role, offset, size, seed]) => {
    const data = bytes(size, seed);
    const file = `prg32-firmware-v1.8.0-esp32c6-breadboard1-${role}.bin`;
    downloads.set(file, data);
    return { role, offset, file, size, sha256: sha(data) };
  });
  const manifest = {
    format: 'prg32-firmware-release-1.0', chip: 'esp32c6', version: 'v1.8.0',
    abi: { major: 1, minor: 8, hash: '0x71b93e23' },
    flash: { flash_mode: 'dio', flash_size: '4MB', flash_freq: '80m' },
    preserves: ['nvs', 'cart0'],
    profiles: [{ name: 'breadboard1', description: 'First breadboard', parts }]
  };
  return { manifest, downloads };
}

test('a good manifest has no problems', () => {
  assert.deepEqual(manifestProblems(release().manifest), []);
});

test('another format or chip is refused', () => {
  const { manifest } = release();
  assert.match(manifestProblems({ ...manifest, format: 'prg32-firmware-release-2.0' })[0], /format/);
  assert.match(manifestProblems({ ...manifest, chip: 'esp32s3' })[0], /esp32s3/);
  assert.match(manifestProblems({ ...manifest, profiles: [] })[0], /no pin profiles/);
});

test('a part outside its place (over NVS or the cartridges) is refused', () => {
  for (const [role, offset, size] of [['app', '0x9000', 100], ['app', '0x10000', 0x200001], ['partition-table', '0x8000', 0x1001]]) {
    const { manifest } = release();
    const part = manifest.profiles[0].parts.find(item => item.role === role);
    Object.assign(part, { offset, size });
    assert.ok(manifestProblems(manifest).some(problem => /outside its place/.test(problem)), role + ' ' + offset);
  }
  assert.equal(PART_PLACES.app.end, 0x210000);
  assert.equal(PART_PLACES['partition-table'].end, 0x9000);
});

test('a profile must have exactly its three parts', () => {
  const { manifest } = release();
  manifest.profiles[0].parts.pop();
  assert.match(manifestProblems(manifest)[0], /exactly a bootloader/);
});

test('parts are written in offset order, each at its own address, without erasing', async () => {
  const { manifest, downloads } = release();
  const profile = findProfile(manifest, 'breadboard1');
  assert.deepEqual(orderedParts(profile).map(part => part.offset), ['0x0', '0x8000', '0x10000']);
  const images = await verifiedImages(profile, downloads);
  const options = writeFlashOptions(manifest, images, () => {});
  assert.deepEqual(options.fileArray.map(item => item.address), [0x0, 0x8000, 0x10000]);
  assert.ok(options.fileArray.every(item => item.data instanceof Uint8Array));
  assert.equal(options.eraseAll, false);
  // Written exactly as released and checked: esptool-js must not rewrite the bootloader header.
  assert.deepEqual([options.flashMode, options.flashFreq, options.flashSize], ['keep', 'keep', 'keep']);
});

test('a part with another SHA-256 or size is refused before anything is written', async () => {
  const { manifest, downloads } = release();
  const profile = manifest.profiles[0];
  const file = profile.parts[1].file;
  const changed = new Uint8Array(downloads.get(file));
  changed[10] ^= 1;
  downloads.set(file, changed);
  await assert.rejects(verifiedImages(profile, downloads), error => error instanceof FirmwareError && error.code === 'checksum_mismatch' && error.values.file === file);
  downloads.set(file, changed.slice(1));
  await assert.rejects(verifiedImages(profile, downloads), error => error.code === 'wrong_size');
  downloads.delete(file);
  await assert.rejects(verifiedImages(profile, downloads), error => error.code === 'missing_part');
});

test('sha256Hex matches Node', async () => {
  const data = bytes(1000, 7);
  assert.equal(await sha256Hex(data), sha(data));
});

test('progress runs from 0 to 100 over all parts by their size', async () => {
  const { manifest, downloads } = release();
  const images = await verifiedImages(manifest.profiles[0], downloads);
  assert.equal(overallProgress(images, 0, 0, 100), 0);
  assert.equal(overallProgress(images, 2, 100, 100), 100);
  const middle = overallProgress(images, 1, 50, 100);
  assert.ok(middle > 0 && middle < 100);
});

test('offsets and versions are read the way the manifest and HELLO write them', () => {
  assert.equal(parseOffset('0x10000'), 0x10000);
  assert.equal(parseOffset(32768), 32768);
  assert.ok(Number.isNaN(parseOffset('0x1g')));
  assert.ok(sameVersion('v1.8.0', 'v1.8.0'));
  assert.ok(sameVersion('1.8.0', 'v1.8.0'));
  assert.ok(!sameVersion('v1.8.0-dirty', 'v1.8.0'));
  assert.ok(!sameVersion('', 'v1.8.0'));
});
