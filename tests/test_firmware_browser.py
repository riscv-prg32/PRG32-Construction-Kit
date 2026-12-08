"""The Firmware page in a real browser: choose, download, check and flash a PRG32 release.

Behind it: the kit's server (firmware.py) with GitHub replaced by tests/fake_firmware.py on the
loopback address, navigator.serial replaced by tests/js/fake_prg32_serial.js (a pretend PRG32,
which answers HELLO after flashing), and esptool-js's bundle replaced by
tests/js/fake_esptool_bundle.js, which records what would have been written. Playwright cannot
drive a real ROM bootloader or press the browser's port chooser; everything else is real: the
page, firmware_flash.js, prg32_firmware.js, prg32_usb_protocol.js, the Content Security Policy,
the translations, and the SHA-256 checks.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import make_app
from fake_firmware import FakeGitHub, kit_config
from test_accounts_browser import serious
from test_browser_offline import Recorder, browser, sign_in, wait_until  # noqa: F401 - fixtures

ROOT = Path(__file__).resolve().parent.parent
FAKE_SERIAL = (ROOT / "tests" / "js" / "fake_prg32_serial.js").read_text(encoding="utf-8")
FAKE_ESPTOOL = (ROOT / "tests" / "js" / "fake_esptool_bundle.js").read_text(encoding="utf-8")
BUNDLE = "**/static/vendor/esptool-js/0.7.0/bundle.js"


@pytest.fixture(scope="module")
def firmware_kit(tmp_path_factory):
    from werkzeug.serving import make_server

    github = FakeGitHub().start()
    github.add_release("v1.7.0", abi=(1, 7), published="2026-10-01")
    manifest, files = github.add_release("v1.8.0", published="2026-11-07")
    app = make_app(tmp_path_factory.mktemp("firmware-kit"), **kit_config(github))
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}", github=github, manifest=manifest, files=files)
    server.shutdown()
    github.stop()


@pytest.fixture(scope="module")
def firmware_kit_1_1(tmp_path_factory):
    """A kit whose newest release is like PRG32 v1.9.0: both manifests, an ESP32-P4 profile."""
    from werkzeug.serving import make_server

    github = FakeGitHub().start()
    github.add_release("v1.8.0", published="2026-11-07")
    manifest, files = github.add_release_1_1("v1.9.0", published="2026-12-07")
    app = make_app(tmp_path_factory.mktemp("firmware-kit-1-1"), **kit_config(github))
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}", github=github, manifest=manifest, files=files)
    server.shutdown()
    github.stop()


def firmware_page(browser, kit, esptool=None, **serial):  # noqa: F811
    # Service workers are blocked so the pretend esptool-js is the one the page loads.
    context = browser.new_context(viewport={"width": 1280, "height": 1000}, service_workers="block")
    context.add_init_script(FAKE_SERIAL + f"\nwindow.__fakeSerial = installFakeSerial(navigator, {json.dumps(serial)});"
                            + f"\nwindow.__fakeEsptoolOptions = {json.dumps(esptool or {'newFirmware': 'v1.8.0'})};")
    context.route(BUNDLE, lambda route: route.fulfill(status=200, content_type="text/javascript", body=FAKE_ESPTOOL))
    record = Recorder(context, kit.url)
    page = record.watch(context.new_page())
    sign_in(page, kit.url)
    page.goto(f"{kit.url}/firmware")
    wait_until(page, "document.querySelector('#firmwareProfile option[value=\"breadboard1\"]') !== null")
    if page.is_visible("#storageNotice"):
        page.click("#storageNoticeOk")            # the storage note sits over the page until read
    return context, record, page


def choose(page, profile: str):
    page.select_option("#firmwareProfile", profile)
    assert page.is_disabled("#firmwareFlash")
    page.click("#firmwareDownload")
    wait_until(page, "document.querySelector('#firmwareStatus .text-success, #firmwareStatus .text-danger') !== null")


def profile_parts(kit, name: str) -> list[dict]:
    return next(item for item in kit.manifest["profiles"] if item["name"] == name)["parts"]


def esptool(page, field: str):
    return page.evaluate(f"window.__fakeEsptool.{field}")


def test_a_teacher_flashes_breadboard1_and_the_board_reports_the_new_version(browser, firmware_kit):  # noqa: F811
    context, record, page = firmware_page(browser, firmware_kit)
    options = page.eval_on_selector_all("#firmwareRelease option", "items => items.map(item => item.textContent)")
    assert options[0].startswith("v1.8.0 · ABI 1.8 · 2026-11-07") and options[1].startswith("v1.7.0 · ABI 1.7")
    assert "Cartridge ABI 1.8 (0x71b93e23)" in page.text_content("#firmwareReleaseInfo")
    assert page.input_value("#firmwareProfile") == ""          # no profile is chosen for the teacher
    choose(page, "breadboard1")
    assert page.text_content("#firmwareStatus") == ("All parts of v1.8.0 for breadboard1 match their SHA-256. "
                                                    "You can flash them now.")
    assert page.eval_on_selector_all("#firmwareParts code", "items => items.map(item => item.textContent)") == [
        "0x0", "0x8000", "0x10000"]
    assert page.text_content("#firmwareFlashLabel") == "Connect and flash v1.8.0 (breadboard1)"
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus .text-success') !== null && "
                     "document.querySelector('#firmwareStatus').textContent.startsWith('Done')", timeout=30)
    assert page.text_content("#firmwareStatus") == "Done. The PRG32 now runs firmware v1.8.0."

    parts = profile_parts(firmware_kit, "breadboard1")
    written = esptool(page, "written")
    assert [item["address"] for item in written] == [0x0, 0x8000, 0x10000]
    assert [item["sha256"] for item in written] == [part["sha256"] for part in parts]
    assert esptool(page, "options") == {"flashMode": "keep", "flashFreq": "keep", "flashSize": "keep",
                                        "eraseAll": False, "compress": True}
    assert esptool(page, "erased") == 0 and esptool(page, "mainModes") == ["default_reset"]
    assert esptool(page, "after") == ["custom_reset D0|R1|W200|R0"] and esptool(page, "baudrate") == 460800
    assert esptool(page, "progress")[-1] == 100 and page.get_attribute("#firmwareProgress", "aria-valuenow") == "100"
    device = "window.__fakeSerial.port.device"
    assert page.evaluate(f"{device}.requests") == [0x01]     # only HELLO went to the firmware
    assert page.evaluate(f"{device}.setSignalsCalls") == 0
    assert page.evaluate(f"{device}.opened") == page.evaluate(f"{device}.closed") == 2
    assert "Kept on the board: nvs, phy_init, cart0" in page.text_content("#firmwareLog")
    assert record.third_party() == [] and record.csp_violations() == [] and serious(page) == []
    assert not [url for url in record.requests if "github" in url]
    context.close()


def test_pcb1_shows_its_warning_and_needs_a_confirmation(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit)
    page.select_option("#firmwareProfile", "pcb1")
    assert page.is_visible("#firmwareWarning") and "GPIO13" in page.text_content("#firmwareWarningText")
    choose(page, "pcb1")
    assert page.is_disabled("#firmwareFlash")
    page.check("#firmwareWarningConfirm")
    assert not page.is_disabled("#firmwareFlash")
    page.select_option("#firmwareProfile", "breadboard1")
    assert not page.is_visible("#firmwareWarning")
    page.select_option("#firmwareProfile", "pcb1")
    assert not page.is_checked("#firmwareWarningConfirm")      # asked again every time
    context.close()


def test_a_full_erase_must_be_confirmed_and_is_the_only_erase(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit)
    choose(page, "breadboard2")
    assert not page.is_visible("#firmwareEraseWarning")
    page.check("#firmwareEraseAll")
    assert page.is_visible("#firmwareEraseWarning") and "ALL eight cartridges" in page.text_content("#firmwareEraseWarning")
    assert page.is_disabled("#firmwareFlash")
    page.check("#firmwareEraseConfirm")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus').textContent.startsWith('Done')", timeout=30)
    assert esptool(page, "erased") == 1 and esptool(page, "options")["eraseAll"] is False
    assert [item["sha256"] for item in esptool(page, "written")] == [
        part["sha256"] for part in profile_parts(firmware_kit, "breadboard2")]
    context.close()


def test_a_part_changed_on_the_way_is_refused_in_the_browser(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit)
    name = "prg32-firmware-v1.8.0-esp32c6-breadboard1-app.bin"
    changed = bytearray(firmware_kit.files[name])
    changed[100] ^= 0xFF
    context.route(f"**/api/firmware/releases/v1.8.0/files/{name}",
                  lambda route: route.fulfill(status=200, content_type="application/octet-stream", body=bytes(changed)))
    choose(page, "breadboard1")
    assert page.text_content("#firmwareStatus") == (
        f"{name} does not match the SHA-256 in the release manifest. Nothing was written; download it again.")
    assert page.is_disabled("#firmwareFlash")
    assert page.evaluate("window.__fakeEsptool.transports") == 0
    context.close()


def test_a_bootloader_that_does_not_answer_writes_nothing(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit, esptool={"failMain": True}, authorized=True)
    choose(page, "breadboard1")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus .text-danger') !== null", timeout=30)
    message = page.text_content("#firmwareStatus")
    assert message.startswith("The ESP32-C6 bootloader did not answer (Failed to connect with the device). Nothing was written.")
    assert esptool(page, "written") == [] and esptool(page, "erased") == 0
    assert page.evaluate("window.__fakeSerial.requestPortFilters") is None    # the allowed PRG32 was reused
    assert page.evaluate("window.__fakeSerial.port.readable === null")     # esptool-js let the port go
    assert not page.is_disabled("#firmwareFlash")
    context.close()


def test_another_chip_is_never_written(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit, esptool={"chip": "ESP32-C3 (QFN32)"})
    choose(page, "breadboard1")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus .text-danger') !== null", timeout=30)
    assert page.text_content("#firmwareStatus") == "This board is a ESP32-C3 (QFN32), not an ESP32-C6. Nothing was written."
    assert esptool(page, "written") == []
    context.close()


def test_closing_the_port_chooser_writes_nothing(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit, cancelChooser=True)
    choose(page, "breadboard1")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus .text-danger') !== null", timeout=30)
    assert page.text_content("#firmwareStatus") == "No USB device was selected; nothing was written."
    assert page.evaluate("window.__fakeEsptool.transports") == 0
    context.close()


def test_a_board_that_does_not_answer_after_flashing_asks_for_reset(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit, silent=True)
    choose(page, "breadboard1")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus').textContent.startsWith('Written. Press RESET')", timeout=90)
    assert len(esptool(page, "written")) == 3
    context.close()


def test_the_current_firmware_version_can_be_read(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit, authorized=True)
    page.click("#firmwareCheck")
    wait_until(page, "document.querySelector('#firmwareStatus .text-success') !== null", timeout=30)
    assert page.text_content("#firmwareStatus") == "This PRG32 runs firmware fake (cartridge format 1.1)."
    assert page.evaluate("window.__fakeEsptool === undefined || window.__fakeEsptool.transports === 0")
    context.close()


def test_the_page_is_translated(browser, firmware_kit):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit)
    page.context.add_cookies([{"name": "prg32_locale", "value": "it", "url": firmware_kit.url}])
    page.goto(f"{firmware_kit.url}/firmware")
    wait_until(page, "document.querySelector('#firmwareProfile option[value=\"breadboard1\"]') !== null")
    assert page.text_content("h1").strip() == "Firmware della PRG32"
    assert page.text_content("#firmwareProfile option[value='']") == "Scegli il profilo dei pin della tua scheda"
    context.close()


def test_a_browser_without_web_serial_is_told_so(browser, firmware_kit):  # noqa: F811
    context = browser.new_context(service_workers="block")
    context.add_init_script("Object.defineProperty(navigator, 'serial', { value: undefined, configurable: true });")
    page = context.new_page()
    sign_in(page, firmware_kit.url)
    page.goto(f"{firmware_kit.url}/firmware")
    wait_until(page, "!document.querySelector('#firmwareUnsupported').classList.contains('d-none')")
    assert page.is_disabled("#firmwareFlash") and page.is_disabled("#firmwareCheck")
    context.close()


def test_the_real_esptool_js_loads_from_the_kit_under_the_csp(browser, firmware_kit):  # noqa: F811
    """The vendored bundle itself (no fake): the page's module graph loads and runs, from the kit only."""
    context = browser.new_context(service_workers="block")
    record = Recorder(context, firmware_kit.url)
    page = record.watch(context.new_page())
    sign_in(page, firmware_kit.url)
    page.goto(f"{firmware_kit.url}/firmware")
    wait_until(page, "document.querySelector('#firmwareProfile option[value=\"breadboard1\"]') !== null")
    assert any(url.endswith("/static/vendor/esptool-js/0.7.0/bundle.js") for url in record.requests)
    names = page.evaluate("import('/static/vendor/esptool-js/0.7.0/bundle.js').then(m => [typeof m.ESPLoader, typeof m.Transport])")
    assert names == ["function", "function"]
    assert record.third_party() == [] and record.csp_violations() == []
    assert not [line for line in record.console if line.startswith("error")]
    context.close()


CH343 = {"usbVendorId": 0x1a86, "usbProductId": 0x55d3}
P4_CHIP = "ESP32-P4 (revision v1.3)"


def test_a_teacher_flashes_the_esp32p4_devkit_from_a_format_1_1_release(browser, firmware_kit_1_1):  # noqa: F811
    context, record, page = firmware_page(browser, firmware_kit_1_1, esptool={"chip": P4_CHIP, "newFirmware": "v1.9.0"},
                                          usb=CH343)
    options = page.eval_on_selector_all("#firmwareRelease option", "items => items.map(item => item.textContent)")
    assert options[0].startswith("v1.9.0 · ABI 1.17")
    labels = page.eval_on_selector_all("#firmwareProfile option", "items => items.map(item => item.value + '|' + item.textContent)")
    assert "p4devkit1|p4devkit1 · ESP32-P4 · p4devkit1 wiring" in labels
    assert "breadboard1|breadboard1 · ESP32-C6 · " + "First breadboard: 5-way digital joystick, buttons A and B" in labels
    assert not [label for label in labels if label.startswith("future1|")]      # a chip the kit cannot write

    page.select_option("#firmwareProfile", "p4devkit1")
    assert page.is_visible("#firmwareNote") and "USB-UART" in page.text_content("#firmwareNoteText")
    assert not page.is_visible("#firmwareWarning")           # a note asks for no confirmation
    choose(page, "p4devkit1")
    assert page.eval_on_selector_all("#firmwareParts code", "items => items.map(item => item.textContent)") == [
        "0x2000", "0x8000", "0x10000"]
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus').textContent.startsWith('Done')", timeout=30)
    assert page.text_content("#firmwareStatus") == "Done. The PRG32 now runs firmware v1.9.0."

    assert page.evaluate("window.__fakeSerial.requestPortFilters") == [CH343]   # only the DEV-KIT's bridge offered
    parts = next(item for item in firmware_kit_1_1.manifest["profiles"] if item["name"] == "p4devkit1")["parts"]
    written = esptool(page, "written")
    assert [item["address"] for item in written] == [0x2000, 0x8000, 0x10000]
    assert [item["sha256"] for item in written] == [part["sha256"] for part in parts]
    assert esptool(page, "options") == {"flashMode": "keep", "flashFreq": "keep", "flashSize": "keep",
                                        "eraseAll": False, "compress": True}
    assert esptool(page, "erased") == 0
    assert "p4devkit1 (ESP32-P4)" in page.text_content("#firmwareLog")
    assert page.evaluate("window.__fakeSerial.port.device.setSignalsCalls") == 0
    assert record.third_party() == [] and record.csp_violations() == [] and serious(page) == []
    context.close()


def test_an_esp32c6_is_never_written_with_the_esp32p4_profile(browser, firmware_kit_1_1):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit_1_1, esptool={"newFirmware": "v1.9.0"},
                                           usb=CH343)
    choose(page, "p4devkit1")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus .text-danger') !== null", timeout=30)
    assert page.text_content("#firmwareStatus") == ("This board is a ESP32-C6 (QFN40) (revision v0.1), not an ESP32-P4. "
                                                    "Nothing was written.")
    assert esptool(page, "written") == []
    context.close()


def test_an_esp32c6_profile_of_a_format_1_1_release_offers_the_c6_usb_device(browser, firmware_kit_1_1):  # noqa: F811
    context, _record, page = firmware_page(browser, firmware_kit_1_1, esptool={"newFirmware": "v1.9.0"})
    choose(page, "breadboard1")
    assert not page.is_visible("#firmwareNote")
    page.click("#firmwareFlash")
    wait_until(page, "document.querySelector('#firmwareStatus').textContent.startsWith('Done')", timeout=30)
    assert page.evaluate("window.__fakeSerial.requestPortFilters") == [{"usbVendorId": 0x303a, "usbProductId": 0x1001}]
    assert [item["address"] for item in esptool(page, "written")] == [0x0, 0x8000, 0x10000]
    context.close()


def test_the_page_never_changes_the_reset_lines_itself():
    """esptool-js does its own reset sequence; page code never toggles DTR/RTS (PRG32 usb_protocol.md)."""
    script = (ROOT / "static" / "js" / "firmware_flash.js").read_text(encoding="utf-8")
    rules = (ROOT / "static" / "js" / "prg32_firmware.js").read_text(encoding="utf-8")
    for word in ("setSignals", "setDTR", "setRTS", "dataTerminalReady", "requestToSend"):
        assert word not in script and word not in rules
    assert "from '../vendor/esptool-js/0.7.0/bundle.js'" in script
    assert "https://" not in script.replace("// ", "")
    assert "loader.main('default_reset')" in script and "eraseAll: false" in rules
