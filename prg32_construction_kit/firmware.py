"""PRG32 firmware releases: list them, fetch, check, cache and serve them (docs/firmware.md).

The PRG32 SDK publishes its resident ESP32-C6 firmware as GitHub releases. Each release has a
manifest, ``prg32-firmware.json`` (format ``prg32-firmware-release-1.0``, PRG32
docs/usage/firmware_releases.md), and three flash parts per pin profile: the bootloader, the
partition table and the application.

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
  sub-folder, or the folder itself, holds a ``prg32-firmware.json`` and its parts) or the
  ``http(s)://`` address of one ``prg32-firmware.json``; several are separated by commas. With a
  mirror, GitHub is never contacted.

Rules kept here, the same as the SDK's tools/prg32_flash_release.py:

- only the format ``prg32-firmware-release-1.0`` for ``esp32c6`` is accepted;
- every part is checked against its size and SHA-256 before it is cached and before it is served;
- a part is served only when the manifest names it; the bootloader, partition table and
  application must sit at 0x0, 0x8000 and 0x10000 and end before NVS (0x9000) and the cartridge
  slots (0x210000), so nothing the board keeps (Wi-Fi settings, calibration, cartridges, scores)
  can be overwritten by a release;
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
CHIP = "esp32c6"

# Where each part may be written (PRG32 profiles/partitions_prg32.csv). A part must start at its
# offset and end before the next region, so NVS (0x9000), phy_init (0xf000), the cartridge slots
# (0x210000) and scores (0x310000) are never written by a release.
PART_PLACES = {
    "bootloader": (0x0, 0x8000),
    "partition-table": (0x8000, 0x9000),
    "app": (0x10000, 0x210000),
}

TAG_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
FILE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,159}\.bin$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
PROFILE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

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
    """The manifest, checked against prg32-firmware-release-1.0 and the places above.

    Returns a copy with only the fields a page needs; raises FirmwareProblem otherwise.
    """
    def refuse(detail: str) -> FirmwareProblem:
        return FirmwareProblem(say("firmware", "This firmware release cannot be used: {detail}.", detail=detail),
                               "bad_manifest")

    if not isinstance(manifest, dict):
        raise refuse("the manifest is not a JSON object")
    if manifest.get("format") != RELEASE_FORMAT:
        raise refuse(f"its format is {str(manifest.get('format'))[:60]!r}, the kit reads {RELEASE_FORMAT}")
    if manifest.get("chip") != CHIP:
        raise refuse(f"it is for {str(manifest.get('chip'))[:30]!r}, not {CHIP}")
    version = manifest.get("version")
    if not isinstance(version, str) or not TAG_PATTERN.match(version):
        raise refuse("it has no valid version")
    profiles = manifest.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise refuse("it lists no pin profiles")
    abi = manifest.get("abi") if isinstance(manifest.get("abi"), dict) else {}
    flash = manifest.get("flash") if isinstance(manifest.get("flash"), dict) else {}
    checked: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    for profile in profiles:
        name = profile.get("name") if isinstance(profile, dict) else None
        if not isinstance(name, str) or not PROFILE_PATTERN.match(name) or name in {item["name"] for item in checked}:
            raise refuse("a pin profile has no valid name")
        parts = profile.get("parts") or []
        roles = [part.get("role") if isinstance(part, dict) else None for part in parts]
        if sorted(roles, key=str) != sorted(PART_PLACES):
            raise refuse(f"profile {name} must have exactly a bootloader, a partition-table and an app part")
        good_parts = []
        for part in parts:
            role, file = part["role"], part.get("file")
            try:
                offset = _offset(part.get("offset"))
            except ValueError:
                raise refuse(f"part {role} of {name} has no valid offset") from None
            size = part.get("size")
            start, end = PART_PLACES[role]
            if not isinstance(file, str) or not FILE_PATTERN.match(file) or file == MANIFEST_NAME:
                raise refuse(f"part {role} of {name} has no valid file name")
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                raise refuse(f"part {role} of {name} has no valid size")
            if offset != start or offset + size > end:
                raise refuse(f"part {role} of {name} would be written outside 0x{start:x}-0x{end:x}")
            if not isinstance(part.get("sha256"), str) or not SHA256_PATTERN.match(part["sha256"]):
                raise refuse(f"part {role} of {name} has no SHA-256")
            seen_files.add(file)
            good_parts.append({"role": role, "offset": f"0x{offset:x}", "file": file, "size": size,
                               "sha256": part["sha256"]})
        good_parts.sort(key=lambda item: int(item["offset"], 16))
        entry = {"name": name, "description": str(profile.get("description") or "")[:300], "parts": good_parts}
        if profile.get("warning"):
            entry["warning"] = str(profile["warning"])[:1000]
        checked.append(entry)
    return {
        "format": RELEASE_FORMAT,
        "name": str(manifest.get("name") or "PRG32 resident firmware")[:120],
        "version": version,
        "commit": str(manifest.get("commit") or "")[:64],
        "esp_idf": str(manifest.get("esp_idf") or "")[:32],
        "chip": CHIP,
        "abi": {"major": abi.get("major"), "minor": abi.get("minor"), "hash": str(abi.get("hash") or "")[:24]},
        "flash": {key: str(flash.get(key) or default)[:8]
                  for key, default in (("flash_mode", "dio"), ("flash_size", "4MB"), ("flash_freq", "80m"))},
        "preserves": [str(item)[:32] for item in manifest.get("preserves") or [] if isinstance(item, str)][:32],
        "profiles": checked,
    }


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
        if not isinstance(tag, str) or not TAG_PATTERN.match(tag) or MANIFEST_NAME not in assets:
            continue
        base = f"{downloads}/{repo}/releases/download/{urllib.parse.quote(tag, safe='')}/"
        releases.append(Release(tag, str(item.get("name") or tag)[:120], str(item.get("published_at") or "")[:10],
                                bool(item.get("prerelease")), ("url", base)))
    return releases


def _mirror_releases() -> list[Release]:
    """Releases in the mirror: folders holding a prg32-firmware.json, or manifest URLs."""
    releases = []
    for location in mirror_locations():
        if "://" in location:
            manifest = validate_manifest(_json(_http_get(location, MAX_MANIFEST_BYTES)))
            releases.append(Release(manifest["version"], manifest["name"], "", False,
                                    ("url", location.rsplit("/", 1)[0] + "/")))
            continue
        folder = Path(location).expanduser()
        candidates = [folder] + sorted((item for item in folder.iterdir() if item.is_dir()), reverse=True) \
            if folder.is_dir() else []
        for candidate in candidates:
            path = candidate / MANIFEST_NAME
            if not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
                continue
            try:
                manifest = validate_manifest(_json(path.read_bytes()))
            except FirmwareProblem:
                current_app.logger.warning("firmware mirror: %s is not a usable release", path)
                continue
            published = time.strftime("%Y-%m-%d", time.gmtime(path.stat().st_mtime))
            releases.append(Release(manifest["version"], manifest["name"], published, False, ("folder", str(candidate))))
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
    cached = folder / MANIFEST_NAME
    if release.where[0] == "url" and cached.is_file():
        manifest = validate_manifest(_json(cached.read_bytes()))
    else:
        data = _read_release_file(release, MANIFEST_NAME, MAX_MANIFEST_BYTES)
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
    """Releases with a prg32-firmware.json, newest first, each with its ABI and pin profiles."""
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
