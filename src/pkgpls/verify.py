"""Where this machine's package manager would take a package from, before anyone installs it.

The guarantee that counts is the distribution's signature: the package manager refuses a
package whose hash is not in an index signed by a key it trusts. So this reads, without root
and without changing anything, which repository would provide each package and whether that
repository's signatures are checked. It runs the package manager's own query commands, with
names that passed the package-name check, never through a shell.
"""

from __future__ import annotations

import configparser
import html
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .distro import PACKAGE

Run = Callable[[list[str]], str]

OFFICIAL, THIRD_PARTY, UNSIGNED = "official", "third-party", "unsigned"
NOT_FOUND, REFUSED = "not found", "refused"
# Worst first: a package offered by several repositories is as safe as the worst of them.
_RANK = [REFUSED, UNSIGNED, THIRD_PARTY, NOT_FOUND, OFFICIAL]
MAX_PACKAGES = 64

# The command that tells each package manager apart, in the order they are tried.
MANAGERS = {
    "apt": "apt-cache",
    "dnf": "dnf",
    "apk": "apk",
    "pacman": "pacman",
    "zypper": "zypper",
    "xbps": "xbps-query",
}


class NoPackageManager(Exception):
    pass


@dataclass(frozen=True)
class Check:
    package: str
    verdict: str
    version: str = ""
    source: str = ""
    detail: str = ""
    installed: str = ""  # the version installed here, where the package manager says


def package_manager(which: Callable[[str], str | None] = shutil.which) -> str | None:
    return next((name for name, command in MANAGERS.items() if which(command)), None)


def verify(
    packages: Iterable[str],
    *,
    manager: str | None = None,
    run: Run | None = None,
    root: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> list[Check]:
    manager = manager or package_manager(which)
    if manager is None:
        raise NoPackageManager(
            f"no package manager found here, looked for: {', '.join(MANAGERS.values())}"
        )
    names = list(dict.fromkeys(packages))[:MAX_PACKAGES]
    valid = [name for name in names if PACKAGE.fullmatch(name) and "@" not in name]
    refused = {name: Check(name, REFUSED, detail="not a package name") for name in names}
    checks = _CHECKERS[manager](valid, run or _run, root or Path("/")) if valid else []
    found = {check.package: check for check in checks}
    return [found.get(name) or refused[name] for name in names]


def _run(argv: list[str]) -> str:
    env = {key: value for key, value in os.environ.items() if key != "LANGUAGE"}
    env |= {"LC_ALL": "C", "LANG": "C"}  # the words parsed here are the untranslated ones
    try:
        # A list of fixed words and checked package names, never a shell line.
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout


def _worst(verdicts: Iterable[str]) -> str:
    return min(verdicts, key=_RANK.index, default=NOT_FOUND)


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def _under(host: str, domains: Sequence[str]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


# apt -----------------------------------------------------------------------------------------

_APT_ORIGINS = {"Debian": ("debian.org",), "Ubuntu": ("ubuntu.com", "canonical.com")}
_APT_KEYRINGS = ("debian-archive-", "ubuntu-archive-", "ubuntu-keyring")
_APT_INSECURE = re.compile(
    r"^(APT::Get::AllowUnauthenticated|Acquire::AllowInsecureRepositories|"
    r'Acquire::AllowDowngradeToInsecureRepositories) "(1|true|yes)";',
    re.MULTILINE | re.IGNORECASE,
)


def _apt(names: list[str], run: Run, root: Path) -> list[Check]:
    insecure = bool(_APT_INSECURE.search(run(["apt-config", "dump"])))
    origins = _apt_origins(run(["apt-cache", "policy"]))
    unchecked, keyrings = _apt_sources(root)
    checks = []
    policy = run(["apt-cache", "policy", *names])
    installed = _apt_installed(policy)
    for name, (version, sources) in _apt_candidates(policy).items():
        if not version:
            checks.append(Check(name, NOT_FOUND, installed=installed.get(name, "")))
            continue
        verdicts, details = [], []
        for source in sources:
            url = source.split()[0]
            origin = origins.get(source, "")
            base = next((uri for uri in keyrings if _within(url, uri)), "")
            if insecure or any(_within(url, uri) for uri in unchecked):
                verdicts.append(UNSIGNED)
                details.append("apt does not check this repository's signatures")
            elif origin in _APT_ORIGINS and (
                _under(_host(url), _APT_ORIGINS[origin])
                or Path(keyrings.get(base, "")).name.startswith(_APT_KEYRINGS)
            ):
                verdicts.append(OFFICIAL)
                details.append(f"{origin} archive, signatures checked by apt")
            else:
                verdicts.append(THIRD_PARTY)
                details.append(f"{origin or 'unknown origin'}, signed with its own key")
        verdict = _worst(verdicts)
        detail = details[verdicts.index(verdict)] if verdicts else ""
        first = sources[verdicts.index(verdict)] if sources else ""
        source = " ".join(first.split()[:2])
        checks.append(Check(name, verdict, version, source, detail, installed.get(name, "")))
    for name in names:
        if name not in {check.package for check in checks}:
            checks.append(Check(name, NOT_FOUND))
    return checks


def _within(url: str, uri: str) -> bool:
    return url == uri or url.startswith(uri + "/")


def _apt_candidates(policy: str) -> dict[str, tuple[str, list[str]]]:
    """Package -> (candidate version, the sources offering that version)."""
    result: dict[str, tuple[str, list[str]]] = {}
    name = candidate = ""
    current = False
    for line in policy.splitlines():
        if line and not line[0].isspace() and line.endswith(":"):
            name, candidate, current = line[:-1], "", False
            result[name] = ("", [])
        elif not name:
            continue
        elif line.strip().startswith("Candidate:"):
            value = line.split(":", 1)[1].strip()
            candidate = "" if value == "(none)" else value
            result[name] = (candidate, [])
        elif re.match(r"^ (\*\*\*|   ) \S+ \d+$", line):  # *** marks the installed one
            current = bool(candidate) and line.split()[-2] == candidate
        elif current and re.match(r"^ {8}\d+ ", line):
            source = line.split(None, 1)[1]
            if "://" in source:
                result[name][1].append(source.removesuffix(" Packages").strip())
    return result


def _apt_installed(policy: str) -> dict[str, str]:
    """Package -> its installed version, for those installed: agents asked dpkg -l after us."""
    result: dict[str, str] = {}
    name = ""
    for line in policy.splitlines():
        if line and not line[0].isspace() and line.endswith(":"):
            name = line[:-1]
        elif name and line.strip().startswith("Installed:"):
            value = line.split(":", 1)[1].strip()
            if value and value != "(none)":
                result[name] = value
    return result


def _apt_origins(policy: str) -> dict[str, str]:
    """`URL suite/component arch` -> the o= of its Release file."""
    origins, source = {}, ""
    for line in policy.splitlines():
        if re.match(r"^ *\d+ \S+://", line):
            source = line.split(None, 1)[1].removesuffix(" Packages").strip()
        elif line.strip().startswith("release ") and source:
            fields = dict(item.split("=", 1) for item in line.strip()[8:].split(",") if "=" in item)
            origins[source] = fields.get("o", "")
    return origins


def _apt_sources(root: Path) -> tuple[set[str], dict[str, str]]:
    """URIs whose signatures apt does not check, and the keyring each other URI names."""
    unchecked: set[str] = set()
    keyrings: dict[str, str] = {}
    folder = root / "etc/apt"
    lists = [folder / "sources.list", *sorted(folder.glob("sources.list.d/*.list"))]
    for path in lists:
        for line in _lines(path):
            match = re.match(r"^deb\s+(?:\[([^\]]*)\]\s+)?(\S+)", line.strip())
            if not match:
                continue
            options = dict(
                item.split("=", 1) for item in (match.group(1) or "").split() if "=" in item
            )
            uri = match.group(2).rstrip("/")
            if options.get("trusted", "").lower() == "yes":
                unchecked.add(uri)
            keyrings[uri] = options.get("signed-by", "")
    for path in sorted(folder.glob("sources.list.d/*.sources")):
        for stanza in re.split(r"\n\s*\n", "\n".join(_lines(path))):
            fields = {}
            for line in stanza.splitlines():
                key, _, value = line.partition(":")
                if value and not line.startswith(("#", " ")):
                    fields[key.strip().lower()] = value.strip()
            if "deb" not in fields.get("types", "").split():
                continue
            for uri in fields.get("uris", "").split():
                if fields.get("trusted", "").lower() == "yes":
                    unchecked.add(uri.rstrip("/"))
                keyrings[uri.rstrip("/")] = fields.get("signed-by", "")
    return unchecked, keyrings


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(errors="replace").splitlines()
    except OSError:
        return []


# dnf -----------------------------------------------------------------------------------------

_RPM_KEYS = re.compile(
    r"/(etc|usr/share)/pki/rpm-gpg/RPM-GPG-KEY-"
    r"(fedora|redhat|almalinux|rocky|centos|amazon-linux|epel|oraclelinux|oracle)",
    re.IGNORECASE,
)
_TRUE = {"1", "yes", "true", "on"}


def _dnf(names: list[str], run: Run, root: Path) -> list[Check]:
    dnf5 = run(["dnf", "--version"]).startswith("dnf5")
    query = ["dnf", "-q", "repoquery", "--qf", "%{name} %{repoid} %{evr}\n", "--latest-limit", "1"]
    offers: dict[str, list[tuple[str, str]]] = {}
    for line in run([*query, *names]).splitlines():
        words = line.split()
        if len(words) == 3 and words[0] in names:
            offers.setdefault(words[0], []).append((words[1], words[2]))
    repos = {repo for found in offers.values() for repo, _ in found}
    judged = {repo: _dnf_repo(repo, dnf5, run, root) for repo in sorted(repos)}
    checks = []
    for name in names:
        if name not in offers:
            checks.append(Check(name, NOT_FOUND))
            continue
        repo, version = min(offers[name], key=lambda offer: _RANK.index(judged[offer[0]][0]))
        verdict, detail = judged[repo]
        checks.append(Check(name, verdict, version, repo, detail))
    return checks


def _dnf_repo(repo: str, dnf5: bool, run: Run, root: Path) -> tuple[str, str]:
    if dnf5:
        info = _fields(run(["dnf", "-q", "repo", "info", repo]), ":")
        signed = info.get("verify packages", "").lower() in _TRUE
        keys = info.get("keys", "")
    else:
        info = _fields(run(["dnf", "-q", "repoinfo", repo]), ":")
        config = configparser.ConfigParser(interpolation=None, strict=False)
        filename = info.get("repo-filename", "")
        try:
            config.read(
                [root / "etc/dnf/dnf.conf", root / filename.lstrip("/")] if filename else []
            )
        except configparser.Error:
            return UNSIGNED, "its configuration could not be read"
        main = config["main"] if config.has_section("main") else {}
        section = config[repo] if config.has_section(repo) else {}
        signed = str(section.get("gpgcheck", main.get("gpgcheck", "0"))).lower() in _TRUE
        keys = str(section.get("gpgkey", ""))
    if not signed:
        return UNSIGNED, "dnf does not check this repository's package signatures"
    if _RPM_KEYS.search(keys):
        return OFFICIAL, "signed with the distribution's key, checked by dnf"
    return THIRD_PARTY, "signed with its own key"


def _fields(text: str, separator: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, found, value = line.partition(separator)
        if found and key.strip():
            fields.setdefault(key.strip().lower(), value.strip())
    return fields


# apk -----------------------------------------------------------------------------------------

_APK_HOSTS = ("alpinelinux.org", "packages.wolfi.dev", "apk.cgr.dev")


def _apk(names: list[str], run: Run, root: Path) -> list[Check]:
    offers: dict[str, tuple[str, str]] = {}
    name = version = ""
    for line in run(["apk", "policy", *names]).splitlines():
        if line.endswith(" policy:") and not line[0].isspace():
            name, version = line.removesuffix(" policy:"), ""
        elif line.startswith("  ") and not line.startswith("    ") and line.endswith(":"):
            version = line.strip()[:-1]
        elif line.startswith("    ") and "://" in line and name and name not in offers:
            offers[name] = (version, line.strip())
    checks = []
    for name in names:
        if name not in offers:
            checks.append(Check(name, NOT_FOUND))
            continue
        version, url = offers[name]
        if _under(_host(url), _APK_HOSTS):
            checks.append(Check(name, OFFICIAL, version, url, "signed index, checked by apk"))
        else:
            checks.append(Check(name, THIRD_PARTY, version, url, "signed with a key added here"))
    return checks


# pacman --------------------------------------------------------------------------------------

_ARCH_REPOS = {"core", "extra", "multilib", "core-testing", "extra-testing", "multilib-testing"}


def _pacman(names: list[str], run: Run, root: Path) -> list[Check]:
    levels = " ".join(
        line.partition("=")[2] for line in run(["pacman-conf", "SigLevel"]).splitlines()
    )
    optional = {"Never", "Optional", "PackageNever", "PackageOptional"} & set(levels.split())
    found: dict[str, dict[str, str]] = {}
    for stanza in re.split(r"\n\s*\n", run(["pacman", "-Si", *names])):
        fields = _fields(stanza, ":")
        if fields.get("name"):
            found.setdefault(fields["name"], fields)
    checks = []
    for name in names:
        fields = found.get(name, {})
        if not fields:
            checks.append(Check(name, NOT_FOUND))
            continue
        repo, version = fields.get("repository", ""), fields.get("version", "")
        if optional or "Signature" not in fields.get("validated by", ""):
            verdict, detail = UNSIGNED, "pacman does not require a signature for it"
        elif repo in _ARCH_REPOS:
            verdict, detail = OFFICIAL, "Arch Linux repository, signature required by pacman"
        else:
            verdict, detail = THIRD_PARTY, "signed with a key added here"
        checks.append(Check(name, verdict, version, repo, detail))
    return checks


# zypper --------------------------------------------------------------------------------------

_SUSE_HOSTS = ("opensuse.org", "suse.com")


def _zypper(names: list[str], run: Run, root: Path) -> list[Check]:
    repos: dict[str, tuple[dict[str, str], str]] = {}
    listing = run(["zypper", "-q", "--xmlout", "lr", "-d"])
    for attributes, url in re.findall(r"<repo\s([^>]*)>\s*<url>([^<]*)</url>", listing):
        fields = {
            key: html.unescape(value) for key, value in re.findall(r'(\w+)="([^"]*)"', attributes)
        }
        repos[fields.get("name", "")] = (fields, html.unescape(url))
    found: dict[str, dict[str, str]] = {}
    info = run(["zypper", "-q", "--non-interactive", "info", *names])
    for block in re.split(r"^Information for package ", info, flags=re.MULTILINE)[1:]:
        name = block.split(":", 1)[0].strip()
        found[name] = _fields(block, ":")
    checks = []
    for name in names:
        fields = found.get(name, {})
        if not fields:
            checks.append(Check(name, NOT_FOUND))
            continue
        repo, version = fields.get("repository", ""), fields.get("version", "")
        attributes, url = repos.get(repo, ({}, ""))
        signed = attributes.get("gpgcheck") == "1" and "1" in (
            attributes.get("repo_gpgcheck"),
            attributes.get("pkg_gpgcheck"),
        )
        if not signed:
            verdict, detail = UNSIGNED, "zypper does not check this repository's signatures"
        elif _under(_host(url), _SUSE_HOSTS) and "/repositories/" not in url:
            verdict, detail = OFFICIAL, "openSUSE repository, signatures checked by zypper"
        else:
            verdict, detail = THIRD_PARTY, "signed with its own key"
        checks.append(Check(name, verdict, version, url or repo, detail))
    return checks


# xbps ----------------------------------------------------------------------------------------


def _xbps(names: list[str], run: Run, root: Path) -> list[Check]:
    signed = {
        line.split()[1]
        for line in run(["xbps-query", "-L"]).splitlines()
        if len(line.split()) > 1 and "(RSA signed)" in line
    }
    checks = []
    for name in names:
        fields = _fields(run(["xbps-query", "-R", name]), ":")
        url = fields.get("repository", "")
        if fields.get("pkgname") != name or not url:
            checks.append(Check(name, NOT_FOUND))
            continue
        version = fields.get("pkgver", "").removeprefix(name + "-")
        if url not in signed:
            verdict, detail = UNSIGNED, "this repository is not signed"
        elif _under(_host(url), ("voidlinux.org",)):
            verdict, detail = OFFICIAL, "Void Linux repository, signature checked by xbps"
        else:
            verdict, detail = THIRD_PARTY, "signed with a key added here"
        checks.append(Check(name, verdict, version, url, detail))
    return checks


_CHECKERS: dict[str, Callable[[list[str], Run, Path], list[Check]]] = {
    "apt": _apt,
    "dnf": _dnf,
    "apk": _apk,
    "pacman": _pacman,
    "zypper": _zypper,
    "xbps": _xbps,
}
