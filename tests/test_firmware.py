"""Firmware releases on the kit's server (prg32_construction_kit/firmware.py, docs/firmware.md).

GitHub is tests/fake_firmware.py on the loopback address: no network. The rules are the ones of
PRG32 docs/usage/firmware_releases.md: only releases with a prg32-firmware.json, only the format
prg32-firmware-release-1.0 for esp32c6, every part checked against its SHA-256, each part only at
its own place, so NVS and the cartridge slots are never written.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from conftest import make_app
from fake_firmware import P4_NOTE, REPO, FakeGitHub, kit_config, make_release, make_release_1_1, write_release_folder
from prg32_construction_kit import firmware
from prg32_construction_kit.messages import body as message_body


@pytest.fixture()
def github():
    fake = FakeGitHub().start()
    yield fake
    fake.stop()


def kit(tmp_path: Path, fake: FakeGitHub | None = None, **extra):
    config = kit_config(fake, **extra) if fake else {"PRG32_FIRMWARE_TIMEOUT": 5, **extra}
    return make_app(tmp_path, **config)


def test_only_releases_with_a_manifest_are_listed_newest_first_with_their_abi(tmp_path, github):
    github.add_release("v1.7.0", abi=(1, 7), published="2026-10-01")
    github.add_release("v1.7.5", with_manifest=False, files={"other.zip": b"zip"})   # an older kind of release
    github.add_release("v1.8.0-rc1", prerelease=True, published="2026-11-01")
    github.add_release("v1.8.1", draft=True)
    github.add_release("v1.8.0", published="2026-11-07")
    client = kit(tmp_path, github).test_client()

    answer = client.get("/api/firmware/releases").get_json()
    assert answer["source"] == "github" and answer["repository"] == REPO and answer["stale"] is False
    assert [item["tag"] for item in answer["releases"]] == ["v1.8.0", "v1.7.0"]
    newest = answer["releases"][0]
    assert newest["abi"] == {"major": 1, "minor": 8, "hash": "0x71b93e23"}
    assert newest["profiles"] == ["breadboard1", "breadboard2", "pcb1"] and newest["problem"] is None
    assert answer["releases"][1]["abi"]["minor"] == 7

    with_pre = client.get("/api/firmware/releases?prereleases=1").get_json()["releases"]
    assert [item["tag"] for item in with_pre] == ["v1.8.0", "v1.8.0-rc1", "v1.7.0"]
    assert with_pre[1]["prerelease"] is True


def test_the_release_list_is_kept_so_a_classroom_does_not_use_up_githubs_limit(tmp_path, github):
    github.add_release("v1.8.0")
    client = kit(tmp_path, github).test_client()
    for _ in range(3):
        assert client.get("/api/firmware/releases").status_code == 200
    api_calls = [item for item in github.requests if item["path"].startswith("/repos/")]
    assert len(api_calls) == 1
    client.get("/api/firmware/releases?refresh=1")
    assert len([item for item in github.requests if item["path"].startswith("/repos/")]) == 2


def test_a_used_up_request_limit_is_explained_and_an_older_list_is_still_offered(tmp_path, github):
    github.add_release("v1.8.0")
    client = kit(tmp_path, github, PRG32_FIRMWARE_LIST_SECONDS=0).test_client()
    assert client.get("/api/firmware/releases").get_json()["stale"] is False
    github.api_status = 403
    answer = client.get("/api/firmware/releases").get_json()
    assert answer["stale"] is True and [item["tag"] for item in answer["releases"]] == ["v1.8.0"]

    fresh = kit(tmp_path / "other", github).test_client()
    refused = fresh.get("/api/firmware/releases")
    assert refused.status_code == 503
    body = refused.get_json()
    assert body["code"] == "rate_limited" and "GITHUB_TOKEN" in body["error"] and body["message_key"].startswith("server.firmware.")


def test_the_token_goes_to_the_github_api_only(tmp_path, github):
    github.add_release("v1.8.0")
    client = kit(tmp_path, github, PRG32_FIRMWARE_GITHUB_TOKEN="test-token-not-real").test_client()
    manifest = client.get("/api/firmware/releases/v1.8.0").get_json()["manifest"]
    part = manifest["profiles"][0]["parts"][0]["file"]
    assert client.get(f"/api/firmware/releases/v1.8.0/files/{part}").status_code == 200
    for request in github.requests:
        sent = request["headers"].get("Authorization")
        if request["path"].startswith("/repos/"):
            assert sent == "Bearer test-token-not-real"
        else:
            assert sent is None, request["path"]


def test_a_download_redirected_to_another_host_works_and_carries_no_token(tmp_path, github):
    other = FakeGitHub().start()
    try:
        github.add_release("v1.8.0")
        other.files = github.files
        github.redirect_downloads_to = other.url
        client = kit(tmp_path, github, PRG32_FIRMWARE_GITHUB_TOKEN="test-token-not-real").test_client()
        assert client.get("/api/firmware/releases/v1.8.0").status_code == 200
        assert other.downloads() and all("Authorization" not in item["headers"] for item in other.requests)
    finally:
        other.stop()


def test_the_manifest_is_checked_and_its_parts_ordered_by_offset(tmp_path, github):
    manifest, _files = github.add_release("v1.8.0")
    client = kit(tmp_path, github).test_client()
    answer = client.get("/api/firmware/releases/v1.8.0").get_json()
    assert answer["files"] == "/api/firmware/releases/v1.8.0/files/"
    checked = answer["manifest"]
    assert checked["format"] == "prg32-firmware-release-1.0" and checked["chip"] == "esp32c6"
    assert checked["flash"] == {"flash_mode": "dio", "flash_size": "4MB", "flash_freq": "80m"}
    assert "nvs" in checked["preserves"] and "cart7" in checked["preserves"]
    pcb1 = next(profile for profile in checked["profiles"] if profile["name"] == "pcb1")
    assert "GPIO13" in pcb1["warning"]
    breadboard1 = checked["profiles"][0]
    assert breadboard1["description"] == manifest["profiles"][0]["description"]
    assert [part["offset"] for part in breadboard1["parts"]] == ["0x0", "0x8000", "0x10000"]
    assert "warning" not in breadboard1


def test_a_part_is_served_from_the_kit_checked_and_then_from_its_cache(tmp_path, github):
    _manifest, files = github.add_release("v1.8.0")
    app = kit(tmp_path, github)
    client = app.test_client()
    name = "prg32-firmware-v1.8.0-esp32c6-breadboard1-app.bin"
    first = client.get(f"/api/firmware/releases/v1.8.0/files/{name}")
    assert first.status_code == 200 and first.data == files[name]
    assert first.mimetype == "application/octet-stream" and first.headers["Cache-Control"] == "no-store"
    assert first.headers["X-Content-SHA256"] == hashlib.sha256(files[name]).hexdigest()
    downloads = len(github.downloads())
    assert client.get(f"/api/firmware/releases/v1.8.0/files/{name}").data == files[name]
    assert len(github.downloads()) == downloads
    assert (tmp_path / "firmware-cache" / "github" / "v1.8.0" / name).read_bytes() == files[name]


def test_only_files_the_manifest_names_are_served(tmp_path, github):
    github.add_release("v1.8.0")
    github.files[("v1.8.0", "secret.bin")] = b"not a part"
    client = kit(tmp_path, github).test_client()
    for name in ("secret.bin", "prg32-firmware.json", "..%2Fsecret.bin", "app.exe"):
        answer = client.get(f"/api/firmware/releases/v1.8.0/files/{name}")
        assert answer.status_code == 404, name
    assert client.get("/api/firmware/releases/v9.9.9").get_json()["code"] == "release_unknown"
    assert client.get("/api/firmware/releases/..%2Fetc").status_code == 404


def test_a_part_that_does_not_match_its_sha256_is_never_served_or_kept(tmp_path, github):
    _manifest, files = github.add_release("v1.8.0")
    name = "prg32-firmware-v1.8.0-esp32c6-breadboard1-bootloader.bin"
    github.files[("v1.8.0", name)] = b"\x00" + files[name][1:]
    client = kit(tmp_path, github).test_client()
    answer = client.get(f"/api/firmware/releases/v1.8.0/files/{name}")
    assert answer.status_code == 502 and answer.get_json()["code"] == "checksum_mismatch"
    assert not (tmp_path / "firmware-cache" / "github" / "v1.8.0").exists()
    github.files[("v1.8.0", name)] = files[name]
    assert client.get(f"/api/firmware/releases/v1.8.0/files/{name}").data == files[name]


@pytest.mark.parametrize("change, expected", [
    ({"format": "prg32-firmware-release-2.0"}, "format"),
    ({"chip": "esp32c3"}, "esp32c3"),
    ({"profiles": []}, "no pin profiles"),
])
def test_a_manifest_the_kit_cannot_read_is_refused(tmp_path, github, change, expected):
    github.add_release("v1.8.0", **change)
    client = kit(tmp_path, github).test_client()
    listed = client.get("/api/firmware/releases").get_json()["releases"][0]
    assert listed["abi"] is None and expected in listed["problem"]["error"]
    answer = client.get("/api/firmware/releases/v1.8.0")
    assert answer.status_code == 502 and answer.get_json()["code"] == "bad_manifest"


@pytest.mark.parametrize("role, offset, size", [
    ("app", "0x9000", 40000),          # over NVS
    ("app", "0x10000", 0x200001),      # into cart0
    ("partition-table", "0x8000", 0x1001),
    ("bootloader", "0x1000", 100),
])
def test_a_part_that_would_touch_nvs_or_the_cartridges_is_refused(tmp_path, github, role, offset, size):
    manifest, files = make_release("v1.8.0")
    for part in manifest["profiles"][0]["parts"]:
        if part["role"] == role:
            part["offset"], part["size"] = offset, size
    github.add_release("v1.8.0", manifest=manifest, files=files)
    answer = kit(tmp_path, github).test_client().get("/api/firmware/releases/v1.8.0").get_json()
    assert answer["code"] == "bad_manifest" and "outside" in answer["error"]


def test_a_profile_without_its_three_parts_is_refused():
    manifest, _files = make_release("v1.8.0")
    manifest["profiles"][0]["parts"].pop()
    with pytest.raises(firmware.FirmwareProblem):
        firmware.validate_manifest(manifest)
    manifest, _files = make_release("v1.8.0")
    manifest["profiles"][0]["parts"][0]["sha256"] = "abc"
    with pytest.raises(firmware.FirmwareProblem):
        firmware.validate_manifest(manifest)


def test_a_manifest_whose_version_is_not_its_tag_is_refused(tmp_path, github):
    manifest, files = make_release("v1.7.0")
    github.add_release("v1.8.0", manifest=manifest, files=files)
    answer = kit(tmp_path, github).test_client().get("/api/firmware/releases/v1.8.0").get_json()
    assert answer["code"] == "bad_manifest" and "v1.7.0" in answer["error"]


def test_a_server_that_does_not_answer_in_time_is_reported(tmp_path, github):
    github.add_release("v1.8.0")
    github.delay = 2
    answer = kit(tmp_path, github, PRG32_FIRMWARE_TIMEOUT=0.3).test_client().get("/api/firmware/releases")
    assert answer.status_code == 503 and answer.get_json()["code"] == "unreachable"


def test_the_cache_keeps_to_its_size_removing_the_least_recently_used_release(tmp_path, github, monkeypatch):
    for tag in ("v1.7.0", "v1.8.0"):
        github.add_release(tag)
    client = kit(tmp_path, github).test_client()
    monkeypatch.setattr(firmware, "_cache_limit_bytes", lambda: 60000)
    cache = tmp_path / "firmware-cache" / "github"
    for tag in ("v1.7.0", "v1.8.0"):
        name = f"prg32-firmware-{tag}-esp32c6-breadboard1-app.bin"
        assert client.get(f"/api/firmware/releases/{tag}/files/{name}").status_code == 200
    assert not (cache / "v1.7.0").exists()
    assert (cache / "v1.8.0" / "prg32-firmware-v1.8.0-esp32c6-breadboard1-app.bin").is_file()


def test_a_mirror_folder_works_without_any_network(tmp_path, github):
    mirror = tmp_path / "mirror"
    write_release_folder(mirror / "v1.7.0", "v1.7.0", abi=(1, 7))
    newest = write_release_folder(mirror / "v1.8.0", "v1.8.0")
    (mirror / "notes").mkdir()
    app = kit(tmp_path, github, PRG32_FIRMWARE_MIRROR=str(mirror))
    client = app.test_client()
    answer = client.get("/api/firmware/releases").get_json()
    assert answer["source"] == "mirror" and answer["repository"] == ""
    assert [item["tag"] for item in answer["releases"]] == ["v1.8.0", "v1.7.0"]
    part = newest["profiles"][2]["parts"][2]
    data = client.get(f"/api/firmware/releases/v1.8.0/files/{part['file']}").data
    assert hashlib.sha256(data).hexdigest() == part["sha256"]
    assert github.requests == []
    page = client.get("/firmware").get_data(as_text=True)
    assert 'data-source="mirror"' in page


def test_a_damaged_part_in_the_mirror_is_refused(tmp_path):
    mirror = tmp_path / "mirror"
    manifest = write_release_folder(mirror, "v1.8.0")
    part = manifest["profiles"][0]["parts"][1]
    (mirror / part["file"]).write_bytes(b"\xff" * part["size"])
    client = kit(tmp_path, PRG32_FIRMWARE_MIRROR=str(mirror)).test_client()
    answer = client.get(f"/api/firmware/releases/v1.8.0/files/{part['file']}")
    assert answer.status_code == 502 and answer.get_json()["code"] == "checksum_mismatch"


def test_a_mirror_can_be_the_address_of_one_manifest(tmp_path, github):
    manifest, _files = github.add_release("v1.8.0")
    address = f"{github.url}/{REPO}/releases/download/v1.8.0/prg32-firmware.json"
    client = kit(tmp_path, PRG32_FIRMWARE_MIRROR=address, PRG32_FIRMWARE_API_URL="http://127.0.0.1:9").test_client()
    assert [item["tag"] for item in client.get("/api/firmware/releases").get_json()["releases"]] == ["v1.8.0"]
    part = manifest["profiles"][0]["parts"][0]["file"]
    assert client.get(f"/api/firmware/releases/v1.8.0/files/{part}").status_code == 200
    assert not [item for item in github.requests if item["path"].startswith("/repos/")]


def test_the_page_and_the_api_need_a_sign_in(tmp_path, github):
    github.add_release("v1.8.0")
    app = kit(tmp_path, github)
    anon = app.test_client(login=None)
    assert anon.get("/firmware").status_code in (302, 401)
    assert anon.get("/api/firmware/releases").status_code == 401
    assert github.requests == []
    page = app.test_client().get("/firmware")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "js/firmware_flash.js" in text and 'id="firmwareFlash"' in text and 'data-source="github"' in text


def test_the_deploy_page_links_to_the_firmware_page(client):
    assert 'href="/firmware"' in client.get("/deploy").get_data(as_text=True)


def test_releases_in_the_kit_and_the_sdk_flasher_read_the_same_manifest():
    """The kit reads what the SDK's tools/prg32_firmware_release.py writes (when a checkout is next door)."""
    sdk = Path(__file__).resolve().parent.parent.parent / "PRG32" / "tools" / "prg32_flash_release.py"
    if not sdk.is_file():
        pytest.skip("needs a PRG32 SDK checkout next to the kit")
    source = sdk.read_text(encoding="utf-8")
    assert f'RELEASE_FORMAT = "{firmware.RELEASE_FORMAT}"' in source
    assert f'MANIFEST_NAME = "{firmware.MANIFEST_NAME}"' in source
    assert f'RELEASE_FORMAT_1_1 = "{firmware.RELEASE_FORMAT_1_1}"' in source
    assert f'MANIFEST_1_1_NAME = "{firmware.MANIFEST_1_1_NAME}"' in source
    assert f"SUPPORTED_CHIPS = {firmware.SUPPORTED_CHIPS!r}".replace("'", '"') in source
    assert json.dumps(sorted(firmware.PART_PLACES)) == json.dumps(sorted({"bootloader", "partition-table", "app"}))


def test_a_release_with_format_1_1_offers_its_esp32p4_profile(tmp_path, github):
    github.add_release("v1.8.0", published="2026-11-07")
    new, files = github.add_release_1_1("v1.9.0", published="2026-12-07")
    client = kit(tmp_path, github).test_client()

    answer = client.get("/api/firmware/releases").get_json()
    assert answer["formats"] == [firmware.RELEASE_FORMAT, firmware.RELEASE_FORMAT_1_1]
    assert answer["chips"] == ["esp32c6", "esp32p4"]
    newest, older = answer["releases"]
    assert newest["format"] == firmware.RELEASE_FORMAT_1_1 and newest["chips"] == ["esp32c6", "esp32p4"]
    # The profile for a chip the kit cannot flash is left out (format 1.1 host rule).
    assert newest["profiles"] == ["breadboard1", "pcb1", "p4devkit1"]
    assert older["format"] == firmware.RELEASE_FORMAT and older["chips"] == ["esp32c6"]
    assert not [path for path in github.downloads() if path.endswith("/v1.9.0/prg32-firmware.json")]

    manifest = client.get("/api/firmware/releases/v1.9.0").get_json()["manifest"]
    p4 = next(item for item in manifest["profiles"] if item["name"] == "p4devkit1")
    assert p4["chip"] == "esp32p4" and p4["note"] == P4_NOTE and p4["flash"]["flash_size"] == "16MB"
    assert [part["offset"] for part in p4["parts"]] == ["0x2000", "0x8000", "0x10000"]
    assert "chip" not in manifest and "flash" not in manifest
    c6 = next(item for item in manifest["profiles"] if item["name"] == "breadboard1")
    assert c6["chip"] == "esp32c6" and c6["flash"]["flash_size"] == "4MB"
    bootloader = p4["parts"][0]["file"]
    served = client.get(f"/api/firmware/releases/v1.9.0/files/{bootloader}")
    assert served.status_code == 200 and served.data == files[bootloader]
    unknown = "prg32-firmware-v1.9.0-esp32s9-future1-app.bin"
    assert client.get(f"/api/firmware/releases/v1.9.0/files/{unknown}").status_code == 404

    # A 1.0 manifest still reads as before, with each profile's chip and flash added.
    old = client.get("/api/firmware/releases/v1.8.0").get_json()["manifest"]
    assert old["chip"] == "esp32c6" and old["flash"]["flash_size"] == "4MB"
    assert {item["chip"] for item in old["profiles"]} == {"esp32c6"}


@pytest.mark.parametrize("offset", ["0x0", "0x1000"])
def test_an_esp32p4_bootloader_away_from_0x2000_is_refused(offset):
    new, _old, _files = make_release_1_1("v1.9.0")
    next(item for item in new["profiles"] if item["name"] == "p4devkit1")["parts"][0]["offset"] = offset
    with pytest.raises(firmware.FirmwareProblem) as refused:
        firmware.validate_manifest(new)
    assert refused.value.code == "bad_manifest"
    assert "outside 0x2000-0x8000" in message_body(refused.value.args[0])["error"]


def test_a_format_1_1_release_with_no_chip_the_kit_knows_is_refused():
    new, _old, _files = make_release_1_1("v1.9.0")
    new["profiles"] = [item for item in new["profiles"] if item["chip"] == "esp32s9"]
    with pytest.raises(firmware.FirmwareProblem):
        firmware.validate_manifest(new)
    with pytest.raises(firmware.FirmwareProblem):
        firmware.validate_manifest({**new, "format": "prg32-firmware-release-2.0"})


def test_a_mirror_folder_with_a_format_1_1_release(tmp_path):
    new, old, files = make_release_1_1("v1.9.0")
    folder = tmp_path / "mirror" / "v1.9.0"
    folder.mkdir(parents=True)
    (folder / "prg32-firmware-1.1.json").write_text(json.dumps(new), encoding="utf-8")
    (folder / "prg32-firmware.json").write_text(json.dumps(old), encoding="utf-8")
    for name, data in files.items():
        (folder / name).write_bytes(data)
    client = kit(tmp_path, PRG32_FIRMWARE_MIRROR=str(tmp_path / "mirror")).test_client()
    release = client.get("/api/firmware/releases").get_json()["releases"][0]
    assert release["chips"] == ["esp32c6", "esp32p4"] and "p4devkit1" in release["profiles"]
    app = "prg32-firmware-v1.9.0-esp32p4-p4devkit1-app.bin"
    assert client.get(f"/api/firmware/releases/v1.9.0/files/{app}").status_code == 200


REAL_RELEASE = Path(__file__).resolve().parent / "fixtures" / "firmware"


@pytest.mark.parametrize("name, profiles", [("prg32-firmware-1.1.json", 6), ("prg32-firmware.json", 4)])
def test_the_manifests_of_the_real_release_v1_9_5_are_accepted(name, profiles):
    """PRG32 v1.9.5 as published: its profiles have IDs of up to 49 characters, and "preserves" names
    36 regions, because the ESP32-P4 has 32 cartridge slots."""
    published = json.loads((REAL_RELEASE / f"v1.9.5-{name}").read_text(encoding="utf-8"))
    checked = firmware.validate_manifest(published)
    assert [item["name"] for item in checked["profiles"]] == [item["name"] for item in published["profiles"]]
    assert len(checked["profiles"]) == profiles
    assert checked["preserves"] == published["preserves"] and checked["preserves"][-1] == "cart31"
    assert checked["abi"]["minor"] == 22


def test_a_profile_name_longer_than_the_firmware_reports_is_refused():
    manifest, _files = make_release("v1.8.0")
    manifest["profiles"][0]["name"] = "a" * 63
    firmware.validate_manifest(manifest)
    manifest["profiles"][0]["name"] = "a" * 64
    with pytest.raises(firmware.FirmwareProblem):
        firmware.validate_manifest(manifest)
