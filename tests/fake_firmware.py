"""A pretend GitHub for PRG32 firmware releases, for tests only (no network).

One loopback HTTP server answers both GitHub hosts the kit uses for firmware
(prg32_construction_kit/firmware.py):

- the releases API, ``GET /repos/<owner>/<repo>/releases``;
- release downloads, ``GET /<owner>/<repo>/releases/download/<tag>/<file>``.

Releases are made by ``make_release``: a ``prg32-firmware.json`` in the
``prg32-firmware-release-1.0`` format (PRG32 docs/usage/firmware_releases.md)
with three parts per pin profile, filled with bytes made from the tag, so their
SHA-256 values are real. ``make_release_1_1`` makes a release like ``v1.9.0``:
both manifests, the 1.1 one with an ESP32-P4 profile (bootloader at 0x2000) and
a profile for a chip the kit does not know. Every request is recorded with its
headers.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO = "riscv-prg32/PRG32"
PROFILES = {
    "breadboard1": "First breadboard: 5-way digital joystick, buttons A and B",
    "breadboard2": "Second breadboard: analog joystick, buttons A, B, C and D",
    "pcb1": "First PCB",
}
PCB1_WARNING = ("pcb1 uses GPIO13 (USB D+) for the joystick DOWN switch: after it boots, the native USB "
                "port stops answering. Do not flash it on breadboard hardware.")
PLACES = {"bootloader": ("0x0", 21984), "partition-table": ("0x8000", 3072), "app": ("0x10000", 40000)}


def part_bytes(tag: str, profile: str, role: str, size: int) -> bytes:
    seed = hashlib.sha256(f"{tag}/{profile}/{role}".encode()).digest()
    return (seed * (size // len(seed) + 1))[:size]


def make_release(tag: str, abi=(1, 8), pins=PROFILES, **changes: Any) -> tuple[dict, dict[str, bytes]]:
    """(manifest, {file name: bytes}) for one release."""
    files: dict[str, bytes] = {}
    entries = []
    for name, description in pins.items():
        parts = []
        for role, (offset, size) in PLACES.items():
            data = part_bytes(tag, name, role, size)
            file = f"prg32-firmware-{tag}-esp32c6-{name}-{role}.bin"
            files[file] = data
            parts.append({"role": role, "offset": offset, "file": file, "size": size,
                          "sha256": hashlib.sha256(data).hexdigest()})
        entry = {"name": name, "description": description, "parts": parts}
        if name == "pcb1":
            entry["warning"] = PCB1_WARNING
        entries.append(entry)
    manifest = {
        "format": "prg32-firmware-release-1.0", "name": "PRG32 resident firmware", "version": tag,
        "commit": hashlib.sha1(tag.encode()).hexdigest(), "esp_idf": "v5.4.1", "chip": "esp32c6",
        "abi": {"major": abi[0], "minor": abi[1], "hash": "0x71b93e23"},
        "flash": {"flash_mode": "dio", "flash_size": "4MB", "flash_freq": "80m"},
        "preserves": ["nvs", "phy_init"] + [f"cart{index}" for index in range(8)] + ["scores"],
        "profiles": entries,
    }
    manifest.update(changes)
    return manifest, files


P4_NOTE = ("Connect the DEV-KIT's USB-UART port and give it with --port. A board that ran other firmware "
           "before may hold anything in the cartridge and save region: flash it once with --erase-all.")


def make_release_1_1(tag: str, abi=(1, 17)) -> tuple[dict, dict, dict[str, bytes]]:
    """(format 1.1 manifest, format 1.0 manifest, {file name: bytes}), as PRG32 v1.9.0 publishes them."""
    old, files = make_release(tag, abi=abi, pins={"breadboard1": PROFILES["breadboard1"], "pcb1": PROFILES["pcb1"]})
    flash_c6 = old["flash"]
    profiles = [{**entry, "chip": "esp32c6", "flash": flash_c6} for entry in old["profiles"]]
    for name, chip, bootloader, flash_size in (("p4devkit1", "esp32p4", "0x2000", "16MB"),
                                               ("future1", "esp32s9", "0x0", "4MB")):
        parts = []
        for role, (offset, size) in PLACES.items():
            offset = bootloader if role == "bootloader" else offset
            data = part_bytes(tag, name, role, size)
            file = f"prg32-firmware-{tag}-{chip}-{name}-{role}.bin"
            files[file] = data
            parts.append({"role": role, "offset": offset, "file": file, "size": size,
                          "sha256": hashlib.sha256(data).hexdigest()})
        entry = {"name": name, "chip": chip, "description": f"{name} wiring",
                 "flash": {**flash_c6, "flash_size": flash_size}, "parts": parts}
        if chip == "esp32p4":
            entry["note"] = P4_NOTE
        profiles.append(entry)
    new = {key: value for key, value in old.items() if key not in ("chip", "flash", "profiles")}
    new.update({"format": "prg32-firmware-release-1.1", "chips": ["esp32c6", "esp32p4", "esp32s9"],
                "profiles": profiles})
    return new, old, files


def write_release_folder(folder: Path, tag: str, **changes: Any) -> dict:
    """A release as a classroom mirror keeps it: the manifest and its parts in one folder."""
    manifest, files = make_release(tag, **changes)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prg32-firmware.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return manifest


class FakeGitHub:
    def __init__(self):
        self.releases: list[dict] = []           # what the releases API lists
        self.files: dict[tuple[str, str], bytes] = {}
        self.requests: list[dict] = []
        self.api_status = 200                    # e.g. 403 for a used-up request limit
        self.delay = 0.0                         # seconds before answering
        self.redirect_downloads_to = ""          # another base address, as github.com does
        self.server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def add_release(self, tag: str, *, draft=False, prerelease=False, published="2026-11-07",
                    manifest: dict | None = None, files: dict[str, bytes] | None = None, with_manifest=True,
                    manifest_1_1: dict | None = None, **changes):
        if manifest is None:
            manifest, made = make_release(tag, **changes)
            files = made if files is None else files
        assets = [{"name": name, "browser_download_url": f"{self.url}/{REPO}/releases/download/{tag}/{name}"}
                  for name in (files or {})]
        if manifest_1_1 is not None:
            assets.append({"name": "prg32-firmware-1.1.json",
                           "browser_download_url": f"{self.url}/{REPO}/releases/download/{tag}/prg32-firmware-1.1.json"})
            self.files[(tag, "prg32-firmware-1.1.json")] = json.dumps(manifest_1_1).encode()
        if with_manifest:
            assets.append({"name": "prg32-firmware.json",
                           "browser_download_url": f"{self.url}/{REPO}/releases/download/{tag}/prg32-firmware.json"})
            self.files[(tag, "prg32-firmware.json")] = json.dumps(manifest).encode()
        for name, data in (files or {}).items():
            self.files[(tag, name)] = data
        # GitHub lists the newest first.
        self.releases.insert(0, {"tag_name": tag, "name": f"PRG32 firmware {tag}", "draft": draft,
                                 "prerelease": prerelease, "published_at": f"{published}T10:00:00Z", "assets": assets})
        return manifest, files

    def add_release_1_1(self, tag: str, **options):
        """A release with both manifests (make_release_1_1); returns (1.1 manifest, files)."""
        new, old, files = make_release_1_1(tag)
        self.add_release(tag, manifest=old, files=files, manifest_1_1=new, **options)
        return new, files

    def downloads(self) -> list[str]:
        return [item["path"] for item in self.requests if "/releases/download/" in item["path"]]

    def start(self) -> "FakeGitHub":
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def send(self, status: int, body: bytes, kind="application/octet-stream", headers=None):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802 - http.server's name
                fake.requests.append({"path": self.path, "headers": dict(self.headers)})
                if fake.delay:
                    time.sleep(fake.delay)
                path = self.path.split("?", 1)[0]
                if path == f"/repos/{REPO}/releases":
                    if fake.api_status != 200:
                        return self.send(fake.api_status, b'{"message": "API rate limit exceeded"}', "application/json")
                    return self.send(200, json.dumps(fake.releases).encode(), "application/json")
                prefix = f"/{REPO}/releases/download/"
                if path.startswith("/moved" + prefix):
                    path = path[len("/moved"):]
                elif path.startswith(prefix) and fake.redirect_downloads_to:
                    self.send_response(302)
                    self.send_header("Location", fake.redirect_downloads_to + "/moved" + path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                if path.startswith(prefix):
                    tag, _slash, name = path[len(prefix):].partition("/")
                    data = fake.files.get((tag, name))
                    if data is not None:
                        return self.send(200, data)
                return self.send(404, b"Not Found", "text/plain")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()


def kit_config(fake: FakeGitHub, **extra) -> dict:
    """The kit's firmware settings pointing at the fake GitHub."""
    return {"PRG32_FIRMWARE_API_URL": fake.url, "PRG32_FIRMWARE_DOWNLOAD_URL": fake.url,
            "PRG32_FIRMWARE_REPO": REPO, "PRG32_FIRMWARE_MIRROR": "", "PRG32_FIRMWARE_GITHUB_TOKEN": None,
            "PRG32_FIRMWARE_TIMEOUT": 5, **extra}
