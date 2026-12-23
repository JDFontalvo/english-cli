from english_cli import cli


def test_interactive_dispatch_help(capsys):
    cli._dispatch("help")
    output = capsys.readouterr().out
    assert "English CLI - interactive terminal" in output
    assert "d <word>" in output


def test_interactive_dispatch_exit():
    assert cli._dispatch("exit") is False
    assert cli._dispatch("quit") is False


def test_interactive_dispatch_unknown(capsys):
    assert cli._dispatch("not-a-command") is True
    assert "Unknown command" in capsys.readouterr().out


def test_interactive_start_alias(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "review_main", lambda: calls.append("review"))
    assert cli._dispatch("start") is True
    assert calls == ["review"]
