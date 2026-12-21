"""A Model Context Protocol server on stdin and stdout, so coding agents can call pkgpls.

It speaks the stateless protocol of 2026-07-28 and the earlier one, with its initialize step,
that most clients still use. The tools only read: installing stays with the agent and its user.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
from collections.abc import Callable, Mapping
from typing import IO, Any

from . import cli
from .distro import host_distro_id, supported

STATELESS = "2026-07-28"
# Versions with an initialize step, newest first. Ours need nothing they changed.
HANDSHAKE = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
_VERSION = "io.modelcontextprotocol/protocolVersion"
_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
_DAY_MS = 24 * 60 * 60 * 1000

_PARSE_ERROR, _INVALID_REQUEST, _NO_METHOD, _INVALID_PARAMS = -32700, -32600, -32601, -32602
_INTERNAL = -32603
_UNSUPPORTED_VERSION = -32022
# Limits on what a client can ask for, so that a runaway agent cannot tie the machine up.
MAX_TEXT = 4 * 1024 * 1024  # a long build log
MAX_PATHS = 256
MAX_VERIFY = 64

_DISTRO = {
    "type": "string",
    "description": "A release such as debian:13, ubuntu:24.04, fedora:45, rhel:9, alpine:3.25, "
    "arch. Omit it for this machine's release; 'all' for every release (find_package).",
}
_PATHS = {
    "type": "array",
    "items": {"type": "string"},
    "minItems": 1,
    "description": "Files or directories: a virtualenv, node_modules, an unpacked app, a binary.",
}
_READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "find_package",
        "title": "Package for a missing library, header, module or program",
        "description": (
            "Name the Linux package that provides what an error says is missing. Use it instead "
            "of guessing package names, apt-file, dnf provides or a web search, and before "
            "writing apt-get, dnf, apk, pacman or zypper install lines. It reads loader errors "
            "('libGL.so.1: cannot open shared object file'), compiler and linker errors "
            "('fatal error: openssl/ssl.h', '-lz'), pkg-config, Meson, Cargo, CMake "
            "('Could NOT find ZLIB') and configure output, and what a Python built from source "
            "lacks. Give it the whole output or build log in one call: it reads every missing "
            "name at once. It answers from the official "
            "package indexes of 22 releases, with the install command for each. When the library "
            "is installed with a version the build does not take, it says so instead. It "
            "also takes package names the package manager does not find, such as libasound2 or "
            "libssl-dev, and gives this release's name for the same files. For a file you have, "
            "use scan_files or where_runs, not ldd output. Then verify_packages, once."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The error message or build log."},
                "distro": _DISTRO,
            },
            "required": ["text"],
        },
        "annotations": _READ_ONLY,
    },
    {
        "name": "verify_packages",
        "title": "Where packages would be installed from",
        "description": (
            "Before installing packages on this machine, tell for each one which repository the "
            "package manager would take it from and whether that repository's signatures are "
            "checked: official (the distribution's own signed repositories), third-party (a "
            "repository added here, signed with its own key), unsigned, or not found. Give it "
            "the package names find_package returned. Install official packages; ask the user "
            "before installing any other. It also says which are installed already (apt), so "
            "there is no need to ask dpkg afterwards."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "packages": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_VERIFY,
                    "description": "Package names, such as libfuse2t64.",
                }
            },
            "required": ["packages"],
        },
        # It asks the package manager, which may refresh its metadata from the network.
        "annotations": {**_READ_ONLY, "openWorldHint": True},
    },
    {
        "name": "scan_files",
        "title": "Packages that native files need",
        "description": (
            "Read every native library and executable under the paths and list the system "
            "packages a Linux release needs for all of them, with one install command. Use it "
            "for a Dockerfile, after pip or npm install, or when a program fails one missing "
            "library at a time. It also reports symbol versions (GLIBC_2.38, GLIBCXX_3.4.32, "
            "CXXABI_1.3.15, GCC_14.0.0) the release is too old for. It reads only what the files "
            "themselves ask for, which ldd does not: ldd adds what this machine's copies of those "
            "libraries need, and that can differ on another release. For more than one release, "
            "call where_runs once instead of scan_files for each."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"paths": _PATHS, "distro": _DISTRO},
            "required": ["paths"],
        },
        "annotations": _READ_ONLY,
    },
    {
        "name": "where_runs",
        "title": "Releases where native files can run",
        "description": (
            "Tell, for each of 22 Linux releases, whether these native files can run there and "
            "what to install, or why they cannot: a glibc that is too old, or musl. Use it to "
            "choose a base image, before shipping a binary, or to write install lines for "
            "several images at once. One call covers every release."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"paths": _PATHS},
            "required": ["paths"],
        },
        "annotations": _READ_ONLY,
    },
]


def _instructions() -> str:
    return (
        "pkgpls answers from the official package indexes of these Linux releases: "
        f"{', '.join(supported())}. Prefer it to guessing package names, which change between "
        "releases and are renamed over time.\n"
        "When a command you ran fails because a shared library, a header, a pkg-config module "
        "or a Python module is missing, do not ask the user to paste the error: call "
        "find_package with the command's output yourself, with the distro of the system the "
        "command ran on (by default, this machine's), and with the whole output, not one call "
        "per library. Then call verify_packages once with the packages for this machine. "
        "Install "
        "the ones it calls official with the install command, then run the command that "
        "failed again, and repeat until it passes. Never install a package that is not "
        "official without asking the user. The tools only read: installing is your command, "
        "under the user's permission settings."
    )


def _strings(value: object) -> object:
    """A list, also when a model wrote it as text: '["gcc"]' or, for one item, 'gcc'."""
    if isinstance(value, str) and value.strip():
        with contextlib.suppress(ValueError):
            if isinstance(items := json.loads(value), list):
                return items
        return [value]
    return value


def _argv(name: str, arguments: Mapping[str, Any]) -> list[str]:
    distro = arguments.get("distro")
    if str(distro).strip().lower() in ("null", "none"):
        distro = None
    if name == "find_package" and not distro:
        distro = host_distro_id()  # agents asked again with this machine's release anyway
    if str(distro).strip().lower() == "all":
        distro = None
    option = ["--distro", str(distro)] if distro else []
    if name == "find_package":
        text = arguments.get("text")
        if isinstance(text, list) and all(isinstance(line, str) for line in text):
            text = "\n".join(text)
        if not isinstance(text, str) or not text.strip() or text.strip() == "-":
            raise ValueError("text must be the error message or the log")
        if len(text) > MAX_TEXT:
            raise ValueError(f"text is longer than {MAX_TEXT} characters: give the end of the log")
        # After --, text that starts with a dash is not taken for an option.
        return ["find", "--format", "json", *option, "--", text]
    if name == "verify_packages":
        packages = _strings(arguments.get("packages"))
        if isinstance(packages, list) and len(packages) == 1 and isinstance(packages[0], str):
            packages = re.split(r"[\s,]+", packages[0].strip())
        if (
            not isinstance(packages, list)
            or not packages
            or not all(isinstance(p, str) for p in packages)
        ):
            raise ValueError("packages must be a list of package names")
        if len(packages) > MAX_VERIFY:
            raise ValueError(f"more than {MAX_VERIFY} packages")
        return ["verify", "--format", "json", "--", *packages]
    paths = _strings(arguments.get("paths"))
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        raise ValueError("paths must be a list of files or directories")
    if len(paths) > MAX_PATHS:
        raise ValueError(f"more than {MAX_PATHS} paths: give their parent directories")
    if name == "scan_files":
        return ["scan", "--format", "json", *option, "--", *paths]
    return ["where", "--format", "json", "--", *paths]


def _run(name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
    try:
        argv = _argv(name, arguments)
    except ValueError as error:
        return _failure(str(error))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as stop:  # argparse
            code = stop.code if isinstance(stop.code, int) else 2
    try:
        report = json.loads(out.getvalue())
    except ValueError:
        return _failure(err.getvalue().strip() or f"pkgpls exited with {code}")
    if not isinstance(report, dict):  # clients of the 2025 protocol only take an object
        report = {"releases": report}
    text = json.dumps(report, indent=2)
    if err.getvalue().strip():
        text += "\n\n" + err.getvalue().strip()
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": report,
        "isError": False,
    }


def _failure(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


class _ProtocolError(Exception):
    def __init__(self, code: int, message: str, data: object = None) -> None:
        super().__init__(message)
        self.code, self.data = code, data


def _initialize(params: Mapping[str, Any]) -> dict[str, Any]:
    asked = params.get("protocolVersion")
    return {
        "protocolVersion": asked if asked in HANDSHAKE else HANDSHAKE[0],
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": _server_info(),
        "instructions": _instructions(),
    }


def _discover(_: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "supportedVersions": [STATELESS, *HANDSHAKE],
        "capabilities": {"tools": {"listChanged": False}},
        "instructions": _instructions(),
        "ttlMs": _DAY_MS,
        "cacheScope": "public",
    }


def _list_tools(_: Mapping[str, Any]) -> dict[str, Any]:
    return {"tools": TOOLS, "ttlMs": _DAY_MS, "cacheScope": "public"}


def _call_tool(params: Mapping[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    if name not in {tool["name"] for tool in TOOLS}:
        raise _ProtocolError(_INVALID_PARAMS, f"unknown tool: {name!r}")
    arguments = params.get("arguments") or {}
    if isinstance(
        arguments, str
    ):  # the OpenAI API writes them as text, and some clients pass it on
        with contextlib.suppress(ValueError):
            arguments = json.loads(arguments)
    if not isinstance(arguments, Mapping):
        raise _ProtocolError(_INVALID_PARAMS, "arguments must be an object")
    return _run(str(name), arguments)


_METHODS: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
    "initialize": _initialize,
    "server/discover": _discover,
    "tools/list": _list_tools,
    "tools/call": _call_tool,
    "ping": lambda _: {},
}
# Fields that only the stateless protocol has.
_STATELESS_ONLY = ("ttlMs", "cacheScope")


def _server_info() -> dict[str, str]:
    return {"name": "pkgpls", "version": cli._version()}


def _answer(message: object) -> dict[str, Any] | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise _ProtocolError(_INVALID_REQUEST, "expected one JSON-RPC 2.0 message")
    method, params = message.get("method"), message.get("params") or {}
    if "id" not in message:
        return None  # a notification, such as notifications/initialized
    if not isinstance(params, dict):
        raise _ProtocolError(_INVALID_PARAMS, "params must be an object")
    meta = params.get("_meta") or {}
    stateless = isinstance(meta, dict) and _VERSION in meta
    if stateless and meta[_VERSION] != STATELESS:
        supported_versions = [STATELESS, *HANDSHAKE]
        data = {"supported": supported_versions, "requested": meta[_VERSION]}
        raise _ProtocolError(_UNSUPPORTED_VERSION, "unsupported protocol version", data)
    handler = _METHODS.get(str(method))
    if handler is None or (method == "initialize" and stateless):
        raise _ProtocolError(_NO_METHOD, f"method not found: {method}")
    result = handler(params)
    if stateless:
        result = {**result, "resultType": "complete", "_meta": {_SERVER_INFO: _server_info()}}
    else:
        result = {key: value for key, value in result.items() if key not in _STATELESS_ONLY}
    return result


def serve(stdin: IO[str], stdout: IO[str]) -> None:
    """Answer one JSON-RPC message per line until the client closes stdin."""
    for line in stdin:
        if not line.strip():
            continue
        response = _respond(line)
        if response is None:
            continue
        stdout.write(json.dumps(response) + "\n")
        stdout.flush()


def _respond(line: str) -> dict[str, Any] | None:
    try:
        message = json.loads(line)
    except (ValueError, RecursionError):  # RecursionError: JSON nested too deeply
        return _error(None, _PARSE_ERROR, "parse error")
    try:
        result = _answer(message)
    except _ProtocolError as error:
        return _error(_id(message), error.code, str(error), error.data)
    except Exception as error:  # one bad request must not end the session
        return _error(_id(message), _INTERNAL, f"internal error: {error}")
    return None if result is None else {"jsonrpc": "2.0", "id": _id(message), "result": result}


def _id(message: object) -> object:
    return message.get("id") if isinstance(message, dict) else None


def _error(request_id: object, code: int, message: str, data: object = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}
