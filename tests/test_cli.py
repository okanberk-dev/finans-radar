from finans_radar import __version__
from finans_radar.ingest.__main__ import main


def test_version():
    assert __version__ == "0.1.0"


def test_cli_list(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "bist:" in out and "equity_daily" in out


def test_schedule_skips_optional_source_without_key(monkeypatch, tmp_path, capsys):
    """EODHD isteğe bağlı (ADR-041): anahtar yoksa toplu zamanlamada hiç görünmez."""
    from finans_radar.core.settings import get_settings

    monkeypatch.delenv("EODHD_API_KEY", raising=False)
    monkeypatch.setenv("LOCAL_RAW_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        assert main(["schedule", "daily", "--sources", "eodhd", "--dry-run"]) == 0
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert "eodhd" not in out
