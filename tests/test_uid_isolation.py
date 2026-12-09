"""The kit's user id must be its own (SEC-01): uid_isolation.py tells "own" from "shared".

A pretend /proc (status files and cwd links) stands in for Linux here; the real kernel count is
proved in CI's container job beside 300 processes of the kit's user id.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from prg32_construction_kit import build_sandbox, uid_isolation

KIT = 61032
OTHER = 1000


def make_proc(tmp_path: Path, processes: dict[int, tuple[int, int, int, str]]) -> Path:
    """processes: pid -> (uid, parent pid, threads, working folder)."""
    proc = tmp_path / "proc"
    for pid, (uid, parent, threads, cwd) in processes.items():
        folder = proc / str(pid)
        folder.mkdir(parents=True)
        (folder / "status").write_text(f"Name:\tx\nPPid:\t{parent}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n"
                                       f"Threads:\t{threads}\n")
        os.symlink(cwd, folder / "cwd")
    return proc


@pytest.fixture()
def linux(monkeypatch):
    def setup(proc: Path, kernel: int | None, me: int):
        monkeypatch.setattr(uid_isolation.sys, "platform", "linux")
        monkeypatch.setattr(uid_isolation, "PROC", str(proc))
        monkeypatch.setattr(uid_isolation, "kernel_count", lambda: kernel)
        monkeypatch.setattr(uid_isolation.os, "getuid", lambda: KIT)
        monkeypatch.setattr(uid_isolation.os, "getpid", lambda: me)
        monkeypatch.setattr(uid_isolation, "measure_apart", uid_isolation.measure)   # no child process here
        uid_isolation.forget()
    yield setup
    uid_isolation.forget()


def test_a_container_with_the_user_id_to_itself_is_own(tmp_path, linux):
    # pid 1 (the entrypoint) runs as the kit: everything in this container is the kit's.
    proc = make_proc(tmp_path, {1: (KIT, 0, 1, "/app"), 7: (KIT, 1, 33, "/app"), 9: (KIT, 7, 2, "/data/builds/x")})
    linux(proc, kernel=36, me=7)
    measured = uid_isolation.measure()
    assert measured.verdict == "own" and measured.in_container
    assert (measured.kernel, measured.visible, measured.own, measured.foreign) == (36, 36, 36, 0)


def test_processes_of_the_same_user_id_in_another_container_make_it_shared(tmp_path, linux):
    # The kernel counts 300 more than this container shows: another container uses the id.
    proc = make_proc(tmp_path, {1: (KIT, 0, 1, "/app"), 7: (KIT, 1, 33, "/app")})
    linux(proc, kernel=334, me=7)
    measured = uid_isolation.measure()
    assert measured.verdict == "shared" and measured.hidden == 300 and measured.foreign_visible == 0
    assert "300 outside this container" in measured.reason


def test_on_a_host_another_service_of_the_same_user_is_foreign(tmp_path, linux):
    # systemd (root) starts the kit's gunicorn; a person's shell runs as the same user.
    proc = make_proc(tmp_path, {1: (0, 0, 1, "/"), 50: (KIT, 1, 1, "/opt/kit"), 51: (KIT, 50, 16, "/opt/kit"),
                                80: (KIT, 1, 1, "/home/prg32"), 81: (KIT, 80, 9, "/home/prg32/other")})
    linux(proc, kernel=27, me=51)
    measured = uid_isolation.measure()
    assert measured.verdict == "shared" and not measured.in_container
    assert (measured.own, measured.foreign_visible, measured.hidden) == (17, 10, 0)


def test_a_tool_beside_the_server_is_the_kits_own(tmp_path, linux, monkeypatch):
    # An operator runs the record tool as the kit's user from the kit's folder: the server is
    # not a foreign process to it, nor the tool to the server.
    proc = make_proc(tmp_path, {1: (0, 0, 1, "/"), 50: (KIT, 1, 17, "/opt/kit"), 90: (0, 1, 1, "/root"),
                                91: (KIT, 90, 1, "/opt/kit")})
    monkeypatch.setattr(uid_isolation, "KIT_FOLDER", "/opt/kit")
    linux(proc, kernel=18, me=91)
    assert uid_isolation.measure().verdict == "own"


def test_a_few_processes_ending_while_we_count_are_not_foreign(tmp_path, linux):
    proc = make_proc(tmp_path, {1: (KIT, 0, 1, "/app"), 7: (KIT, 1, 30, "/app")})
    linux(proc, kernel=31 + uid_isolation.TOLERANCE, me=7)
    assert uid_isolation.measure().verdict == "own"


def test_outside_linux_it_cannot_tell(monkeypatch):
    monkeypatch.setattr(uid_isolation.sys, "platform", "darwin")
    measured = uid_isolation.measure()
    assert measured.verdict == "unknown" and measured.foreign is None


def test_the_policy_refuses_in_production_and_warns_elsewhere():
    assert uid_isolation.policy("", production=True) == "refuse"
    assert uid_isolation.policy("", production=False) == "warn"
    assert uid_isolation.policy("WARN", production=True) == "warn"
    with pytest.raises(ValueError):
        uid_isolation.policy("ignore", production=True)


def shared_server(tmp_path, linux):
    proc = make_proc(tmp_path, {1: (KIT, 0, 1, "/app"), 7: (KIT, 1, 33, "/app")})
    linux(proc, kernel=334, me=7)


def test_a_build_on_a_shared_user_id_is_refused_under_refuse(tmp_path, linux):
    shared_server(tmp_path, linux)
    settings = build_sandbox.SandboxSettings(mode="rlimit", shared_uid="refuse")
    with pytest.raises(build_sandbox.SandboxUnavailable, match="Cartridge builds are refused"):
        build_sandbox.prepare(settings, ["true"], tmp_path / "build", "true", 10)


def test_a_build_on_a_shared_user_id_goes_on_under_warn(tmp_path, linux):
    shared_server(tmp_path, linux)
    settings = build_sandbox.SandboxSettings(mode="rlimit", shared_uid="warn")
    assert build_sandbox.prepare(settings, ["true"], tmp_path / "build", "true", 10).mode == "rlimit"


def test_the_default_on_a_production_server_is_refuse(tmp_path, linux):
    shared_server(tmp_path, linux)
    settings = build_sandbox.SandboxSettings(mode="rlimit", production=True)
    with pytest.raises(build_sandbox.SandboxUnavailable):
        build_sandbox.require_own_uid(settings)


def test_the_setting_reaches_the_sandbox_from_the_configuration():
    assert build_sandbox.settings_from_config({"PRG32_BUILD_SHARED_UID": "warn"}).shared_uid == "warn"
    assert build_sandbox.settings_from_config({}).shared_uid == ""


def test_the_image_gives_the_kit_a_user_id_of_its_own():
    root = Path(__file__).resolve().parent.parent
    dockerfile = (root / "Dockerfile").read_text()
    assert "ARG KIT_UID=61032" in dockerfile and '-u "$KIT_UID"' in dockerfile
    assert "useradd -ms /bin/bash kit &&" not in dockerfile           # no longer the first free id (1000)
    assert "chown prg32-construction-kit -R" in (root / "docker" / "entrypoint.sh").read_text()


def test_the_server_measures_in_a_child_process():
    """A real child (macOS here: "unknown"); its answer comes back whole."""
    measured = uid_isolation.measure_apart()
    assert measured.uid == os.getuid() and measured.verdict in ("own", "shared", "unknown")
    assert measured.reason


def test_the_check_is_not_seen_by_a_test_that_records_build_commands(monkeypatch):
    """Tests replace subprocess.run to record what goes to the PRG32 builder; the check must not
    be among them (CI on dba1c97: test_package_builds_the_handwritten_assembly)."""
    seen = []
    monkeypatch.setattr(uid_isolation_subprocess(), "run", lambda *args, **kwargs: seen.append(args))
    uid_isolation.measure_apart()
    assert seen == []


def uid_isolation_subprocess():
    import subprocess

    return subprocess
