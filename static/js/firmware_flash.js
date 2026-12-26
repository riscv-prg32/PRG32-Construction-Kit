// The Firmware page (docs/firmware.md): choose a PRG32 firmware release and a pin profile,
// download and check its parts, and write them to an ESP32-C6 or ESP32-P4 over Web Serial. Each
// profile names its chip (release format 1.1); the browser's port chooser offers that chip's USB
// device only, and the chip esptool-js reports must be the profile's before anything is written.
//
// The release files come from the kit's own server (prg32_construction_kit/firmware.py): GitHub's
// download servers do not let a page read them. The board is written by Espressif's esptool-js
// (static/vendor, no CDN), which talks to the chip's ROM bootloader and uses its own reset
// sequence; this page never changes the DTR and RTS lines itself. Each part is written at its own
// offset only, so Wi-Fi settings, calibration, cartridges and scores stay on the board; the whole
// flash is erased only when the person ticks the full erase and confirms it.
// Contract: PRG32 docs/usage/firmware_releases.md and docs/software/web_usb_deployment.md.
import { ESPLoader, Transport } from '../vendor/esptool-js/0.7.0/bundle.js';
import { ProtocolSession } from './prg32_usb_protocol.js';
import {
  CHIPS, FLASH_BAUD, FirmwareError, chipMatches, findProfile, manifestProblems, orderedParts, overallProgress,
  profileChip, profileUsbFilters, sameVersion, usbFilters, verifiedImages, writeFlashOptions
} from './prg32_firmware.js';

const $release = $('#firmwareRelease');
const $prereleases = $('#firmwarePrereleases');
const $releaseInfo = $('#firmwareReleaseInfo');
const $profile = $('#firmwareProfile');
const $description = $('#firmwareProfileDescription');
const $warning = $('#firmwareWarning');
const $warningConfirm = $('#firmwareWarningConfirm');
const $note = $('#firmwareNote');
const $parts = $('#firmwareParts');
const $download = $('#firmwareDownload');
const $eraseAll = $('#firmwareEraseAll');
const $eraseConfirm = $('#firmwareEraseConfirm');
const $flash = $('#firmwareFlash');
const $check = $('#firmwareCheck');
const $status = $('#firmwareStatus');
const $log = $('#firmwareLog');
const $progress = $('#firmwareProgress');

const state = {
  releases: [],
  manifest: null,          // the checked manifest of the chosen release
  downloads: new Map(),    // file -> Uint8Array, for the chosen release
  verified: '',            // "<tag> <profile>" whose parts were downloaded and matched
  busy: false
};

// esptool-js's reset words: D/R set DTR/RTS (1 on, 0 off), W waits that many milliseconds.
const RESTART_SEQUENCE = 'D0|R1|W200|R0';
// A board needs a moment after its reset before its firmware answers HELLO.
const BOOT_WAIT_MS = 2500;
const HELLO_ATTEMPTS = 3;

function webSerialAvailable() {
  return Boolean(window.isSecureContext && navigator.serial);
}

function chosenProfile() {
  return state.manifest ? findProfile(state.manifest, $profile.val()) : null;
}

// The chip of a profile ('esp32c6', 'esp32p4') and its name as people read it.
function chipOf(profile) {
  return profileChip(state.manifest, profile);
}

function chipLabel(chip) {
  return CHIPS[chip] ? CHIPS[chip].label : String(chip);
}

function ready() {
  const supported = webSerialAvailable();
  const profile = chosenProfile();
  $('#firmwareUnsupported').toggleClass('d-none', supported);
  const warned = !profile || !profile.warning || $warningConfirm.is(':checked');
  const eraseOk = !$eraseAll.is(':checked') || $eraseConfirm.is(':checked');
  const verified = Boolean(profile) && state.verified === state.manifest.version + ' ' + profile.name;
  $download.prop('disabled', state.busy || !profile);
  $flash.prop('disabled', state.busy || !supported || !verified || !warned || !eraseOk);
  $check.prop('disabled', state.busy || !supported);
  $release.add($profile).add($prereleases).add('#firmwareRefresh').prop('disabled', state.busy);
  $eraseAll.add($eraseConfirm).add($warningConfirm).prop('disabled', state.busy);
  $('#firmwareEraseWarning').toggleClass('d-none', !$eraseAll.is(':checked'));
  $('#firmwareFlashLabel').text(profile
    ? tr('js.firmware.flash_named', 'Connect and flash {version} ({profile})', { version: state.manifest.version, profile: profile.name })
    : tr('js.firmware.flash', 'Connect and flash'));
}

function appendLog(text) {
  $log.removeClass('d-none').text(($log.text() + String(text) + '\n').slice(-16000));
}

function setProgress(percent) {
  const value = Math.max(0, Math.min(100, Math.round(percent)));
  $progress.removeClass('d-none').attr('aria-valuenow', value).find('.progress-bar').css('width', value + '%');
}

function say(text, kind = '') {
  $status.empty().append($('<span>').addClass(kind ? 'text-' + kind : '').text(text));
}

function sizeText(bytes) {
  return bytes >= 1024 * 1024 ? (bytes / 1024 / 1024).toFixed(2) + ' MiB' : (bytes / 1024).toFixed(1) + ' KiB';
}

// --- the release list and the manifest --------------------------------------------------------

async function loadReleases(refresh = false) {
  state.busy = true;
  ready();
  $release.empty().append($('<option value="">').text(tr('js.firmware.loading', 'Looking for firmware releases…')));
  try {
    const query = new URLSearchParams();
    if ($prereleases.is(':checked')) query.set('prereleases', '1');
    if (refresh) query.set('refresh', '1');
    const data = await Kit.api('/api/firmware/releases?' + query.toString());
    state.releases = data.releases || [];
    $release.empty();
    if (!state.releases.length) {
      $release.append($('<option value="">').text(tr('js.firmware.no_releases', 'No firmware release was found.')));
    }
    for (const item of state.releases) {
      const abi = item.abi ? tr('js.firmware.abi', 'ABI {major}.{minor}', { major: item.abi.major, minor: item.abi.minor }) : '';
      const parts = [item.tag, abi, item.published, item.prerelease ? tr('js.firmware.prerelease', 'pre-release') : ''];
      const option = $('<option>').val(item.tag).text(parts.filter(Boolean).join(' · '));
      if (item.problem) option.prop('disabled', true).text(item.tag + ' · ' + tr('js.firmware.unusable', 'cannot be used'));
      $release.append(option);
    }
    const first = state.releases.find(item => !item.problem);
    $release.val(first ? first.tag : '');
    if (data.stale) say(tr('js.firmware.stale', 'The release list could not be refreshed; this is the last one the kit saw.'), 'warning');
  } catch (error) {
    $release.empty().append($('<option value="">').text(tr('js.firmware.no_releases', 'No firmware release was found.')));
    say(error.message, 'danger');
    state.busy = false;
    ready();
    return;
  }
  try {
    await loadManifest();
  } catch (error) {
    say(error.message, 'danger');      // the list stays: another release can still be chosen
  } finally {
    state.busy = false;
    ready();
  }
}

function showReleaseInfo() {
  const item = state.releases.find(release => release.tag === $release.val());
  if (!item) { $releaseInfo.text(''); return; }
  if (item.problem) { $releaseInfo.text(Kit.serverMessage(item.problem, item.problem.error)); return; }
  const abi = item.abi || {};
  $releaseInfo.text(tr('js.firmware.release_info', '{name}, published {published}. Cartridge ABI {major}.{minor} ({hash}), commit {commit}.', {
    name: item.name, published: item.published || '-', major: abi.major, minor: abi.minor, hash: abi.hash || '-',
    commit: (item.commit || '-').slice(0, 12)
  }));
}

async function loadManifest() {
  state.manifest = null;
  state.downloads = new Map();
  state.verified = '';
  showReleaseInfo();
  $profile.empty().append($('<option value="">').text(tr('js.firmware.choose_profile', 'Choose the pin profile of your board')));
  showProfile();
  const tag = $release.val();
  if (!tag) return;
  const data = await Kit.api('/api/firmware/releases/' + encodeURIComponent(tag));
  const problems = manifestProblems(data.manifest);
  if (problems.length) throw new Error(tr('js.firmware.bad_manifest', 'This firmware release cannot be used: {detail}.', { detail: problems.join('; ') }));
  state.manifest = data.manifest;
  state.filesBase = data.files;
  for (const profile of state.manifest.profiles) {
    const label = [profile.name, chipLabel(chipOf(profile)), profile.description].filter(Boolean).join(' · ');
    $profile.append($('<option>').val(profile.name).text(label));
  }
  // No profile is chosen for the person: the wrong one can make the board unreachable over USB.
  $profile.val('');
  showProfile();
}

function showProfile() {
  const profile = chosenProfile();
  $description.text(profile ? profile.description : '');
  // A note is shown and needs no confirmation; a warning asks (PRG32 format 1.1 host rules).
  $note.toggleClass('d-none', !(profile && profile.note));
  $('#firmwareNoteText').text(profile && profile.note ? profile.note : '');
  $warning.toggleClass('d-none', !(profile && profile.warning));
  $('#firmwareWarningText').text(profile && profile.warning ? profile.warning : '');
  $warningConfirm.prop('checked', false);
  $parts.empty();
  if (profile) {
    const verified = state.verified === state.manifest.version + ' ' + profile.name;
    for (const part of orderedParts(profile)) {
      $parts.append($('<tr>').attr('data-file', part.file).append(
        $('<td>').append($('<code>').text(part.offset)),
        $('<td>').text(part.role),
        $('<td>').text(sizeText(part.size)),
        $('<td class="part-check">').text(verified ? tr('js.firmware.part_ok', 'SHA-256 matches') : '-')));
    }
  }
  ready();
}

// --- download and check ----------------------------------------------------------------------

async function downloadParts() {
  const profile = chosenProfile();
  if (!profile) return;
  state.busy = true;
  state.verified = '';
  ready();
  setProgress(0);
  try {
    const parts = orderedParts(profile);
    for (let index = 0; index < parts.length; index += 1) {
      const part = parts[index];
      const row = $parts.find(`tr[data-file="${CSS.escape(part.file)}"] .part-check`);
      row.text(tr('js.firmware.part_downloading', 'downloading…'));
      say(tr('js.firmware.downloading', 'Downloading {file}…', { file: part.file }));
      if (!state.downloads.has(part.file)) {
        const bytes = await Kit.api(state.filesBase + encodeURIComponent(part.file));
        if (!(bytes instanceof ArrayBuffer)) throw new Error(tr('js.firmware.download_failed', '{file} could not be downloaded.', { file: part.file }));
        state.downloads.set(part.file, new Uint8Array(bytes));
      }
      setProgress(((index + 1) * 100) / parts.length);
    }
    // Every part against the manifest's size and SHA-256, in this browser.
    try {
      await verifiedImages(profile, state.downloads);
    } catch (error) {
      if (error.values && error.values.file) state.downloads.delete(error.values.file);
      throw error;
    }
    $parts.find('.part-check').text(tr('js.firmware.part_ok', 'SHA-256 matches'));
    state.verified = state.manifest.version + ' ' + profile.name;
    say(tr('js.firmware.downloaded', 'All parts of {version} for {profile} match their SHA-256. You can flash them now.',
      { version: state.manifest.version, profile: profile.name }), 'success');
  } catch (error) {
    $parts.find('.part-check').text('-');
    say(firmwareMessage(error), 'danger');
  } finally {
    state.busy = false;
    ready();
  }
}

function firmwareMessage(error) {
  if (error instanceof FirmwareError) {
    if (error.code === 'checksum_mismatch') {
      return tr('js.firmware.checksum_mismatch', '{file} does not match the SHA-256 in the release manifest. Nothing was written; download it again.', error.values);
    }
    if (error.code === 'wrong_size') {
      return tr('js.firmware.wrong_size', '{file} has {size} bytes, but the release says {expected}. Nothing was written; download it again.', error.values);
    }
    return tr('js.firmware.missing_part', '{file} was not downloaded. Press Download and check first.', error.values);
  }
  return error && error.message ? error.message : String(error);
}

// --- talking to the board ------------------------------------------------------------------------

function serialMessage(error, phase, chip = 'esp32c6') {
  const name = error && error.name;
  if (name === 'NotFoundError') return tr('js.firmware.cancelled', 'No USB device was selected; nothing was written.');
  if (phase === 'opening' && (name === 'NetworkError' || name === 'InvalidStateError')) {
    return tr('js.firmware.busy', 'The USB port is busy. Close the Deploy page, serial monitors and other programs that use the PRG32, then try again.');
  }
  if (name === 'SecurityError') return tr('js.firmware.blocked', 'The browser blocked USB access on this page. Open it over HTTPS or as localhost.');
  if (phase === 'connecting') {
    return tr('js.firmware.no_bootloader', 'The {chip} bootloader did not answer ({detail}). Nothing was written. Hold BOOT, press and release RESET, release BOOT, then try again.',
      { chip: chipLabel(chip), detail: error && error.message ? error.message : String(error) });
  }
  if (phase === 'writing') {
    return tr('js.firmware.write_failed', 'Writing stopped ({detail}). The board may not start until it is flashed again: try again, or hold BOOT and press RESET first.',
      { detail: error && error.message ? error.message : String(error) });
  }
  return firmwareMessage(error);
}

// Only one program can hold the port. A prg32-io-1.0 session of this page is always closed
// after use; a port still open here is closed before esptool-js opens it.
async function releasePort(port) {
  if (port && (port.readable || port.writable)) {
    try { await port.close(); } catch (_error) { /* already closed */ }
  }
}

async function readVersion(port) {
  const session = new ProtocolSession(port);
  try {
    await session.open();
    return await session.hello();
  } finally {
    await session.close();
  }
}

// Ports this page may already use whose USB device is one of `filters`.
async function allowedPorts(filters) {
  return (await navigator.serial.getPorts()).filter(port => {
    const info = port.getInfo ? port.getInfo() : {};
    return filters.some(filter => info.usbVendorId === filter.usbVendorId && info.usbProductId === filter.usbProductId);
  });
}

// The board's port: the one allowed port of that USB device, else the browser's chooser offering
// only that device (the USB Serial/JTAG of an ESP32-C6 or an Olimex ESP32-P4-PC, an ESP32-P4 DEV-KIT's CH343). Called before any
// other await of the click, so the click still counts as the gesture Web Serial needs.
async function choosePortFor(filters) {
  const allowed = await allowedPorts(filters);
  if (allowed.length === 1) return allowed[0];
  return navigator.serial.requestPort({ filters });
}

async function authorizedPrg32(previous, filters) {
  const ports = await allowedPorts(filters);
  return ports.includes(previous) ? previous : (ports.length === 1 ? ports[0] : null);
}

function choosePortMessage(filters) {
  const bridge = usbFilters('esp32p4')[0];
  return filters.length === 1 && filters[0].usbVendorId === bridge.usbVendorId
    ? tr('js.firmware.choose_port_uart', 'Choose the USB-UART device of the ESP32-P4 DEV-KIT (WCH CH343).')
    : tr('js.firmware.choose_port', 'Choose the PRG32 USB device (the connector labelled USB).');
}

function wait(milliseconds) {
  return new Promise(resolve => setTimeout(resolve, milliseconds));
}

// After the reset, ask the new firmware who it is (HELLO); without an answer, ask for RESET.
async function confirmVersion(port, expected, filters) {
  say(tr('js.firmware.asking', 'Asking the PRG32 for its firmware version…'));
  for (let attempt = 0; attempt < HELLO_ATTEMPTS; attempt += 1) {
    await wait(BOOT_WAIT_MS);
    const current = await authorizedPrg32(port, filters);
    if (!current) continue;
    try {
      const hello = await readVersion(current);
      appendLog('HELLO: firmware ' + (hello.firmware || '?') + ', protocol ' + (hello.protocol || '?'));
      if (sameVersion(hello.firmware, expected)) {
        say(tr('js.firmware.done', 'Done. The PRG32 now runs firmware {version}.', { version: hello.firmware }), 'success');
      } else {
        say(tr('js.firmware.other_version', 'Written, but the PRG32 reports firmware {reported} instead of {version}. Press RESET once and read the version again.',
          { reported: hello.firmware || '?', version: expected }), 'warning');
      }
      return;
    } catch (error) {
      appendLog('HELLO: ' + (error && error.message ? error.message : String(error)));
    }
  }
  say(tr('js.firmware.press_reset', 'Written. Press RESET once on the board: it may still be in its bootloader. Then press Read the firmware version.'), 'success');
}

async function flashFirmware() {
  const profile = chosenProfile();
  const manifest = state.manifest;
  if (!profile || state.verified !== manifest.version + ' ' + profile.name) return;
  if (profile.warning && !$warningConfirm.is(':checked')) return;
  const eraseAll = $eraseAll.is(':checked');
  if (eraseAll && !$eraseConfirm.is(':checked')) return;
  const chip = chipOf(profile);
  if (!CHIPS[chip]) return;
  const filters = profileUsbFilters(chip, profile.name);
  state.busy = true;
  ready();
  $log.text('').addClass('d-none');
  setProgress(0);
  let phase = 'opening';
  let transport = null;
  let port = null;
  try {
    say(choosePortMessage(filters));
    // choosePortFor() runs before any other await, so the click still counts as the user gesture.
    port = await choosePortFor(filters);
    await releasePort(port);
    // Checked again right before writing: exactly the bytes the manifest names.
    const images = await verifiedImages(profile, state.downloads);
    appendLog('Firmware ' + manifest.version + ', profile ' + profile.name + ' (' + chipLabel(chip) + '), ABI '
      + manifest.abi.major + '.' + manifest.abi.minor);
    for (const image of images) appendLog('  0x' + image.offset.toString(16) + '  ' + image.part.role + '  ' + image.part.file + '  SHA-256 OK');
    appendLog(eraseAll ? 'Full erase: Wi-Fi settings, calibration, cartridges and scores are deleted.'
      : 'Kept on the board: ' + (manifest.preserves || []).join(', '));

    phase = 'connecting';
    say(tr('js.firmware.connecting', 'Starting the {chip} bootloader…', { chip: chipLabel(chip) }));
    transport = new Transport(port, false);
    const terminal = { clean() {}, writeLine(text) { appendLog(text); }, write(text) { appendLog(text); } };
    const loader = new ESPLoader({ transport, baudrate: FLASH_BAUD, terminal, debugLogging: false });
    // esptool-js's own reset sequence (USB Serial/JTAG on the ESP32-C6 and the Olimex ESP32-P4-PC, the DTR/RTS auto-reset of
    // the DEV-KIT's USB-UART bridge on the ESP32-P4) puts the chip into its ROM bootloader.
    const reported = await loader.main('default_reset');
    appendLog('Chip: ' + reported);
    phase = 'identified';            // the bootloader answered: a refusal now is not "did not answer"
    if (!chipMatches(reported, chip)) {
      throw new Error(tr('js.firmware.wrong_chip', 'This board is a {chip}, not an {expected}. Nothing was written.',
        { chip: reported, expected: chipLabel(chip) }));
    }

    phase = 'writing';
    if (eraseAll) {
      say(tr('js.firmware.erasing', 'Erasing the whole flash…'));
      await loader.eraseFlash();
    }
    say(tr('js.firmware.writing', 'Writing {version} ({profile})…', { version: manifest.version, profile: profile.name }));
    await loader.writeFlash(writeFlashOptions(manifest, images, (index, written, total) => setProgress(overallProgress(images, index, written, total))));
    setProgress(100);
    // esptool-js 0.7.0's 'hard_reset' only releases RTS (it never asserts it first), so the
    // chip stays in the flasher and needs a RESET by hand. Its custom sequence gives a whole
    // pulse instead: DTR off (no boot strap), RTS on (EN low, the chip held in reset) for
    // 200 ms, RTS off: the new firmware starts. Same lines, still set by esptool-js.
    await loader.after('custom_reset', undefined, RESTART_SEQUENCE);
    // The reset may already have taken the port away; the next HELLO opens it again.
    try { await transport.disconnect(); } catch (_error) { /* the board restarted */ }
    transport = null;
    phase = 'checking';
    await confirmVersion(port, manifest.version, filters);
  } catch (error) {
    const message = phase === 'checking' ? firmwareMessage(error) : serialMessage(error, phase, chip);
    say(message, 'danger');
    appendLog(message);
  } finally {
    if (transport) {
      try { await transport.disconnect(); } catch (_error) { /* the port is gone */ }
    }
    state.busy = false;
    ready();
  }
}

async function readFirmwareVersion() {
  state.busy = true;
  ready();
  let phase = 'opening';
  // The chosen profile's chip, else any board the page knows (an ESP32-C6 or an ESP32-P4 DEV-KIT).
  const profile = chosenProfile();
  const filters = profile ? profileUsbFilters(chipOf(profile), profile.name) : usbFilters();
  try {
    say(choosePortMessage(filters));
    const port = await choosePortFor(filters);
    phase = 'open';
    say(tr('js.firmware.asking', 'Asking the PRG32 for its firmware version…'));
    const hello = await readVersion(port);
    const runtime = hello.runtime || {};
    appendLog('HELLO: ' + JSON.stringify({ firmware: hello.firmware, target: hello.target, protocol: hello.protocol }));
    // cart_abi_major/minor are the cartridge binary format (PRG32_CART_ABI_*, 1.1 on v1.9.0), not the
    // SDK ABI the release list shows (1.17): call it the format, or 1.1 next to 1.17 reads as a mismatch.
    say(tr('js.firmware.version', 'This PRG32 runs firmware {version} (cartridge format {major}.{minor}).', {
      version: hello.firmware || '?', major: runtime.cart_abi_major ?? '?', minor: runtime.cart_abi_minor ?? '?'
    }), 'success');
  } catch (error) {
    if (phase === 'open') {
      say(tr('js.firmware.no_answer', 'The PRG32 did not answer ({detail}). Press RESET once and try again; firmware older than October 2026 cannot tell its version over USB.',
        { detail: error && error.message ? error.message : String(error) }), 'danger');
    } else {
      say(serialMessage(error, phase), 'danger');
    }
  } finally {
    state.busy = false;
    ready();
  }
}

$release.on('change', async () => {
  state.busy = true;
  ready();
  try { await loadManifest(); } catch (error) { say(error.message, 'danger'); } finally { state.busy = false; ready(); }
});
$prereleases.on('change', () => loadReleases(false));
$('#firmwareRefresh').on('click', () => loadReleases(true));
$profile.on('change', () => { $eraseAll.prop('checked', false); $eraseConfirm.prop('checked', false); showProfile(); });
$warningConfirm.on('change', ready);
$eraseAll.on('change', () => { $eraseConfirm.prop('checked', false); ready(); });
$eraseConfirm.on('change', ready);
$download.on('click', downloadParts);
$flash.on('click', flashFirmware);
$check.on('click', readFirmwareVersion);
ready();
loadReleases(false);
