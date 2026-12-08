// A pretend esptool-js, for tests only: served in place of
// static/vendor/esptool-js/0.7.0/bundle.js by tests/test_firmware_browser.py.
//
// Playwright cannot drive a real ESP32-C6 ROM bootloader, so this module offers the
// same calls the Firmware page uses (Transport, ESPLoader.main/eraseFlash/writeFlash/after)
// and records them in window.__fakeEsptool. It opens and closes the Web Serial port like
// the real library, so a port the page still held would make it fail. After writeFlash
// the pretend PRG32 behind Web Serial (tests/js/fake_prg32_serial.js) reports the new
// firmware version in HELLO, as a board does after its reset.
const record = window.__fakeEsptool = {
  transports: 0, mainModes: [], erased: 0, written: [], options: null, after: [], disconnected: 0, progress: []
};
const settings = () => window.__fakeEsptoolOptions || {};

async function sha256(data) {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
  return Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('');
}

export class Transport {
  constructor(device) {
    this.device = device;
    record.transports += 1;
  }

  async connect(baudRate = 115200) {
    await this.device.open({ baudRate });
  }

  async disconnect() {
    record.disconnected += 1;
    await this.device.close();
  }
}

export class ESPLoader {
  constructor(options) {
    this.transport = options.transport;
    this.terminal = options.terminal;
    record.baudrate = options.baudrate;
  }

  async main(mode = 'default_reset') {
    record.mainModes.push(mode);
    await this.transport.connect(115200);
    if (settings().failMain) throw new Error('Failed to connect with the device');
    const chip = settings().chip || 'ESP32-C6 (QFN40) (revision v0.1)';
    this.terminal.writeLine('Chip is ' + chip);
    return chip;
  }

  async eraseFlash() {
    record.erased += 1;
  }

  async writeFlash(options) {
    record.options = { flashMode: options.flashMode, flashFreq: options.flashFreq, flashSize: options.flashSize,
      eraseAll: options.eraseAll, compress: options.compress };
    for (let index = 0; index < options.fileArray.length; index += 1) {
      const item = options.fileArray[index];
      if (!(item.data instanceof Uint8Array)) throw new Error(`File ${index + 1} data must be a Uint8Array`);
      record.written.push({ address: item.address, size: item.data.length, sha256: await sha256(item.data) });
      options.reportProgress(index, 0, item.data.length);
      options.reportProgress(index, item.data.length, item.data.length);
      record.progress.push(Number(document.querySelector('#firmwareProgress').getAttribute('aria-valuenow')));
    }
    const serial = window.__fakeSerial;
    if (serial && settings().newFirmware) serial.port.device.hello.firmware = settings().newFirmware;
  }

  async after(mode, _usbOtg, sequence) {
    record.after.push(sequence ? mode + ' ' + sequence : mode);
  }
}
