from english_cli.paths import english_cli_home


def test_xdg_data_home_is_used_for_the_sqlite_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("ENGLISH_CLI_DATA_DIR", raising=False)
    monkeypatch.delenv("ENGLISH_CLI_HOME", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))

    assert english_cli_home() == tmp_path / "xdg-data" / "english-cli"
