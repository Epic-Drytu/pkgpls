"""Where a package would come from. The outputs are copied from clean images of each release."""

import pytest

from pkgpls import verify
from pkgpls.verify import Check


def fake(outputs, manager):
    """A runner that answers each command from `outputs`, keyed by its first words."""
    calls = []

    def run(argv):
        calls.append(argv)
        for prefix, out in outputs.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return out
        return ""

    def check(packages, root):
        return verify.verify(packages, manager=manager, run=run, root=root)

    check.calls = calls
    return check


def verdicts(checks):
    return {check.package: check.verdict for check in checks}


APT_POLICY_ALL = """\
Package files:
 100 /var/lib/dpkg/status
     release a=now
 500 http://deb.debian.org/debian-security trixie-security/main amd64 Packages
     release v=13,o=Debian,a=stable-security,n=trixie-security,l=Debian-Security,c=main,b=amd64
     origin deb.debian.org
 500 http://deb.debian.org/debian trixie/main amd64 Packages
     release v=13.2,o=Debian,a=stable,n=trixie,l=Debian,c=main,b=amd64
     origin deb.debian.org
 500 https://ppa.launchpadcontent.net/x/y/ubuntu noble/main amd64 Packages
     release v=24.04,o=LP-PPA-x-y,a=noble,n=noble,l=y,c=main,b=amd64
     origin ppa.launchpadcontent.net
 500 http://example.com/repo stable/main amd64 Packages
     release o=Debian,a=stable,n=stable,c=main,b=amd64
     origin example.com
Pinned packages:
"""
APT_POLICY = """\
libfuse2t64:
  Installed: (none)
  Candidate: 2.9.9-9
  Version table:
     2.9.9-9 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
libfuse2:
  Installed: (none)
  Candidate: (none)
  Version table:
zlib1g-dev:
  Installed: (none)
  Candidate: 1:1.3.dfsg+really1.3.1-1+deb13u1
  Version table:
     1:1.3.dfsg+really1.3.1-1+deb13u1 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
        500 http://deb.debian.org/debian-security trixie-security/main amd64 Packages
     1:1.3.dfsg-1 100
        100 /var/lib/dpkg/status
ppa-thing:
  Installed: (none)
  Candidate: 1.0
  Version table:
     1.0 500
        500 https://ppa.launchpadcontent.net/x/y/ubuntu noble/main amd64 Packages
fake-debian:
  Installed: (none)
  Candidate: 2.0
  Version table:
     2.0 500
        500 http://example.com/repo stable/main amd64 Packages
"""
DEBIAN_SOURCES = """\
Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: trixie-security
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp
"""


@pytest.fixture
def apt_root(tmp_path):
    (tmp_path / "etc/apt/sources.list.d").mkdir(parents=True)
    (tmp_path / "etc/apt/sources.list.d/debian.sources").write_text(DEBIAN_SOURCES)
    (tmp_path / "etc/apt/sources.list.d/ppa.list").write_text(
        "deb [signed-by=/etc/apt/keyrings/y.gpg] https://ppa.launchpadcontent.net/x/y/ubuntu"
        " noble main\n"
    )
    (tmp_path / "etc/apt/sources.list.d/fake.list").write_text(
        "# a repository whose signatures apt does not check\n"
        "deb [arch=amd64 trusted=yes] http://example.com/repo stable main\n"
    )
    return tmp_path


def apt(outputs=None):
    return fake(
        outputs
        or {
            ("apt-cache", "policy", "libfuse2t64"): APT_POLICY,
            ("apt-cache", "policy"): APT_POLICY_ALL,
        },
        "apt",
    )


def test_apt_official_signed_package(apt_root):
    [check] = apt()(["libfuse2t64"], apt_root)
    assert check == Check(
        "libfuse2t64",
        "official",
        version="2.9.9-9",
        source="http://deb.debian.org/debian trixie/main",
        detail="Debian archive, signatures checked by apt",
    )


def test_apt_verdict_for_each_kind_of_source(apt_root):
    checks = apt()(["libfuse2t64", "libfuse2", "zlib1g-dev", "ppa-thing", "fake-debian"], apt_root)
    assert verdicts(checks) == {
        "libfuse2t64": "official",
        "libfuse2": "not found",
        "zlib1g-dev": "official",
        "ppa-thing": "third-party",
        # It says it is Debian, but nothing checks that: trusted=yes turns signatures off.
        "fake-debian": "unsigned",
    }


def test_apt_package_already_installed(apt_root):
    policy = """\
libfuse2t64:
  Installed: 2.9.9-8.1build1
  Candidate: 2.9.9-8.1build1
  Version table:
 *** 2.9.9-8.1build1 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
        100 /var/lib/dpkg/status
"""
    outputs = {
        ("apt-cache", "policy", "libfuse2t64"): policy,
        ("apt-cache", "policy"): APT_POLICY_ALL,
    }
    [check] = apt(outputs)(["libfuse2t64"], apt_root)
    assert (check.verdict, check.version) == ("official", "2.9.9-8.1build1")


def test_apt_insecure_configuration_makes_everything_unsigned(apt_root):
    outputs = {
        ("apt-config", "dump"): 'APT::Get::AllowUnauthenticated "1";\n',
        ("apt-cache", "policy", "libfuse2t64"): APT_POLICY,
        ("apt-cache", "policy"): APT_POLICY_ALL,
    }
    assert verdicts(apt(outputs)(["libfuse2t64"], apt_root)) == {"libfuse2t64": "unsigned"}


def test_apt_deb822_trusted_yes(apt_root):
    sources = apt_root / "etc/apt/sources.list.d/debian.sources"
    sources.write_text(
        DEBIAN_SOURCES.replace("Components: main\nSigned", "Trusted: yes\nSigned", 1)
    )
    assert verdicts(apt()(["libfuse2t64"], apt_root)) == {"libfuse2t64": "unsigned"}


DNF5_QUERY = (
    "fuse-libs fedora 2.9.9-26.fc45\nzlib-ng-compat-devel fedora 2.3.3-6.fc45\nthing copr 1.0-1\n"
)
DNF5_FEDORA = """\
Repo ID              : fedora
  Metalink           : https://mirrors.fedoraproject.org/metalink?repo=fedora-45&arch=x86_64
  Keys               : file:///usr/share/pki/rpm-gpg/RPM-GPG-KEY-fedora-45-x86_64
  Verify repodata    : false
  Verify packages    : true
"""
DNF5_COPR = """\
Repo ID              : copr
  Base URL           : https://download.copr.fedorainfracloud.org/results/x/y/fedora-45-x86_64/
  Keys               : https://download.copr.fedorainfracloud.org/results/x/y/pubkey.gpg
  Verify packages    : true
"""


def test_dnf5():
    check = fake(
        {
            ("dnf", "--version"): "dnf5 version 5.4.6.0\n",
            ("dnf", "-q", "repoquery"): DNF5_QUERY,
            ("dnf", "-q", "repo", "info", "fedora"): DNF5_FEDORA,
            ("dnf", "-q", "repo", "info", "copr"): DNF5_COPR,
        },
        "dnf",
    )
    checks = check(["fuse-libs", "thing", "nosuchpkg"], None)
    assert verdicts(checks) == {
        "fuse-libs": "official",
        "thing": "third-party",
        "nosuchpkg": "not found",
    }
    assert checks[0].version == "2.9.9-26.fc45"
    assert checks[0].source == "fedora"


def test_dnf5_without_package_signatures():
    check = fake(
        {
            ("dnf", "--version"): "dnf5 version 5.4.6.0\n",
            ("dnf", "-q", "repoquery"): "fuse-libs fedora 2.9.9-26.fc45\n",
            ("dnf", "-q", "repo", "info", "fedora"): DNF5_FEDORA.replace(
                "packages    : true", "packages    : false"
            ),
        },
        "dnf",
    )
    assert verdicts(check(["fuse-libs"], None)) == {"fuse-libs": "unsigned"}


def test_dnf4_reads_the_repository_file(tmp_path):
    repo = tmp_path / "etc/yum.repos.d/almalinux-baseos.repo"
    repo.parent.mkdir(parents=True)
    repo.write_text(
        "[baseos]\nname=AlmaLinux $releasever - BaseOS\n"
        "mirrorlist=https://mirrors.almalinux.org/mirrorlist/$releasever/baseos\n"
        "enabled=1\ngpgcheck=1\ncountme=1\n"
        "gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-AlmaLinux-9\n"
        "[other]\ngpgcheck=0\n"
    )
    name = "/etc/yum.repos.d/almalinux-baseos.repo"
    info = f"Repo-id            : baseos\nRepo-filename      : {name}\n"
    check = fake(
        {
            ("dnf", "--version"): "4.14.0\n  Installed: dnf-0:4.14.0\n",
            ("dnf", "-q", "repoquery"): "fuse-libs baseos 2.9.9-17.el9\n\nlibx other 1\n",
            ("dnf", "-q", "repoinfo", "baseos"): info,
            ("dnf", "-q", "repoinfo", "other"): f"Repo-id : other\nRepo-filename : {name}\n",
        },
        "dnf",
    )
    assert verdicts(check(["fuse-libs", "libx"], tmp_path)) == {
        "fuse-libs": "official",
        "libx": "unsigned",
    }


APK_POLICY = """\
fuse policy:
  2.9.9-r7:
    https://cdn.alpinelinux.org/v3.25/community
zlib-dev policy:
  1.4-r0:
    lib/apk/db/installed
    https://cdn.alpinelinux.org/v3.25/main
other policy:
  1.0-r0:
    https://example.org/alpine/main
"""


def test_apk():
    check = fake({("apk", "policy"): APK_POLICY}, "apk")
    checks = check(["fuse", "zlib-dev", "other", "nosuchpkg"], None)
    assert verdicts(checks) == {
        "fuse": "official",
        "zlib-dev": "official",
        "other": "third-party",
        "nosuchpkg": "not found",
    }
    assert checks[1].source == "https://cdn.alpinelinux.org/v3.25/main"


PACMAN_SI = """\
Repository      : extra
Name            : fuse2
Version         : 2.9.9-6
Validated By    : SHA-256 Sum  Signature

Repository      : chaotic-aur
Name            : yay
Version         : 12.0-1
Validated By    : SHA-256 Sum  Signature

Repository      : mine
Name            : bare
Version         : 1-1
Validated By    : SHA-256 Sum

"""


def test_pacman():
    check = fake(
        {
            ("pacman", "-Si"): PACMAN_SI,
            (
                "pacman-conf",
                "SigLevel",
            ): "SigLevel = PackageRequired\nSigLevel = DatabaseOptional\n",
        },
        "pacman",
    )
    assert verdicts(check(["fuse2", "yay", "bare", "nosuchpkg"], None)) == {
        "fuse2": "official",
        "yay": "third-party",
        "bare": "unsigned",
        "nosuchpkg": "not found",
    }


def test_pacman_with_signatures_turned_off():
    check = fake(
        {("pacman", "-Si"): PACMAN_SI, ("pacman-conf", "SigLevel"): "SigLevel = Never\n"},
        "pacman",
    )
    assert verdicts(check(["fuse2"], None)) == {"fuse2": "unsigned"}


ZYPPER_INFO = """\

Information for package libfuse2:
---------------------------------
Repository     : openSUSE-Tumbleweed-Oss
Name           : libfuse2
Version        : 2.9.9-8.7
Arch           : x86_64

Information for package thing:
------------------------------
Repository     : Home of someone
Name           : thing
Version        : 1.0-1

package 'nosuchpkg' not found.
"""
ZYPPER_REPOS = """<?xml version='1.0'?>
<stream>
<repo-list>
<repo alias="repo-oss" name="openSUSE-Tumbleweed-Oss" type="rpm-md" priority="99" enabled="1"
 autorefresh="1" gpgcheck="1" repo_gpgcheck="1" pkg_gpgcheck="0">
<url>http://download.opensuse.org/tumbleweed/repo/oss/</url>
</repo>
<repo alias="home" name="Home of someone" enabled="1" gpgcheck="0" repo_gpgcheck="0"
 pkg_gpgcheck="0">
<url>https://download.opensuse.org/repositories/home:/someone/openSUSE_Tumbleweed/</url>
</repo>
</repo-list>
</stream>
"""


def test_zypper():
    check = fake(
        {
            ("zypper", "-q", "--non-interactive", "info"): ZYPPER_INFO,
            ("zypper", "-q", "--xmlout"): ZYPPER_REPOS,
        },
        "zypper",
    )
    checks = check(["libfuse2", "thing", "nosuchpkg"], None)
    assert verdicts(checks) == {
        "libfuse2": "official",
        "thing": "unsigned",
        "nosuchpkg": "not found",
    }


VOID_FUSE = """\
pkgname: fuse
pkgver: fuse-2.9.9_1
repository: https://repo-default.voidlinux.org/current
short_desc: Filesystem in Userspace
"""


def test_xbps():
    check = fake(
        {
            ("xbps-query", "-R", "fuse"): VOID_FUSE,
            ("xbps-query", "-L"): "14822 https://repo-default.voidlinux.org/current (RSA signed)\n",
        },
        "xbps",
    )
    checks = check(["fuse", "nosuchpkg"], None)
    assert verdicts(checks) == {"fuse": "official", "nosuchpkg": "not found"}
    assert checks[0].version == "2.9.9_1"


def test_names_that_are_not_package_names_are_never_passed_on():
    check = apt()
    checks = check(["libfuse2t64; rm -rf ~", "-o", "--allow-unauthenticated"], None)
    assert verdicts(checks) == dict.fromkeys(
        ["libfuse2t64; rm -rf ~", "-o", "--allow-unauthenticated"], "refused"
    )
    assert check.calls == []


def test_no_known_package_manager():
    with pytest.raises(verify.NoPackageManager):
        verify.verify(["x"], manager=None, which=lambda _: None)


def test_finds_the_package_manager_on_the_path():
    present = {"pacman", "pacman-conf"}
    assert verify.package_manager(which=lambda name: name if name in present else None) == "pacman"


def test_apt_says_which_are_installed_already(apt_root):
    # Agents ran dpkg -l after verify_packages to learn this (Gemini, docs/benchmark.md).
    policy = APT_POLICY.replace(
        "zlib1g-dev:\n  Installed: (none)", "zlib1g-dev:\n  Installed: 1:1.3.dfsg-1"
    )
    run = apt(
        {("apt-cache", "policy", "libfuse2t64"): policy, ("apt-cache", "policy"): APT_POLICY_ALL}
    )
    checks = {c.package: c for c in run(["libfuse2t64", "zlib1g-dev", "libfuse2"], apt_root)}
    assert checks["zlib1g-dev"].installed == "1:1.3.dfsg-1"
    assert checks["libfuse2t64"].installed == ""
    assert checks["libfuse2"].installed == ""
