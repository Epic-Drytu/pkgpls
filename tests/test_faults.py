"""Faults a real machine produces: races, permissions, odd encodings, hostile files."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from elfbuilder import make_elf, write_elf

from pkgpls import scan as scan_module
from pkgpls.cli import main
from pkgpls.distro import host_distro_id, library_directories
from pkgpls.elf import ElfError, parse_elf, read_elf
from pkgpls.scan import find_missing, scan

SOURCE = Path(__file__).parents[1] / "src"
needs_permissions = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")


def run(*args: str, **options: object) -> subprocess.CompletedProcess[bytes]:
    environ = {**os.environ, "PYTHONPATH": str(SOURCE), **options.pop("env", {})}  # type: ignore[dict-item]
    command = [sys.executable, "-m", "pkgpls", *args]
    return subprocess.run(command, env=environ, timeout=60, check=False, **options)  # type: ignore[call-overload]


def test_a_file_that_shrinks_while_being_read_is_an_elf_error(tmp_path, monkeypatch):
    path = tmp_path / "a.so"
    path.write_bytes(make_elf(["liba.so"], vaddr=0x1000))
    real_open = os.open

    def open_then_shrink(*args, **options):
        descriptor = real_open(*args, **options)
        os.truncate(path, 20)
        return descriptor

    monkeypatch.setattr(os, "open", open_then_shrink)
    with pytest.raises(ElfError):
        read_elf(path)


def test_an_oversized_dynamic_table_is_refused_without_loading_it():
    data = bytearray(make_elf(["liba.so"]))
    struct.pack_into("<Q", data, 64 + 56 + 8, 4096)
    struct.pack_into("<Q", data, 64 + 56 + 32, 1 << 24)
    data = data.ljust(4096, b"\0") + struct.pack("<qQ", 1, 1) * (1 << 20)
    with pytest.raises(ElfError, match="dynamic table"):
        parse_elf(bytes(data))


def test_files_reported_as_empty_are_never_opened(tmp_path, monkeypatch):
    # Kernel files such as /proc/kmsg say they are empty and block whoever reads them.
    (tmp_path / "kmsg").touch()
    monkeypatch.setattr(scan_module, "read_elf", lambda path: pytest.fail(f"opened {path}"))
    assert scan([tmp_path], arch="x86_64", libc="glibc").unreadable == []


@needs_permissions
def test_a_link_into_a_forbidden_directory_is_reported(tmp_path):
    secret = write_elf(tmp_path / "locked" / "a.so", ["liba.so"])
    link = tmp_path / "app" / "a.so"
    link.parent.mkdir()
    link.symlink_to(secret)
    secret.parent.chmod(0)
    try:
        assert scan([link.parent], arch="x86_64", libc="glibc").unreadable == [link]
        ignored = scan([link.parent], arch="x86_64", libc="glibc", ignore=["*/app/*"])
        assert ignored.unreadable == []
    finally:
        secret.parent.chmod(0o755)


@needs_permissions
def test_a_forbidden_argument_is_a_clean_error(tmp_path, capsys):
    secret = write_elf(tmp_path / "locked" / "a.so")
    secret.parent.chmod(0)
    try:
        assert main(["scan", str(secret), "--distro", "debian:13"]) == 2
    finally:
        secret.parent.chmod(0o755)
    assert "Permission denied" in capsys.readouterr().err


def test_a_file_that_vanishes_before_the_check_stays_missing(tmp_path):
    gone = tmp_path / "gone.so"
    missing = find_missing({"liba.so": [gone]}, arch="x86_64", directories=[])
    assert missing == {"liba.so": [gone]}


def test_system_files_need_not_be_utf8(tmp_path):
    (tmp_path / "ld.so.conf").write_bytes(b"/opt/\xff\n/opt/good\n")
    (tmp_path / "ld-musl-x86_64.path").write_bytes(b"/opt/\xfe\n")
    (tmp_path / "os-release").write_bytes(b"NAME=\xff\nID=debian\nVERSION_ID=13\n")
    assert Path("/opt/good") in library_directories(tmp_path, {})
    assert host_distro_id(tmp_path / "os-release") == "debian:13"


@needs_permissions
def test_unreadable_loader_configuration_is_skipped(tmp_path):
    (tmp_path / "ld.so.conf").write_text("/opt/good\n")
    (tmp_path / "ld.so.conf").chmod(0)
    assert Path("/usr/lib") in library_directories(tmp_path, {})


def test_output_survives_a_terminal_that_cannot_show_the_path(tmp_path):
    path = write_elf(tmp_path / "acentuação.so", ["libnope.so"])
    done = run(
        "scan", str(path), "--distro=debian:13",
        capture_output=True, env={"PYTHONIOENCODING": "ascii"},
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert b"libnope.so" in done.stdout


def test_a_closed_pipe_ends_quietly(tmp_path):
    path = write_elf(tmp_path / "a.so", ["libnope.so"])
    reader, writer = os.pipe()
    os.close(reader)
    done = run("scan", str(path), "--distro=debian:13", stdout=writer, stderr=subprocess.PIPE)
    os.close(writer)
    assert done.stderr == b""
    assert done.returncode == 141


def test_a_full_disk_is_not_success(tmp_path):
    path = write_elf(tmp_path / "a.so", ["libnope.so"])
    with open("/dev/full", "wb") as full:
        done = run("scan", str(path), "--distro=debian:13", stdout=full, stderr=subprocess.PIPE)
    assert done.returncode == 2
    assert b"No space left" in done.stderr
    assert b"Traceback" not in done.stderr


def test_interrupting_ends_quietly(monkeypatch):
    def interrupt(args):
        raise KeyboardInterrupt

    monkeypatch.setattr("pkgpls.cli._run", interrupt)
    assert main(["scan", "."]) == 130


def test_ci_log_commands_in_names_are_neutralised(tmp_path, capsys):
    path = write_elf(tmp_path / "a.so", ["::add-mask::a", "x##[error]b"])
    main(["scan", str(path), "--distro", "debian:13"])
    output = capsys.readouterr().out
    assert "::" not in output
    assert "##[" not in output


def test_the_command_for_this_machine_lets_the_user_confirm(tmp_path, capsys, monkeypatch):
    # apt -y removes conflicting packages without asking.
    monkeypatch.setattr("pkgpls.cli.host_distro_id", lambda: "debian:13")
    path = str(write_elf(tmp_path / "a.so", ["libodbc.so.2"]))
    main(["scan", path])
    assert "\napt-get install --no-install-recommends libodbc2" in capsys.readouterr().out
    main(["scan", path, "--distro", "debian:13"])
    assert (
        "\napt-get install -y --no-remove --no-install-recommends libodbc2"
        in capsys.readouterr().out
    )


def test_a_log_that_is_not_utf8_is_still_read():
    # A build log from a machine set to Latin-1: bytes no UTF-8 decoder accepts
    log = b"\xc9chec \xe0 la compilation\nfatal error: zlib.h: No such file or directory\n\xff\xfe"
    result = run(
        "find", "-", "--distro", "debian:13", "--format", "packages", input=log, capture_output=True
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, b"zlib1g-dev\n", b"")


def test_the_mcp_server_answers_call_after_call_as_a_real_process(tmp_path):
    """Each tool call runs the command line inside the server, after stdin was read."""
    calls = [
        ("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}),
        ("tools/call", {"name": "find_package", "arguments": {"text": "zlib.h: No such file"}}),
        ("tools/call", {"name": "scan_files", "arguments": {"paths": [str(tmp_path)]}}),
        ("tools/call", {"name": "find_package", "arguments": {"text": "libfuse.so.2: cannot"}}),
    ]
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        for n, (method, params) in enumerate(calls)
    ]
    result = run("mcp", input="\n".join(lines).encode(), capture_output=True)
    answers = [json.loads(line) for line in result.stdout.splitlines()]
    assert [answer.get("error") for answer in answers] == [None] * 4
    assert [answer["result"].get("isError", False) for answer in answers[1:]] == [False] * 3
