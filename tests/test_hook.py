"""`pkgpls hook`: Claude Code hands it each shell result; it speaks up when a package is missing."""

import io
import json

import pytest
from mapbuilder import write_map

from pkgpls import cli, distro, hook
from pkgpls.verify import Check

FUSE_ERROR = (
    "Exit code 127\n./MyApp.AppImage: error while loading shared libraries: libfuse.so.2:"
    " cannot open shared object file: No such file or directory"
)


@pytest.fixture(autouse=True)
def fake_system(tmp_path_factory, monkeypatch):
    data = tmp_path_factory.mktemp("data")
    write_map(data / "ubuntu-24.04.txt.gz", {"libfuse.so.2": "libfuse2t64", "libGL.so.1": "libgl1"})
    monkeypatch.setattr(distro, "DATA", data)
    monkeypatch.setattr(hook, "host_distro_id", lambda: "ubuntu:24.04")
    monkeypatch.setattr(hook, "is_root", lambda: False)
    monkeypatch.setattr(hook, "is_installed", lambda name: False)
    monkeypatch.setattr(hook, "only_read", lambda command, output, failed: False)
    checked = []

    def fake_verify(packages):
        checked.append(list(packages))
        return [
            Check(
                p,
                "official",
                "2.9.9-8.1build1",
                "http://archive.ubuntu.com/ubuntu noble/universe",
                "Ubuntu archive, signatures checked by apt",
            )
            for p in packages
        ]

    monkeypatch.setattr(hook, "verify", fake_verify)
    return checked


def call(payload, capsys):
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    code = hook.main(io.StringIO(stdin))
    out = capsys.readouterr().out
    return code, (json.loads(out) if out else None)


def failure(error, command="./MyApp.AppImage"):
    return {
        "hook_event_name": "PostToolUseFailure",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "error": error,
    }


def test_a_failed_command_gets_the_package_checked_and_the_command(capsys):
    code, out = call(failure(FUSE_ERROR), capsys)
    assert code == 0
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUseFailure"
    context = out["hookSpecificOutput"]["additionalContext"]
    assert "libfuse.so.2" in context and "libfuse2t64" in context
    assert "official" in context and "http://archive.ubuntu.com/ubuntu noble/universe" in context
    assert "sudo apt-get install -y --no-remove --no-install-recommends libfuse2t64" in context
    assert "run the command that failed again" in context
    assert "password" in context  # sudo may ask for one, which the agent cannot type


def test_output_piped_through_tail_still_counts(capsys):
    """`cmd 2>&1 | tail` exits 0, so the error arrives with PostToolUse."""
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "python app.py 2>&1 | tail -5"},
        "tool_response": {
            "stdout": "OSError: libGL.so.1: cannot open shared object file",
            "stderr": "",
        },
    }
    _, out = call(payload, capsys)
    assert "libgl1" in out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"


def test_root_needs_no_sudo(monkeypatch, capsys):
    monkeypatch.setattr(hook, "is_root", lambda: True)
    context = call(failure(FUSE_ERROR), capsys)[1]["hookSpecificOutput"]["additionalContext"]
    assert "\napt-get install -y" in context and "sudo" not in context
    assert "password" not in context


def test_a_package_not_from_the_distribution_is_not_to_be_installed_unasked(monkeypatch, capsys):
    monkeypatch.setattr(
        hook,
        "verify",
        lambda packages: [
            Check(p, "third-party", "1", "https://ppa.example/x", "LP-PPA-x") for p in packages
        ],
    )
    context = call(failure(FUSE_ERROR), capsys)[1]["hookSpecificOutput"]["additionalContext"]
    assert "third-party" in context
    assert "Do not install" in context and "ask the user" in context
    assert "sudo apt-get install" not in context


@pytest.mark.parametrize(
    "payload",
    [
        failure("Exit code 1\nAssertionError: 2 != 3"),
        failure("Exit code 1\nfatal error: myproject/config.h: No such file or directory"),
        {**failure(FUSE_ERROR), "tool_name": "Edit"},
        {**failure(FUSE_ERROR), "is_interrupt": True},
        "not json",
        "[1, 2]",
        "",
        {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": 7},
        # Names in output that is not an error: a listing, a log of probes that were fine.
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "ls /usr/lib"},
            "tool_response": {"stdout": "libGL.so.1\nlibfuse.so.2\n", "stderr": ""},
        },
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "./configure"},
            "tool_response": {"stdout": "checking for fuse.h... no\nconfigure: done", "stderr": ""},
        },
    ],
)
def test_stays_quiet_otherwise(payload, capsys, fake_system):
    assert call(payload, capsys) == (0, None)
    assert fake_system == []


def test_in_a_container_it_does_not_answer_for_this_machine(capsys, fake_system):
    _, out = call(failure(FUSE_ERROR, command="docker run --rm app ./MyApp.AppImage"), capsys)
    context = out["hookSpecificOutput"]["additionalContext"]
    assert "libfuse.so.2" in context and "find_package" in context
    assert "sudo" not in context
    assert fake_system == []


def test_an_unsupported_machine_is_sent_to_find_package(monkeypatch, capsys, fake_system):
    monkeypatch.setattr(hook, "host_distro_id", lambda: None)
    context = call(failure(FUSE_ERROR), capsys)[1]["hookSpecificOutput"]["additionalContext"]
    assert "find_package" in context and "sudo" not in context


def test_never_fails_the_agent(monkeypatch, capsys):
    def broken(_):
        raise RuntimeError("boom")

    monkeypatch.setattr(hook, "verify", broken)
    assert call(failure(FUSE_ERROR), capsys)[0] == 0


def test_context_stays_under_claude_codes_limit(capsys):
    log = "\n".join(
        f"error while loading shared libraries: libfuse.so.{i}: cannot open" for i in range(4000)
    )
    _, out = call(failure(FUSE_ERROR + "\n" + log), capsys)
    assert len(out["hookSpecificOutput"]["additionalContext"]) <= hook.MAX_CONTEXT


def test_cli_runs_the_hook(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(failure(FUSE_ERROR))))
    assert cli.main(["hook"]) == 0
    assert "libfuse2t64" in capsys.readouterr().out


def test_every_error_the_reader_knows_passes_the_quick_look():
    """The hook looks for these words before it loads anything, so none may be missed."""
    from pkgpls import survey

    for pattern, _ in survey._ERRORS:
        assert any(sign in pattern.pattern.replace("\\", "") for sign in hook.SIGNS), pattern


def test_quick_look_skips_ordinary_output():
    assert not hook.might_be_missing("total 8\n-rw-r--r-- 1 lucas lucas 12 README.md\n")
    assert hook.might_be_missing(FUSE_ERROR)


def test_a_failed_gem_gets_what_its_mkmf_log_lacks(capsys, tmp_path, monkeypatch):
    write_map(distro.DATA / "ubuntu-24.04.txt.gz", {"pc:libzstd": "libzstd-dev"})
    log = tmp_path / "mkmf.log"
    log.write_text("checking for -lgit2\n/usr/bin/ld: cannot find -lzstd: No such file\n")
    error = (
        "ERROR: Failed to build gem native extension.\nchecking for -lgit2... *** extconf.rb "
        f"failed ***\nplease check the mkmf.log which can be found here:\n\n  {log}\n"
    )
    context = call(failure(error, "gem install rugged"), capsys)[1]["hookSpecificOutput"]
    assert "libzstd-dev" in context["additionalContext"]


def test_quick_look_sees_errors_in_other_languages():
    assert hook.might_be_missing("bash: linha 1: protoc: comando não encontrado\n")
    assert hook.might_be_missing("error fatal: zlib.h: No existe el archivo o el directorio\n")


def test_a_symbol_version_is_explained_not_installed(capsys, fake_system):
    write_map(
        distro.DATA / "ubuntu-24.04.txt.gz", {"libGL.so.1": "libgl1"}, "GLIBC=2.39 GLIBCXX=3.4.33"
    )
    error = "./app: /lib/x86_64-linux-gnu/libstdc++.so.6: version `CXXABI_1.3.17' not found"
    _, out = call(failure(error, "./app"), capsys)
    context = out["hookSpecificOutput"]["additionalContext"]
    assert "CXXABI_1.3.17" in context and "libstdc++ comes with the release" in context
    assert "apt-get" not in context and fake_system == []


WRONG = "Package 'glib-2.0' has version '2.84.4', required version is '>= 2.990'"


@pytest.mark.parametrize("command", ["./configure", "docker run app ./configure"])
def test_a_wrong_version_is_explained_not_installed(command, capsys, fake_system):
    _, out = call(failure(WRONG, command), capsys)
    context = out["hookSpecificOutput"]["additionalContext"]
    assert "glib-2.0" in context and "2.84.4" in context and ">= 2.990" in context
    assert "apt-get" not in context and "missing" not in context and fake_system == []


def test_a_command_that_worked_despite_a_wrong_version_is_left_alone(capsys):
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "cmake -B build"},
        "tool_response": {"stdout": WRONG, "stderr": ""},
    }
    assert call(payload, capsys) == (0, None)


def test_quick_look_sees_every_wrong_version():
    from test_survey import WRONG_VERSION

    assert all(hook.might_be_missing(text) for text, _ in WRONG_VERSION)


GL_ERROR = "OSError: libGL.so.1: cannot open shared object file"


def success(command, stdout, **more):
    return {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {"stdout": stdout, "stderr": ""},
        **more,
    }


@pytest.mark.parametrize(
    "command", ["cat app.py", "cd sub && sed -n 1,9p app.py; python3 x", "head {root}/sub/app.py"]
)
def test_an_error_written_in_a_source_file_was_read_not_hit(tmp_path, capsys, command):
    """A session that read this project's own source was told to install libgl1."""
    (tmp_path / "sub").mkdir()
    for folder in (tmp_path, tmp_path / "sub"):
        (folder / "app.py").write_text(f"# {GL_ERROR}\n")
    payload = success(command.format(root=tmp_path), f"# {GL_ERROR}", cwd=str(tmp_path))
    assert call(payload, capsys) == (0, None)


def test_an_error_that_a_program_hit_still_counts_when_its_source_is_named(tmp_path, capsys):
    (tmp_path / "app.py").write_text("import cv2\n")
    _, out = call(success("python3 app.py | tail", GL_ERROR, cwd=str(tmp_path)), capsys)
    assert "libgl1" in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize(
    "command",
    [
        "grep -rn 'cannot open|x' src | head",
        "git diff",
        "cd a && git log -p | head -50",
        "rg libGL",
    ],
)
def test_searching_the_source_is_not_an_error(command, capsys):
    assert call(success(command, GL_ERROR), capsys) == (0, None)


@pytest.mark.parametrize("command", ["cat build.log", "grep -n error build.log", "tail -5 out.txt"])
def test_reading_a_log_still_counts(command, capsys):
    assert call(success(command, GL_ERROR), capsys)[1]


def test_a_program_that_is_here_is_not_missing(monkeypatch, capsys):
    """It was missing somewhere else: in a sandbox, a chroot or another PATH."""
    monkeypatch.setattr(hook, "is_installed", lambda name: name == "gcc")
    assert call(failure("bash: line 1: gcc: command not found"), capsys) == (0, None)


def test_a_fifo_named_like_source_does_not_hang_the_hook(tmp_path, capsys):
    import os

    os.mkfifo(tmp_path / "app.py")
    assert call(success("cat app.py", GL_ERROR, cwd=str(tmp_path)), capsys)[1]


# The same hook under other agents, in the shapes their documentation and source give.
OTHER_AGENTS = {
    "codex": success("python3 app.py", "") | {"tool_response": GL_ERROR},
    "gemini": {
        "hook_event_name": "AfterTool",
        "tool_name": "run_shell_command",
        "tool_input": {"command": "python3 app.py"},
        "tool_response": {"llmContent": f"Output: {GL_ERROR}\nExit Code: 1", "returnDisplay": ""},
    },
    "qwen": {
        "hook_event_name": "PostToolUse",
        "tool_name": "run_shell_command",
        "tool_input": {"command": "python3 app.py"},
        "tool_response": {"llmContent": [{"text": GL_ERROR}], "returnDisplay": ""},
    },
}


@pytest.mark.parametrize("agent", OTHER_AGENTS)
def test_other_agents_get_the_same_answer(agent, capsys):
    payload = OTHER_AGENTS[agent]
    out = call(payload, capsys)[1]["hookSpecificOutput"]
    assert out["hookEventName"] == payload["hook_event_name"]
    assert (
        "sudo apt-get install" in out["additionalContext"] and "libgl1" in out["additionalContext"]
    )


def test_a_configure_that_failed_under_gemini_counts_its_probes(capsys):
    probe = "checking for fuse.h... no\nconfigure: error: stop"
    for code, expected in ((1, True), (0, False)):
        payload = json.loads(json.dumps(OTHER_AGENTS["gemini"]))
        text = f"Output: {probe}\n" + (f"Exit Code: {code}" if code else "")
        payload["tool_response"]["llmContent"] = text.replace("fuse.h", "GL-config")
        names = hook.names_missing(payload)
        assert bool(names) is expected


def test_a_renamed_package_gets_its_name_here(capsys):
    write_map(distro.DATA / "ubuntu-24.04.txt.gz", {"libasound.so.2": "libasound2t64"})
    write_map(distro.DATA / "ubuntu-22.04.txt.gz", {"libasound.so.2": "libasound2"})
    _, out = call(failure("E: Unable to locate package libasound2"), capsys)
    said = out["hookSpecificOutput"]["additionalContext"]
    assert "package:" not in said
    assert "libasound2 is in libasound2t64" in said


def test_a_package_with_only_a_newer_version_here_says_so(capsys):
    write_map(distro.DATA / "ubuntu-24.04.txt.gz", {"libtiff.so.6": "libtiff6"})
    write_map(distro.DATA / "ubuntu-22.04.txt.gz", {"libtiff.so.5": "libtiff5"})
    _, out = call(failure("E: Unable to locate package libtiff5"), capsys)
    said = out["hookSpecificOutput"]["additionalContext"]
    assert "ubuntu:24.04 has libtiff.so.6 (libtiff6) instead" in said
    assert "apt-get install" not in said


def test_the_gate_can_silence_it(monkeypatch, capsys):
    asked = []

    def gate(command, output, failed):
        asked.append((command, failed))
        return True

    monkeypatch.setattr(hook, "only_read", gate)
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": "./MyApp.AppImage"},
        "tool_response": {"stdout": FUSE_ERROR},
    }
    hook.main(io.StringIO(json.dumps(payload)))
    assert capsys.readouterr().out == ""
    assert asked == [("./MyApp.AppImage", False)]


def test_the_gate_is_not_asked_about_output_with_nothing_missing(monkeypatch, capsys):
    monkeypatch.setattr(hook, "only_read", lambda *_: pytest.fail("asked"))
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
        "tool_response": {"stdout": "a.txt  b.txt"},
    }
    hook.main(io.StringIO(json.dumps(payload)))
    assert capsys.readouterr().out == ""
