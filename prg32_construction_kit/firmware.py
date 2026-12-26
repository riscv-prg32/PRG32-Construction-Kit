"""PRG32 firmware releases: list them, fetch, check, cache and serve them (docs/firmware.md).

The PRG32 SDK publishes its resident firmware as GitHub releases (PRG32
docs/usage/firmware_releases.md), with three flash parts per pin profile: the bootloader, the
partition table and the application. A release has one or two manifests:

- ``prg32-firmware-1.1.json`` (format ``prg32-firmware-release-1.1``, since ``v1.9.0``): every
  profile of every chip, each with its own ``chip`` and ``flash``; the kit reads it first;
- ``prg32-firmware.json`` (format ``prg32-firmware-release-1.0``): the ESP32-C6 profiles only,
  the only manifest of releases up to ``v1.8.1``.

The kit offers the profiles of the chips in ``SUPPORTED_CHIPS`` (the ESP32-C6 and the ESP32-P4);
a 1.1 profile for another chip is left out.

The Firmware page (``static/js/firmware_flash.js``) writes those parts to a board over Web
Serial. GitHub's download servers send no CORS headers, so a page cannot read release files
itself: this module fetches them on the server and serves them from the kit's own address.

    GET /firmware                                          the page
    GET /api/firmware/releases                             releases with a manifest, newest first
    GET /api/firmware/releases/<tag>                       one release's checked manifest
    GET /api/firmware/releases/<tag>/files/<file>.bin      one flash part, checked against its SHA-256

Where releases come from (environment only, docs/admin_settings.md):

- GitHub (default): ``PRG32_FIRMWARE_REPO`` (``riscv-prg32/PRG32``), with ``GITHUB_TOKEN`` (or
  ``PRG32_FIRMWARE_GITHUB_TOKEN``) sent to the GitHub API only, when 60 anonymous requests per
  hour are not enough;
- a mirror, for classrooms without internet: ``PRG32_FIRMWARE_MIRROR`` names a folder (each
  sub-folder, or the folder itself, holds a ``prg32-firmware-1.1.json`` or ``prg32-firmware.json``
  and its parts) or the ``http(s)://`` address of one manifest; several are separated by commas.
  With a mirror, GitHub is never contacted.

Rules kept here, the same as the SDK's tools/prg32_flash_release.py:

- only the formats ``prg32-firmware-release-1.0`` (``esp32c6``) and ``-1.1`` are accepted;
- every part is checked against its size and SHA-256 before it is cached and before it is served;
- a part is served only when the manifest names it; the bootloader (at 0x0 on the ESP32-C6, at
  0x2000 on the ESP32-P4), partition table and application must sit at their offsets and end
  before NVS (0x9000) and the cartridge slots (0x210000), so nothing the board keeps (Wi-Fi
  settings, calibration, cartridges, scores, saves) can be overwritten by a release;
- every network call has a timeout and a size limit; the cache on disk has a size limit and the
  release list is kept a few minutes so a classroom does not use up GitHub's request limit.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, render_template, request

from .messages import body as message_body, text as say

bp = Blueprint("firmware", __name__)

RELEASE_FORMAT = "prg32-firmware-release-1.0"
MANIFEST_NAME = "prg32-firmware.json"
RELEASE_FORMAT_1_1 = "prg32-firmware-release-1.1"
MANIFEST_1_1_NAME = "prg32-firmware-1.1.json"
MANIFEST_NAMES = (MANIFEST_1_1_NAME, MANIFEST_NAME)   # the first one a release has is read
CHIP = "esp32c6"                                      # the chip of every format 1.0 manifest
SUPPORTED_CHIPS = ("esp32c6", "esp32p4")

# Where each part may be written (PRG32 profiles/partitions_prg32.csv; the ESP32-P4's
# partitions_prg32_p4.csv starts with the same rows and adds cart8 to cart31 after them). A part must start at its offset and end before the next region, so NVS (0x9000),
# phy_init (0xf000), the cartridge slots (0x210000), scores (0x310000) and saves (0x330000) are
# never written by a release. Only the bootloader moves: the ESP32-P4 ROM loads it from 0x2000.
PART_PLACES = {
    "bootloader": (0x0, 0x8000),
    "partition-table": (0x8000, 0x9000),
    "app": (0x10000, 0x210000),
}
CHIP_PART_PLACES = {
    "esp32c6": PART_PLACES,
    "esp32p4": {**PART_PLACES, "bootloader": (0x2000, 0x8000)},
}

TAG_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
FILE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,159}\.bin$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
# A short name (pcb1) up to v1.9.1, since then a profile ID: brand_carrier_board_video_audio (PRG32
# docs/usage/profiles.md). The firmware reports at most 63 characters of it.
PROFILE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
MAX_PRESERVED = 64                        # names shown from "preserves": 36 since the ESP32-P4 has 32 slots

MAX_LIST_BYTES = 4 * 1024 * 1024          # the GitHub releases API answer
MAX_MANIFEST_BYTES = 256 * 1024
MAX_PART_BYTES = PART_PLACES["app"][1] - PART_PLACES["app"][0]
MAX_RELEASES = 10                         # newest first; each needs its manifest for the ABI

_lock = threading.Lock()
_listing: dict[str, Any] = {}             # this process's copy of the release list: {"key", "time", "data"}


class FirmwareProblem(Exception):
    """A problem the page shows to the person (args[0] is a messages.Message)."""

    def __init__(self, message: Any, code: str, status: int = 502):
        super().__init__(message)
        self.code, self.status = code, status


# --- configuration ------------------------------------------------------------------------

def _config(name: str, default: Any = None) -> Any:
    value = current_app.config.get(name)
    return default if value in (None, "") else value


def cache_root() -> Path:
    return Path(_config("PRG32_FIRMWARE_CACHE") or Path(current_app.config["DATA_DIR"]) / "firmware-cache")


def _timeout() -> float:
    return float(_config("PRG32_FIRMWARE_TIMEOUT", 30))


def _cache_limit_bytes() -> int:
    return max(8, int(_config("PRG32_FIRMWARE_CACHE_MB", 64))) * 1024 * 1024


def _list_seconds() -> float:
    return float(_config("PRG32_FIRMWARE_LIST_SECONDS", 600))


def _token() -> str:
    # config.Config reads PRG32_FIRMWARE_GITHUB_TOKEN, else GITHUB_TOKEN, from the environment.
    return str(_config("PRG32_FIRMWARE_GITHUB_TOKEN") or "")


def mirror_locations() -> list[str]:
    return [item.strip() for item in str(_config("PRG32_FIRMWARE_MIRROR", "")).split(",") if item.strip()]


# --- the network ----------------------------------------------------------------------------

class _NoTokenOnRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect to another host (github.com -> its download servers) never carries the token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib's signature
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.remove_header("Authorization")
        if new is not None and urllib.parse.urlsplit(newurl).scheme not in ("http", "https"):
            return None
        return new


def _ssl_context() -> ssl.SSLContext:
    """Certificates to check GitHub with: SSL_CERT_FILE/SSL_CERT_DIR when the server sets them (a
    school proxy with its own CA), else certifi's bundle (locked with requests), so a Python
    without the system's certificates (python.org builds on macOS) still checks them."""
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoTokenOnRedirect, urllib.request.HTTPSHandler(context=_ssl_context()))


def _http_get(url: str, limit: int, accept: str = "application/octet-stream", token: str = "") -> bytes:
    """GET with a timeout and a size limit; a FirmwareProblem when it fails."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise FirmwareProblem(say("firmware", "Only http and https addresses can be used for firmware."),
                              "bad_address", 500)
    from . import KIT_VERSION

    headers = {"User-Agent": f"PRG32-Construction-Kit/{KIT_VERSION or 'dev'}", "Accept": accept}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    host = urllib.parse.urlsplit(url).netloc
    try:
        with _opener().open(urllib.request.Request(url, headers=headers), timeout=_timeout()) as answer:
            data = answer.read(limit + 1)
    except urllib.error.HTTPError as error:
        if error.code in (403, 429):
            raise FirmwareProblem(say("firmware", "{host} refused the request, probably because too many were made. "
                                      "Try again later, or ask the administrator to set GITHUB_TOKEN.", host=host),
                                  "rate_limited", 503) from error
        if error.code == 404:
            raise FirmwareProblem(say("firmware", "{host} does not have this file.", host=host), "not_found", 404) from error
        raise FirmwareProblem(say("firmware", "{host} answered with error {status}.", host=host, status=error.code),
                              "upstream_error") from error
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise FirmwareProblem(say("firmware", "The server cannot reach {host}. Is it connected to the internet?", host=host),
                              "unreachable", 503) from error
    if len(data) > limit:
        raise FirmwareProblem(say("firmware", "{host} sent a file larger than {limit} bytes.", host=host, limit=limit),
                              "too_large")
    return data


def _json(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FirmwareProblem(say("firmware", "The firmware release manifest is not valid JSON."), "bad_manifest") from error


# --- the manifest ---------------------------------------------------------------------------

def _offset(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and re.fullmatch(r"0x[0-9a-fA-F]{1,8}|[0-9]{1,10}", value):
        return int(value, 0)
    raise ValueError(value)


def validate_manifest(manifest: Any) -> dict[str, Any]:
    """The manifest, checked against prg32-firmware-release-1.0 or -1.1 and the places above.

    Returns a copy with only the fields a page needs, in one shape for both formats: every
    profile carries its ``chip`` and ``flash`` (a 1.0 manifest gives them once for all its
    profiles), ``chips`` lists the chips offered, and a 1.1 profile for a chip the kit cannot
    flash is left out. Raises FirmwareProblem otherwise.
    """
    def refuse(detail: str) -> FirmwareProblem:
        return FirmwareProblem(say("firmware", "This firmware release cannot be used: {detail}.", detail=detail),
                               "bad_manifest")

    def flash_of(value: Any) -> dict[str, str]:
        given = value if isinstance(value, dict) else {}
        return {key: str(given.get(key) or default)[:8]
                for key, default in (("flash_mode", "dio"), ("flash_size", "4MB"), ("flash_freq", "80m"))}

    if not isinstance(manifest, dict):
        raise refuse("the manifest is not a JSON object")
    form = manifest.get("format")
    if form not in (RELEASE_FORMAT, RELEASE_FORMAT_1_1):
        raise refuse(f"its format is {str(form)[:60]!r}, the kit reads {RELEASE_FORMAT} and {RELEASE_FORMAT_1_1}")
    if form == RELEASE_FORMAT and manifest.get("chip") != CHIP:
        raise refuse(f"it is for {str(manifest.get('chip'))[:30]!r}, not {CHIP}")
    version = manifest.get("version")
    if not isinstance(version, str) or not TAG_PATTERN.match(version):
        raise refuse("it has no valid version")
    profiles = manifest.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise refuse("it lists no pin profiles")
    abi = manifest.get("abi") if isinstance(manifest.get("abi"), dict) else {}
    checked: list[dict[str, Any]] = []
    names: set[str] = set()
    for profile in profiles:
        name = profile.get("name") if isinstance(profile, dict) else None
        if not isinstance(name, str) or not PROFILE_PATTERN.match(name) or name in names:
            raise refuse("a pin profile has no valid name")
        names.add(name)
        chip = CHIP if form == RELEASE_FORMAT else profile.get("chip")
        if chip not in SUPPORTED_CHIPS:
            continue                       # format 1.1: offer only the chips the kit can flash
        places = CHIP_PART_PLACES[chip]
        parts = profile.get("parts") or []
        roles = [part.get("role") if isinstance(part, dict) else None for part in parts]
        if sorted(roles, key=str) != sorted(places):
            raise refuse(f"profile {name} must have exactly a bootloader, a partition-table and an app part")
        good_parts = []
        for part in parts:
            role, file = part["role"], part.get("file")
            try:
                offset = _offset(part.get("offset"))
            except ValueError:
                raise refuse(f"part {role} of {name} has no valid offset") from None
            size = part.get("size")
            start, end = places[role]
            if not isinstance(file, str) or not FILE_PATTERN.match(file) or file in MANIFEST_NAMES:
                raise refuse(f"part {role} of {name} has no valid file name")
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                raise refuse(f"part {role} of {name} has no valid size")
            if offset != start or offset + size > end:
                raise refuse(f"part {role} of {name} would be written outside 0x{start:x}-0x{end:x}")
            if not isinstance(part.get("sha256"), str) or not SHA256_PATTERN.match(part["sha256"]):
                raise refuse(f"part {role} of {name} has no SHA-256")
            good_parts.append({"role": role, "offset": f"0x{offset:x}", "file": file, "size": size,
                               "sha256": part["sha256"]})
        good_parts.sort(key=lambda item: int(item["offset"], 16))
        entry = {"name": name, "chip": chip, "description": str(profile.get("description") or "")[:300],
                 "flash": flash_of(manifest.get("flash") if form == RELEASE_FORMAT else profile.get("flash")),
                 "parts": good_parts}
        if profile.get("warning"):
            entry["warning"] = str(profile["warning"])[:1000]
        if profile.get("note"):
            entry["note"] = str(profile["note"])[:1000]
        checked.append(entry)
    if not checked:
        raise refuse(f"it has no profile for {' or '.join(SUPPORTED_CHIPS)}")
    result = {
        "format": form,
        "name": str(manifest.get("name") or "PRG32 resident firmware")[:120],
        "version": version,
        "commit": str(manifest.get("commit") or "")[:64],
        "esp_idf": str(manifest.get("esp_idf") or "")[:32],
        "chips": [chip for chip in SUPPORTED_CHIPS if any(item["chip"] == chip for item in checked)],
        "abi": {"major": abi.get("major"), "minor": abi.get("minor"), "hash": str(abi.get("hash") or "")[:24]},
        "preserves": [str(item)[:32] for item in manifest.get("preserves") or [] if isinstance(item, str)][:MAX_PRESERVED],
        "profiles": checked,
    }
    if form == RELEASE_FORMAT:              # kept for pages written for format 1.0
        result["chip"] = CHIP
        result["flash"] = flash_of(manifest.get("flash"))
    return result


def manifest_part(manifest: dict[str, Any], file: str) -> dict[str, Any] | None:
    for profile in manifest["profiles"]:
        for part in profile["parts"]:
            if part["file"] == file:
                return part
    return None


# --- where releases come from -----------------------------------------------------------------

@dataclass
class Release:
    tag: str
    name: str
    published: str
    prerelease: bool
    # How to read the release's files: ("url", base ending in "/") or ("folder", path).
    where: tuple[str, str]
    # The manifest the kit reads: prg32-firmware-1.1.json when the release has it.
    manifest: str = MANIFEST_NAME


def _github_releases() -> list[Release]:
    repo = str(_config("PRG32_FIRMWARE_REPO", "riscv-prg32/PRG32"))
    api = str(_config("PRG32_FIRMWARE_API_URL", "https://api.github.com")).rstrip("/")
    downloads = str(_config("PRG32_FIRMWARE_DOWNLOAD_URL", "https://github.com")).rstrip("/")
    data = _json(_http_get(f"{api}/repos/{repo}/releases?per_page=30", MAX_LIST_BYTES,
                           accept="application/vnd.github+json", token=_token()))
    if not isinstance(data, list):
        raise FirmwareProblem(say("firmware", "GitHub sent an unexpected list of releases."), "upstream_error")
    releases = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = item.get("tag_name")
        assets = {asset.get("name") for asset in item.get("assets") or [] if isinstance(asset, dict)}
        manifests = [name for name in MANIFEST_NAMES if name in assets]
        if not isinstance(tag, str) or not TAG_PATTERN.match(tag) or not manifests:
            continue
        base = f"{downloads}/{repo}/releases/download/{urllib.parse.quote(tag, safe='')}/"
        releases.append(Release(tag, str(item.get("name") or tag)[:120], str(item.get("published_at") or "")[:10],
                                bool(item.get("prerelease")), ("url", base), manifests[0]))
    return releases


def _mirror_releases() -> list[Release]:
    """Releases in the mirror: folders holding a manifest (1.1 read first), or manifest URLs."""
    releases = []
    for location in mirror_locations():
        if "://" in location:
            manifest = validate_manifest(_json(_http_get(location, MAX_MANIFEST_BYTES)))
            base, _slash, name = location.rpartition("/")
            releases.append(Release(manifest["version"], manifest["name"], "", False, ("url", base + "/"),
                                    name if name in MANIFEST_NAMES else MANIFEST_NAME))
            continue
        folder = Path(location).expanduser()
        candidates = [folder] + sorted((item for item in folder.iterdir() if item.is_dir()), reverse=True) \
            if folder.is_dir() else []
        for candidate in candidates:
            path = next((candidate / name for name in MANIFEST_NAMES if (candidate / name).is_file()), None)
            if path is None or path.stat().st_size > MAX_MANIFEST_BYTES:
                continue
            try:
                manifest = validate_manifest(_json(path.read_bytes()))
            except FirmwareProblem:
                current_app.logger.warning("firmware mirror: %s is not a usable release", path)
                continue
            published = time.strftime("%Y-%m-%d", time.gmtime(path.stat().st_mtime))
            releases.append(Release(manifest["version"], manifest["name"], published, False, ("folder", str(candidate)),
                                    path.name))
    # Newest first, by publication day then tag; one release per tag.
    unique: dict[str, Release] = {}
    for release in sorted(releases, key=lambda item: (item.published, _version_key(item.tag)), reverse=True):
        unique.setdefault(release.tag, release)
    return list(unique.values())


def _version_key(tag: str) -> tuple:
    return tuple(int(part) if part.isdigit() else -1 for part in re.findall(r"\d+|[A-Za-z]+", tag))


def source_kind() -> str:
    return "mirror" if mirror_locations() else "github"


def releases(refresh: bool = False) -> tuple[list[Release], bool]:
    """(releases newest first, stale): the list is kept for PRG32_FIRMWARE_LIST_SECONDS.

    When the source cannot be reached and an older list is known, that list is used (stale).
    """
    key = json.dumps([source_kind(), mirror_locations(), str(_config("PRG32_FIRMWARE_REPO", "")),
                      str(_config("PRG32_FIRMWARE_API_URL", "")), str(cache_root())])
    now = time.time()
    with _lock:
        known = _listing if _listing.get("key") == key else {}
        if known and not refresh and now - known["time"] < _list_seconds():
            return known["data"], False
    try:
        found = _mirror_releases() if mirror_locations() else _github_releases()
    except FirmwareProblem:
        if known:
            return known["data"], True
        raise
    with _lock:
        _listing.clear()
        _listing.update({"key": key, "time": now, "data": found})
    return found, False


def release_named(tag: str) -> Release:
    if not TAG_PATTERN.match(tag or ""):
        raise FirmwareProblem(say("firmware", "There is no firmware release {tag}.", tag=str(tag)[:64]), "release_unknown", 404)
    for refresh in (False, True):
        found = next((item for item in releases(refresh)[0] if item.tag == tag), None)
        if found:
            return found
    raise FirmwareProblem(say("firmware", "There is no firmware release {tag}.", tag=tag), "release_unknown", 404)


# --- the cache on disk ---------------------------------------------------------------------------

def _release_cache(release: Release) -> Path:
    # Mirror and GitHub copies of the same tag are kept apart.
    return cache_root() / ("mirror" if source_kind() == "mirror" else "github") / release.tag


def _write_atomically(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".download-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _trim_cache(keep: Path) -> None:
    """Remove whole release folders, least recently used first, until the cache fits its limit."""
    root = cache_root()
    folders = [folder for kind in ("github", "mirror") if (root / kind).is_dir()
               for folder in (root / kind).iterdir() if folder.is_dir()]

    def size(folder: Path) -> int:
        return sum(item.stat().st_size for item in folder.rglob("*") if item.is_file())

    sizes = {folder: size(folder) for folder in folders}
    total = sum(sizes.values())
    for folder in sorted(folders, key=lambda item: item.stat().st_mtime):
        if total <= _cache_limit_bytes():
            break
        if folder == keep:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        total -= sizes[folder]


def _read_release_file(release: Release, file: str, limit: int) -> bytes:
    kind, where = release.where
    if kind == "folder":
        path = Path(where) / file
        if not path.is_file():
            raise FirmwareProblem(say("firmware", "The firmware mirror has no file {file}.", file=file), "not_found", 404)
        if path.stat().st_size > limit:
            raise FirmwareProblem(say("firmware", "{file} is larger than {limit} bytes.", file=file, limit=limit), "too_large")
        return path.read_bytes()
    return _http_get(where + urllib.parse.quote(file), limit)


def release_manifest(tag: str) -> dict[str, Any]:
    """The checked manifest of a release, from the cache or fetched once."""
    release = release_named(tag)
    folder = _release_cache(release)
    cached = folder / release.manifest
    if release.where[0] == "url" and cached.is_file():
        manifest = validate_manifest(_json(cached.read_bytes()))
    else:
        data = _read_release_file(release, release.manifest, MAX_MANIFEST_BYTES)
        manifest = validate_manifest(_json(data))
        if release.where[0] == "url":
            _write_atomically(cached, data)
            _trim_cache(folder)
    if manifest["version"] != release.tag:
        raise FirmwareProblem(say("firmware", "The manifest of release {tag} says it is version {version}.",
                                  tag=release.tag, version=manifest["version"]), "bad_manifest")
    return manifest


def release_part(tag: str, file: str) -> bytes:
    """One flash part of a release, checked against the manifest's size and SHA-256."""
    if not FILE_PATTERN.match(file or ""):
        raise FirmwareProblem(say("firmware", "This release has no flash part {file}.", file=str(file)[:160]), "not_found", 404)
    manifest = release_manifest(tag)
    part = manifest_part(manifest, file)
    if part is None:
        raise FirmwareProblem(say("firmware", "This release has no flash part {file}.", file=file), "not_found", 404)
    release = release_named(tag)
    folder = _release_cache(release)
    cached = folder / file
    if release.where[0] == "url" and cached.is_file():
        data = cached.read_bytes()
        if len(data) == part["size"] and hashlib.sha256(data).hexdigest() == part["sha256"]:
            os.utime(folder)            # recently used: trimmed last
            return data
        cached.unlink(missing_ok=True)
    data = _read_release_file(release, file, part["size"])
    if len(data) != part["size"] or hashlib.sha256(data).hexdigest() != part["sha256"]:
        if release.where[0] == "url":
            # The manifest may be the one that changed: forget it as well, so the next try starts afresh.
            shutil.rmtree(folder, ignore_errors=True)
        raise FirmwareProblem(say("firmware", "{file} does not match the SHA-256 in the release manifest. "
                                  "Nothing was kept; try again later.", file=file), "checksum_mismatch")
    if release.where[0] == "url":
        _write_atomically(cached, data)
        os.utime(folder)
        _trim_cache(folder)
    return data


def release_summary(release: Release) -> dict[str, Any]:
    entry: dict[str, Any] = {"tag": release.tag, "name": release.name, "published": release.published,
                             "prerelease": release.prerelease, "abi": None, "profiles": [], "problem": None}
    try:
        manifest = release_manifest(release.tag)
    except FirmwareProblem as problem:
        entry["problem"] = message_body(problem.args[0])
        return entry
    entry.update({"version": manifest["version"], "commit": manifest["commit"], "abi": manifest["abi"],
                  "format": manifest["format"], "chips": manifest["chips"],
                  "profiles": [profile["name"] for profile in manifest["profiles"]]})
    return entry


# --- the routes --------------------------------------------------------------------------------

def _refused(problem: FirmwareProblem):
    return jsonify({**message_body(problem.args[0]), "code": problem.code}), problem.status


@bp.get("/firmware")
def firmware_page():
    return render_template("firmware.html", firmware_source=source_kind())


@bp.get("/api/firmware/releases")
def api_releases():
    """Releases with a manifest, newest first, each with its ABI, chips and pin profiles."""
    include_pre = request.args.get("prereleases") in ("1", "true", "yes")
    try:
        found, stale = releases(refresh=request.args.get("refresh") in ("1", "true", "yes"))
    except FirmwareProblem as problem:
        return _refused(problem)
    listed = [item for item in found if include_pre or not item.prerelease][:MAX_RELEASES]
    return jsonify({
        "source": source_kind(),
        "repository": str(_config("PRG32_FIRMWARE_REPO", "riscv-prg32/PRG32")) if source_kind() == "github" else "",
        "format": RELEASE_FORMAT,
        "formats": [RELEASE_FORMAT, RELEASE_FORMAT_1_1],
        "chips": list(SUPPORTED_CHIPS),
        "stale": stale,
        "releases": [release_summary(item) for item in listed],
    })


@bp.get("/api/firmware/releases/<tag>")
def api_release(tag: str):
    try:
        manifest = release_manifest(tag)
    except FirmwareProblem as problem:
        return _refused(problem)
    return jsonify({"tag": tag, "manifest": manifest,
                    "files": f"/api/firmware/releases/{urllib.parse.quote(tag, safe='')}/files/"})


@bp.get("/api/firmware/releases/<tag>/files/<file>")
def api_release_file(tag: str, file: str):
    try:
        data = release_part(tag, file)
    except FirmwareProblem as problem:
        return _refused(problem)
    response = Response(data, mimetype="application/octet-stream")
    response.headers["Content-Disposition"] = f'attachment; filename="{file}"'
    response.headers["X-Content-SHA256"] = hashlib.sha256(data).hexdigest()
    return response


def init_app(app) -> None:
    app.register_blueprint(bp)
