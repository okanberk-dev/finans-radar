from finans_radar import __version__
from finans_radar.ingest.__main__ import main


def test_version():
    assert __version__ == "0.1.0"


def test_cli_list(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "bist:" in out and "equity_daily" in out
