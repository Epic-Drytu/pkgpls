"""The optional model that tells errors a command hit from errors it only read."""

import io
import json
import urllib.request

import pytest

from pkgpls import gate

URL = {"PKGPLS_GATE_URL": "https://gate.example/v1/systemone"}


@pytest.fixture
def server(monkeypatch):
    sent = []
    reply = {"choice": gate.READ, "confidence": 0.9}

    def urlopen(request, timeout):
        sent.append((request, timeout))
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps({"answers": {"q": reply}}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return sent, reply


def ask(environ, tmp_path, output="libfoo.so.1: cannot open shared object file"):
    return gate.only_read("cat old.log", output, False, environ, tmp_path / "none.env")


def test_off_unless_configured(server, tmp_path):
    sent, _ = server
    assert not ask({}, tmp_path)
    assert not ask({"PKGPLS_GATE_URL": "file:///etc/passwd"}, tmp_path)
    assert sent == []


def test_silences_only_when_sure_that_it_was_read(server, tmp_path):
    sent, reply = server
    assert ask(URL, tmp_path)
    reply["confidence"] = gate.SURE - 0.01
    assert not ask(URL, tmp_path)
    reply.update(choice=gate.HIT, confidence=0.99)
    assert not ask(URL, tmp_path)
    assert all(timeout == gate.TIMEOUT for _, timeout in sent)


@pytest.mark.parametrize("trouble", [TimeoutError(), OSError("refused"), KeyError("answers")])
def test_any_failure_leaves_the_hook_as_it_was(monkeypatch, tmp_path, trouble):
    def urlopen(request, timeout):
        raise trouble

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert not ask(URL, tmp_path)


def test_sends_the_key_and_the_model_and_no_home_folder(server, tmp_path):
    sent, _ = server
    config = {**URL, "TYPESAFE_API_KEY": "k", "PKGPLS_GATE_MODEL": "jev-1.16.0"}
    ask(config, tmp_path, output="/home/ana/app: libfoo.so.1: cannot open shared object file")
    request, _ = sent[0]
    body = json.loads(request.data)
    assert request.get_header("Authorization") == "Bearer k"
    assert body["model"] == "jev-1.16.0"
    assert "/home/ana" not in body["state"] and "~/app" in body["state"]
    assert set(body["questions"]["q"]["criteria"]) == {gate.HIT, gate.READ}


def test_a_local_model_needs_no_key(server, tmp_path):
    sent, _ = server
    ask({"PKGPLS_GATE_URL": "http://127.0.0.1:8000/v1/systemone"}, tmp_path)
    assert sent[0][0].get_header("Authorization") is None


def test_reads_the_config_file_and_the_environment_wins(tmp_path):
    path = tmp_path / "gate.env"
    path.write_text(
        "# mine\nPKGPLS_GATE_URL=http://127.0.0.1:8000/v1/systemone\nPKGPLS_GATE_MODEL='a'\nOTHER=x\n"
    )
    found = gate.settings({"PKGPLS_GATE_MODEL": "b", "HOME": "/x"}, path)
    assert found == {
        "PKGPLS_GATE_URL": "http://127.0.0.1:8000/v1/systemone",
        "PKGPLS_GATE_MODEL": "b",
    }


def test_the_state_is_the_command_and_the_end_of_the_output():
    text = gate.state("x" * 2000, "\n".join(f"line {i}" for i in range(500)), True)
    assert text.startswith("$ " + "x" * gate.COMMAND_CHARS + "\n(exit: failed)")
    assert "line 499" in text and "line 400" not in text
