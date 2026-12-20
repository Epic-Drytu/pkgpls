"""Run the script of action.yml the way GitHub does, inside a project that may be hostile."""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
from elfbuilder import write_elf

ROOT = Path(__file__).parents[1]
ACTION = ROOT / "action.yml"
pytestmark = pytest.mark.skipif(
    not ACTION.exists() or not shutil.which("bash"), reason="needs a checkout and bash"
)


def run_action(project: Path, **inputs: str) -> tuple[int, str, str]:
    script = textwrap.dedent(ACTION.read_text().partition("      run: |\n")[2])
    summary = project.parent / "summary"
    values = {"COMMAND": "scan", "DISTRO": "debian:13", "PATHS": ".", "IGNORE": "", **inputs}
    environ = {
        **os.environ,
        **{f"INPUT_{name}": value for name, value in values.items()},
        "SOURCE": str(ROOT / "src"),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=project, env=environ, capture_output=True, text=True, check=False, timeout=60,
    )  # fmt: skip
    return (
        done.returncode,
        done.stdout + done.stderr,
        summary.read_text() if summary.exists() else "",
    )


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    write_elf(folder / "a.so", ["libodbc.so.2", "```", "::add-mask::x"])
    return folder


def test_reports_to_the_log_and_the_summary(project):
    code, log, summary = run_action(project)
    assert code == 0
    assert "libodbc2" in log and "libodbc2" in summary


def test_modules_of_the_project_are_not_imported(project):
    for name in ("json", "argparse", "pkgpls", "sitecustomize"):
        (project / f"{name}.py").write_text("raise SystemExit('project code ran')")
    code, log, _ = run_action(project)
    assert code == 0 and "project code ran" not in log


def test_names_cannot_break_the_summary_or_command_the_runner(project):
    _, log, summary = run_action(project)
    assert "::add-mask" not in log
    assert all(line.startswith("    ") for line in summary.splitlines() if line)


def test_inputs_are_never_shell_code(project):
    for name in ("DISTRO", "PATHS", "IGNORE", "COMMAND"):
        run_action(project, **{name: "$(touch pwned)`touch pwned`; touch pwned"})
    assert not (project / "pwned").exists()


def test_failures_fail_the_job(project):
    assert run_action(project, COMMAND="remove")[0] == 2
    assert run_action(project, COMMAND="check")[0] == 2  # check has no distro
    assert run_action(project, PATHS="nowhere")[0] == 2
    assert run_action(project, COMMAND="check", DISTRO="")[0] == 1


def test_the_pre_commit_hook_runs_a_command_this_package_installs():
    from pathlib import Path

    import tomllib

    root = Path(__file__).parents[1]
    hook = (root / ".pre-commit-hooks.yaml").read_text()
    scripts = tomllib.loads((root / "pyproject.toml").read_text())["project"]["scripts"]
    assert "entry: pkgpls check\n" in hook and "pkgpls" in scripts
    assert "language: python\n" in hook and "pass_filenames: false\n" in hook
