import io

import pytest

from pkgpls import banner, cli


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_logo_spells_the_name_with_one_orange_block():
    rows = banner.blocks()
    assert len(rows) == 5
    assert sum(row.count("*") for row in rows) == 1
    assert banner.render(color=False).count("▓▓") == 1


def test_logo_is_only_for_terminals(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    terminal, pipe = Terminal(), io.StringIO()
    banner.show(terminal)
    banner.show(pipe)
    assert "\033[" in terminal.getvalue()
    assert "therapy for your shared trauma" in terminal.getvalue()
    assert pipe.getvalue() == ""


def test_no_color_keeps_the_logo_plain(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    terminal = Terminal()
    banner.show(terminal)
    assert "\033[" not in terminal.getvalue()
    assert "▓▓" in terminal.getvalue()


def test_no_command_shows_the_logo_and_the_commands(monkeypatch):
    terminal = Terminal()
    monkeypatch.setattr("sys.stdout", terminal)
    assert cli.main([]) == 0
    assert "██" in terminal.getvalue()
    assert "find" in terminal.getvalue()


def test_version_in_a_pipe_is_one_line(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.strip().count("\n") == 0
