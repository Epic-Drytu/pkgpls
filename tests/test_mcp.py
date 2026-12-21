import io
import json

import pytest
from elfbuilder import write_elf

from pkgpls import mcp

NEW = "2026-07-28"
META = {
    "io.modelcontextprotocol/protocolVersion": NEW,
    "io.modelcontextprotocol/clientCapabilities": {},
}


def talk(*messages):
    """Send JSON-RPC messages, one per line, and return the answers."""
    lines = "".join(
        (message if isinstance(message, str) else json.dumps(message)) + "\n"
        for message in messages
    )
    out = io.StringIO()
    mcp.serve(io.StringIO(lines), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def request(method, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def call(name, arguments, meta=None):
    params = {"name": name, "arguments": arguments}
    if meta:
        params["_meta"] = meta
    (answer,) = talk(request("tools/call", params))
    return answer["result"]


@pytest.mark.parametrize(
    ("asked", "agreed"),
    [("2025-06-18", "2025-06-18"), ("2025-11-25", "2025-11-25"), ("1999-01-01", "2025-11-25")],
)
def test_initialize_agrees_on_a_version(asked, agreed):
    params = {
        "protocolVersion": asked,
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    (answer,) = talk(request("initialize", params))
    result = answer["result"]
    assert result["protocolVersion"] == agreed
    assert result["serverInfo"]["name"] == "pkgpls"
    assert "tools" in result["capabilities"]
    assert "debian:13" in result["instructions"]


def test_notifications_get_no_answer():
    assert talk({"jsonrpc": "2.0", "method": "notifications/initialized"}) == []


def test_tools_are_listed_in_a_stable_order_and_only_read():
    (answer,) = talk(request("tools/list"))
    tools = answer["result"]["tools"]
    names = [tool["name"] for tool in tools]
    assert names == ["find_package", "verify_packages", "scan_files", "where_runs"]
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"
        assert tool["annotations"]["readOnlyHint"] is True
        assert "guess" in tool["description"] or tool["name"] != "find_package"


def test_find_package_answers_with_the_package():
    result = call(
        "find_package",
        {"text": "libGL.so.1: cannot open shared object file", "distro": "debian:13"},
    )
    assert result["isError"] is False
    assert result["structuredContent"]["libGL.so.1"]["debian:13"]["package"] == "libgl1"
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]


def test_find_package_takes_text_that_looks_like_an_option():
    result = call("find_package", {"text": "-lz", "distro": "debian:13"})
    assert result["structuredContent"]["-lz"]["debian:13"]["package"] == "zlib1g-dev"


def test_find_package_never_reads_the_protocol_stream():
    result = call("find_package", {"text": "-"})
    assert result["isError"] is True


def test_a_wrong_distro_is_a_tool_error_with_the_choices():
    result = call("find_package", {"text": "libz.so.1", "distro": "nope:1"})
    assert result["isError"] is True
    assert "debian:13" in result["content"][0]["text"]


def test_scan_files_reads_a_directory(tmp_path):
    write_elf(tmp_path / "app", ["libGL.so.1", "libc.so.6"])
    result = call("scan_files", {"paths": [str(tmp_path)], "distro": "debian:13"})
    assert result["isError"] is False
    assert result["structuredContent"]["packages"] == ["libgl1"]


def test_where_runs_tells_each_release(tmp_path):
    write_elf(tmp_path / "app", ["libc.so.6"])
    result = call("where_runs", {"paths": [str(tmp_path)]})
    # Clients of the 2025 protocol only take an object here.
    releases = {verdict["distro"] for verdict in result["structuredContent"]["releases"]}
    assert {"debian:13", "alpine:3.25"} <= releases


def test_missing_arguments_are_a_tool_error():
    assert call("scan_files", {})["isError"] is True


def test_unknown_tool_is_a_protocol_error():
    (answer,) = talk(request("tools/call", {"name": "rm", "arguments": {}}))
    assert answer["error"]["code"] == -32602


@pytest.mark.parametrize(
    ("message", "code"),
    [("{not json", -32700), (json.dumps(request("nope")), -32601), ("[1, 2]", -32600)],
)
def test_bad_messages_get_json_rpc_errors(message, code):
    (answer,) = talk(message)
    assert answer["error"]["code"] == code


def test_ping_and_unknown_notifications():
    assert talk(request("ping"), {"jsonrpc": "2.0", "method": "notifications/x"}) == [
        {"jsonrpc": "2.0", "id": 1, "result": {}}
    ]


def test_stateless_discover():
    (answer,) = talk(request("server/discover", {"_meta": META}))
    result = answer["result"]
    assert NEW in result["supportedVersions"]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] >= 0 and result["cacheScope"] == "public"
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "pkgpls"


def test_stateless_tool_call_marks_the_result():
    result = call("find_package", {"text": "zlib.h", "distro": "debian:13"}, meta=META)
    assert result["resultType"] == "complete"
    assert result["structuredContent"]["zlib.h"]["debian:13"]["package"] == "zlib1g-dev"


def test_stateless_tools_list_is_cacheable():
    (answer,) = talk(request("tools/list", {"_meta": META}))
    assert answer["result"]["cacheScope"] == "public"


def test_unsupported_version_lists_the_supported_ones():
    meta = {**META, "io.modelcontextprotocol/protocolVersion": "2099-01-01"}
    (answer,) = talk(request("tools/list", {"_meta": meta}))
    assert answer["error"]["code"] == -32022
    assert answer["error"]["data"]["requested"] == "2099-01-01"
    assert NEW in answer["error"]["data"]["supported"]


def test_huge_inputs_are_refused_quickly():
    assert call("find_package", {"text": "x" * (mcp.MAX_TEXT + 1)})["isError"] is True
    assert call("scan_files", {"paths": ["/"] * (mcp.MAX_PATHS + 1)})["isError"] is True


def test_a_huge_message_does_not_end_the_session():
    answers = talk("[" * 100_000, request("ping"))
    assert answers[0]["error"]["code"] in (-32700, -32600)
    assert answers[1]["result"] == {}


def test_verify_packages_reports_where_each_package_comes_from(monkeypatch):
    from pkgpls import verify
    from pkgpls.verify import Check

    def fake(packages, **_):
        return [
            Check(p, "official", "1.0", "http://deb.debian.org/debian trixie/main")
            for p in packages
        ]

    monkeypatch.setattr(verify, "verify", fake)
    monkeypatch.setattr("pkgpls.cli.verify", fake)
    result = call("verify_packages", {"packages": ["libfuse2t64"]})
    report = result["structuredContent"]
    assert report["all_official"] is True
    assert report["packages"][0]["verdict"] == "official"


@pytest.mark.parametrize("packages", [[], [1], ["x"] * 65])
def test_verify_packages_wants_a_short_list_of_names(packages):
    assert call("verify_packages", {"packages": packages})["isError"] is True


def test_instructions_describe_the_loop_from_error_to_install():
    (answer,) = talk(request("initialize", {"protocolVersion": "2025-06-18"}))
    text = answer["result"]["instructions"]
    assert "find_package" in text and "verify_packages" in text
    assert "without asking" in text


def test_the_install_buttons_start_this_server():
    """The Cursor and VS Code buttons in the README carry their config inside the link."""
    import base64
    import re
    import urllib.parse
    from pathlib import Path

    readme = (Path(__file__).parents[1] / "README.md").read_text()
    cursor = re.findall(r"cursor\.com/en/install-mcp\?name=pkgpls&config=([\w%]+)", readme)
    vscode = re.findall(r"vscode\.dev/redirect/mcp/install\?name=pkgpls&config=([\w%.-]+)", readme)
    assert cursor and vscode
    for config in cursor:
        decoded = json.loads(base64.b64decode(urllib.parse.unquote(config)))
        assert decoded == {"command": "uvx", "args": ["pkgpls", "mcp"]}
    for config in vscode:
        decoded = json.loads(urllib.parse.unquote(config))
        assert decoded["command"] == "uvx" and decoded["args"] == ["pkgpls", "mcp"]


def test_the_gemini_extension_starts_this_server_at_this_version():
    from pathlib import Path

    import tomllib

    root = Path(__file__).parents[1]
    extension = json.loads((root / "gemini-extension.json").read_text())
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    plugin = json.loads((root / ".claude-plugin" / "plugin.json").read_text())
    assert extension["version"] == project["version"] == plugin["version"]
    # One launcher for both: pkgpls if installed, else uvx, else pipx. Antigravity installs
    # the extension on machines without uv, where uvx alone started nothing
    server = extension["mcpServers"]["pkgpls"]
    assert server == plugin["mcpServers"]["pkgpls"]
    script = server["args"][1]
    assert server["command"] == "sh"
    assert script.index("exec pkgpls mcp") < script.index("exec uvx") < script.index("pipx run")
    assert (root / extension["contextFileName"]).is_file()


# Rules of the APIs that MCP clients hand these tools to: OpenAI, Gemini, Qwen, Claude
def test_every_vendor_takes_the_tools():
    import re

    for tool in mcp.TOOLS:
        # Claude Code and Gemini CLI prefix the names, and the whole has 64 characters at most
        for prefix in ("mcp__plugin_pkgpls_pkgpls__", "mcp_pkgpls_"):
            assert re.fullmatch(r"[a-zA-Z0-9_-]{1,63}", prefix + tool["name"])
        assert len(tool["description"]) <= 1024
        schema = tool["inputSchema"]
        assert schema["type"] == "object" and set(schema["required"]) <= set(schema["properties"])
        for value in schema["properties"].values():
            assert value["type"] in ("string", "array") and value["description"]
            assert set(value) <= {"type", "description", "items", "minItems", "maxItems"}


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("scan_files", {"paths": "{app}", "distro": "Debian 13"}),
        ("scan_files", {"paths": '["{app}"]', "distro": "debian:trixie"}),
        ("scan_files", '{"paths": ["{app}"], "distro": "debian:13"}'),
        ("find_package", {"text": ["libz.so.1: cannot open shared object file"]}),
        ("find_package", {"text": "libz.so.1", "distro": "null"}),
    ],
)
def test_arguments_as_weaker_models_write_them(tool, arguments, tmp_path):
    app = tmp_path / "app"
    write_elf(app, needed=["libz.so.1"])
    raw = json.dumps(arguments).replace("{app}", str(app))
    [answer] = talk(request("tools/call", {"name": tool, "arguments": json.loads(raw)}))
    assert answer["result"]["isError"] is False
    assert "zlib" in answer["result"]["content"][0]["text"]


def test_package_names_in_one_string():
    assert mcp._argv("verify_packages", {"packages": "gcc, make"})[-2:] == ["gcc", "make"]


def test_find_package_answers_for_this_machine_unless_asked_for_all(monkeypatch):
    # Without a distro, agents got 22 releases and asked again with theirs.
    monkeypatch.setattr(mcp, "host_distro_id", lambda: "debian:13")
    assert mcp._argv("find_package", {"text": "libz.so.1"})[3:5] == ["--distro", "debian:13"]
    assert "--distro" not in mcp._argv("find_package", {"text": "libz.so.1", "distro": "all"})
    monkeypatch.setattr(mcp, "host_distro_id", lambda: None)  # a release pkgpls does not know
    assert "--distro" not in mcp._argv("find_package", {"text": "libz.so.1"})
