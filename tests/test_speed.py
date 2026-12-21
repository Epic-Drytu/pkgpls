"""What the first error of a session waits for, with the real maps."""

from pkgpls import cli


def test_find_reads_other_releases_only_when_this_one_lacks_the_name(monkeypatch, capsys):
    # Every other release's map is a cold read of megabytes: the first error of a session waited
    # 1.3 s for an answer the release at hand already had
    def everywhere(name):
        raise AssertionError(f"read every release for {name}")

    monkeypatch.setattr(cli, "_elsewhere", everywhere)
    cli.main(["find", "--distro", "debian:13", "fatal error: zlib.h: No such file or directory"])
    assert "zlib1g-dev" in capsys.readouterr().out
