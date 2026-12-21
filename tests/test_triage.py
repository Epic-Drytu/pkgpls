"""tools/triage.py without the network: which logs it sends, what it asks, what it prints."""

import io
import json

import pytest

import triage


@pytest.fixture
def no_key(monkeypatch, tmp_path):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr(triage, "KEY_FILE", tmp_path / "none.env")


def test_the_last_round_of_each_package(tmp_path):
    for name in ("canvas.1.log", "canvas.2.log", "canvas.10.log", "usb.1.log", "lxml.log"):
        (tmp_path / name).write_text(name)
    found = triage.last_logs(tmp_path)
    assert {package: path.name for package, path in found.items()} == {
        "canvas": "canvas.10.log",
        "lxml.log".removesuffix(".log"): "lxml.log",
        "usb": "usb.1.log",
    }


def test_packages_that_built_are_left_out():
    results = (
        "canvas OK rounds=4 | pixman-devel cairo-devel\n"
        "libpq no answer, round 3 | which libpq-devel\n"
        "github.com/linxGnu/grocksdb OK rounds=3 | gcc-c++ rocksdb-devel\n"
        "github.com/gotk3/gotk3/gtk no answer, round 1 |\n"
    )
    assert triage.built(results) == {"canvas", "github.com_linxGnu_grocksdb"}


def test_the_question_has_the_four_causes():
    body = triage.request_body("Package 'cairo' not found")
    question = body["questions"]["cause"]
    assert body["model"] == triage.MODEL and body["state"] == "Package 'cairo' not found"
    assert question["type"] == "choice"
    assert set(question["criteria"]) == {
        "missing_package",
        "version_too_old",
        "bug_in_the_package",
        "environment",
    }


def test_without_a_key_it_says_so_and_does_nothing(no_key, tmp_path, capsys, monkeypatch):
    def network(*_):
        raise AssertionError("asked Jev without a key")

    monkeypatch.setattr(triage.urllib.request, "urlopen", network)
    assert triage.main([str(tmp_path)]) == 0
    assert "skipped, no TYPESAFE_API_KEY" in capsys.readouterr().err


def test_the_key_file(monkeypatch, tmp_path):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    key = tmp_path / "typesafe.env"
    key.write_text("TYPESAFE_API_KEY=ts-123\n")
    monkeypatch.setattr(triage, "KEY_FILE", key)
    assert triage.api_key() == "ts-123"


def test_failed_builds_are_sorted_by_cause(monkeypatch, tmp_path, capsys):
    (tmp_path / "canvas.1.log").write_text("Package 'cairo' not found")
    (tmp_path / "usb.1.log").write_text("built")
    (tmp_path / "robotjs.3.log").write_text("error: implicit declaration of function 'strdup'")
    asked = []

    def jev(request, timeout):
        body = json.loads(request.data)
        asked.append(body["state"])
        assert request.get_header("Authorization") == "Bearer ts-123"
        cause = "missing_package" if "cairo" in body["state"] else "bug_in_the_package"
        answer = {
            "type": "choice",
            "choice": cause,
            "confidence": 0.4 if "strdup" in body["state"] else 0.99,
        }
        reply = {"model": "jev-1.14.0", "answers": {"cause": answer}, "usage": {}}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(triage.urllib.request, "urlopen", jev)
    monkeypatch.setenv("TYPESAFE_API_KEY", "ts-123")
    results = tmp_path / "results.txt"
    results.write_text(
        "usb OK rounds=1 |\ncanvas no answer, round 1 |\nrobotjs no answer, round 3 |\n"
    )
    assert triage.main([str(tmp_path), "--results", str(results)]) == 0
    out = capsys.readouterr().out
    assert sorted(asked) == [
        "Package 'cairo' not found",
        "error: implicit declaration of function 'strdup'",
    ]
    assert out.index("canvas") < out.index("robotjs")  # missing_package first
    assert "review" in next(line for line in out.splitlines() if "robotjs" in line)
    assert "1 for pkgpls" in out
    assert "  canvas: cairo.pc" in out  # what pkgpls reads: the loop back to its rules


def test_the_labelled_logs_are_there():
    labels = json.loads((triage.CASES / "labels.json").read_text())
    assert set(labels.values()) <= set(triage.CRITERIA)
    assert all((triage.CASES / "cases" / name).is_file() for name in labels)


def test_a_log_pkgpls_cannot_read_is_named_for_its_rules(monkeypatch, tmp_path, capsys):
    (tmp_path / "odd.1.log").write_text("weird-linker: libfrob is absent")

    def jev(request, timeout):
        answer = {"type": "choice", "choice": "missing_package", "confidence": 0.9}
        return io.BytesIO(json.dumps({"answers": {"cause": answer}}).encode())

    monkeypatch.setattr(triage.urllib.request, "urlopen", jev)
    monkeypatch.setenv("TYPESAFE_API_KEY", "ts-123")
    triage.main([str(tmp_path)])
    assert "odd: nothing: an error survey._ERRORS does not know" in capsys.readouterr().out


def test_another_server_needs_no_key(no_key, monkeypatch, tmp_path, capsys):
    (tmp_path / "canvas.1.log").write_text("Package 'cairo' not found")
    seen = []

    def local(request, timeout):
        seen.append((request.full_url, request.get_header("Authorization")))
        answer = {"type": "choice", "choice": "missing_package", "confidence": 0.9}
        return io.BytesIO(json.dumps({"answers": {"cause": answer}}).encode())

    monkeypatch.setattr(triage.urllib.request, "urlopen", local)
    triage.main([str(tmp_path), "--url", "http://localhost:8000/v1/systemone"])
    assert seen == [("http://localhost:8000/v1/systemone", None)]
