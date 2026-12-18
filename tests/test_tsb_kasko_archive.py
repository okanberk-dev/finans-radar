"""TSB kasko değer listesi arşiv indiricisi testleri. Ağa çıkmaz (respx)."""

import json
from pathlib import Path

import httpx
import pytest
import respx

from finans_radar.ingest import tsb_kasko_archive as tsb

FIXTURES = Path(__file__).parent / "fixtures" / "tsb_kasko"
MONTH_LIST = json.loads((FIXTURES / "month_list.json").read_text(encoding="utf-8"))
BASE = "https://www.tsb.org.tr"
UA = "test-agent/1.0 (unit test)"
XLSX_BYTES = b"PK\x03\x04sahte-xlsx-icerigi"
BLOCK_HTML = "<html><title>Erişim Engellendi | Access Denied</title></html>"


class SleepRecorder:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def sleeper() -> SleepRecorder:
    return SleepRecorder()


@pytest.fixture
def client(sleeper: SleepRecorder):
    with httpx.Client() as http:
        yield tsb.TsbKaskoClient(http, user_agent=UA, delay_seconds=5.0, sleep=sleeper)


def json_response(body: object) -> httpx.Response:
    """Sitenin yanıt biçimi: gövde JSON (yoksa düz `null`), tür application/json."""
    return httpx.Response(
        200,
        content=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )


def mock_month_list(router: respx.Router) -> respx.Route:
    return router.get(f"{BASE}/InsuranceData/GetMonthList").mock(
        return_value=json_response(MONTH_LIST)
    )


def mock_archive_link(router: respx.Router, year: int, month_id: int, body: object) -> respx.Route:
    return router.get(
        f"{BASE}/InsuranceData/GetInsuranceDataArchiveFile",
        params={"Year": str(year), "MonthId": str(month_id)},
    ).mock(return_value=json_response(body))


@respx.mock
def test_october_is_requested_with_the_sites_own_month_id(client):
    # Sitede Ekim'in Id'si 1, Ocak'ın 2: ay numarası doğrudan MonthId olarak gönderilemez.
    mock_month_list(respx)
    october = mock_archive_link(respx, 2026, 1, "/content/InsuranceExcelFiles/202610R2.xlsx")

    found = client.archive_file(2026, 10)

    assert october.called
    assert found == tsb.ArchiveFile(
        year=2026, month=10, path="/content/InsuranceExcelFiles/202610R2.xlsx"
    )
    assert found.filename == "202610R2.xlsx"
    assert found.url == "https://www.tsb.org.tr/content/InsuranceExcelFiles/202610R2.xlsx"


@respx.mock
def test_requests_carry_the_configured_user_agent(client):
    months = mock_month_list(respx)
    link = mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")

    client.archive_file(2026, 12)

    assert months.calls.last.request.headers["User-Agent"] == UA
    assert link.calls.last.request.headers["User-Agent"] == UA


@respx.mock
def test_client_pauses_before_every_request_after_the_first(client, sleeper):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    mock_archive_link(respx, 2026, 11, "/content/InsuranceExcelFiles/202611R3.xlsx")

    client.archive_file(2026, 12)
    client.archive_file(2026, 11)

    # 3 istek (ay listesi + 2 bağlantı): ilki beklemez, sonraki ikisi 5 sn bekler.
    assert sleeper.calls == [5.0, 5.0]


@respx.mock
def test_month_list_is_fetched_only_once(client):
    months = mock_month_list(respx)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    mock_archive_link(respx, 2026, 11, "/content/InsuranceExcelFiles/202611R3.xlsx")

    client.archive_file(2026, 12)
    client.archive_file(2026, 11)

    assert months.call_count == 1


def mock_file(router: respx.Router, filename: str, content: bytes = XLSX_BYTES) -> respx.Route:
    return router.get(f"{BASE}/content/InsuranceExcelFiles/{filename}").mock(
        return_value=httpx.Response(
            200,
            content=content,
            headers={
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            },
        )
    )


@respx.mock
def test_archive_saves_each_listed_file_with_a_provenance_record(client, tmp_path):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    mock_file(respx, "202612R1.xlsx")
    target = tsb.LocalTarget(tmp_path)

    report = tsb.archive(client, target, periods=[(2026, 12)], now=lambda: "2026-12-18T08:00:00Z")

    assert (tmp_path / "202612R1.xlsx").read_bytes() == XLSX_BYTES
    assert json.loads((tmp_path / "_meta" / "202612R1.json").read_text(encoding="utf-8")) == {
        "year": 2026,
        "month": 12,
        "filename": "202612R1.xlsx",
        "source_url": "https://www.tsb.org.tr/content/InsuranceExcelFiles/202612R1.xlsx",
        "bytes": 22,
        # sha256sum ile bağımsız hesaplandı: printf 'PK\x03\x04sahte-xlsx-icerigi' | sha256sum
        "sha256": "f7ba8833b86d3d9c34833becfd6b4c076cbb4c8cbce15267fb7389fbc34b1c34",
        "downloaded_at": "2026-12-18T08:00:00Z",
    }
    assert [f.filename for f in report.downloaded] == ["202612R1.xlsx"]
    assert report.skipped == []
    assert report.blocked is False


@respx.mock
def test_archive_does_not_download_a_file_the_target_already_has(client, tmp_path):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    download = mock_file(respx, "202612R1.xlsx", content=b"PK\x03\x04yeni-icerik")
    (tmp_path / "202612R1.xlsx").write_bytes(b"PK\x03\x04onceki-indirme")
    target = tsb.LocalTarget(tmp_path)

    report = tsb.archive(client, target, periods=[(2026, 12)])

    assert not download.called
    assert (tmp_path / "202612R1.xlsx").read_bytes() == b"PK\x03\x04onceki-indirme"
    assert [f.filename for f in report.skipped] == ["202612R1.xlsx"]
    assert report.downloaded == []


def block_page(status: int = 200) -> httpx.Response:
    return httpx.Response(status, text=BLOCK_HTML, headers={"Content-Type": "text/html"})


@respx.mock
def test_archive_stops_at_the_first_blocked_listing_request(client, tmp_path):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    mock_file(respx, "202612R1.xlsx")
    respx.get(
        f"{BASE}/InsuranceData/GetInsuranceDataArchiveFile",
        params={"Year": "2026", "MonthId": "11"},
    ).mock(return_value=block_page())
    october = mock_archive_link(respx, 2026, 1, "/content/InsuranceExcelFiles/202610R2.xlsx")

    report = tsb.archive(
        client, tsb.LocalTarget(tmp_path), periods=[(2026, 12), (2026, 11), (2026, 10)]
    )

    assert report.blocked is True
    assert [f.filename for f in report.downloaded] == ["202612R1.xlsx"]
    assert report.pending == [(2026, 11), (2026, 10)]
    assert not october.called


@respx.mock
def test_block_page_served_instead_of_the_excel_file_is_not_saved(client, tmp_path):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    respx.get(f"{BASE}/content/InsuranceExcelFiles/202612R1.xlsx").mock(return_value=block_page())

    report = tsb.archive(client, tsb.LocalTarget(tmp_path), periods=[(2026, 12), (2026, 11)])

    assert list(tmp_path.iterdir()) == []
    assert report.blocked is True
    assert report.downloaded == []
    assert report.pending == [(2026, 12), (2026, 11)]


@respx.mock
def test_http_403_on_listing_stops_the_run_as_blocked(client, tmp_path):
    mock_month_list(respx)
    respx.get(
        f"{BASE}/InsuranceData/GetInsuranceDataArchiveFile",
        params={"Year": "2026", "MonthId": "12"},
    ).mock(return_value=block_page(status=403))

    report = tsb.archive(client, tsb.LocalTarget(tmp_path), periods=[(2026, 12)])

    assert report.blocked is True
    assert report.pending == [(2026, 12)]


class FakeFilesApi:
    """databricks-sdk FilesAPI'nin kullandığımız üç metodunun bellek içi karşılığı."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.directories: list[str] = []
        self.overwrite_flags: list[bool | None] = []

    def get_metadata(self, file_path: str) -> object:
        from databricks.sdk.errors import NotFound

        if file_path not in self.files:
            raise NotFound(f"{file_path} yok")
        return object()

    def create_directory(self, directory_path: str) -> None:
        self.directories.append(directory_path)

    def upload(self, file_path: str, contents, *, overwrite: bool | None = None) -> None:
        self.overwrite_flags.append(overwrite)
        self.files[file_path] = contents.read()


VOLUME_DIR = "/Volumes/finans/bronze/manual/tsb_kasko"


def test_volume_target_uploads_under_the_volume_directory_without_overwriting():
    files = FakeFilesApi()
    target = tsb.VolumeTarget(files, VOLUME_DIR)

    target.write("202612R1.xlsx", XLSX_BYTES)
    target.write("_meta/202612R1.json", b"{}")

    assert files.files == {
        f"{VOLUME_DIR}/202612R1.xlsx": XLSX_BYTES,
        f"{VOLUME_DIR}/_meta/202612R1.json": b"{}",
    }
    assert files.directories == [VOLUME_DIR, f"{VOLUME_DIR}/_meta"]
    assert files.overwrite_flags == [False, False]


def test_volume_target_reports_whether_a_file_is_already_in_the_volume():
    files = FakeFilesApi()
    files.files[f"{VOLUME_DIR}/202612R1.xlsx"] = XLSX_BYTES
    target = tsb.VolumeTarget(files, VOLUME_DIR)

    assert target.exists("202612R1.xlsx") is True
    assert target.exists("202611R3.xlsx") is False


FEB_2026 = __import__("datetime").date(2026, 2, 10)


@respx.mock
def test_cli_downloads_every_month_up_to_today_into_the_local_directory(tmp_path, capsys):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 3, "/content/InsuranceExcelFiles/202602R1.xlsx")
    mock_archive_link(respx, 2026, 2, "/content/InsuranceExcelFiles/202601R2.xlsx")
    mock_file(respx, "202602R1.xlsx")
    mock_file(respx, "202601R2.xlsx")

    exit_code = tsb.main(
        ["--out", str(tmp_path), "--from-year", "2026", "--delay", "0", "--user-agent", UA],
        today=FEB_2026,
    )

    assert exit_code == 0
    assert sorted(p.name for p in tmp_path.glob("*.xlsx")) == ["202601R2.xlsx", "202602R1.xlsx"]
    assert "2 dosya indirildi" in capsys.readouterr().out


@respx.mock
def test_cli_exits_with_2_and_lists_what_is_left_when_blocked(tmp_path, capsys):
    mock_month_list(respx)
    respx.get(
        f"{BASE}/InsuranceData/GetInsuranceDataArchiveFile",
        params={"Year": "2026", "MonthId": "3"},
    ).mock(return_value=block_page())

    exit_code = tsb.main(
        ["--out", str(tmp_path), "--from-year", "2026", "--delay", "0", "--user-agent", UA],
        today=FEB_2026,
    )

    out = capsys.readouterr().out
    assert exit_code == 2
    assert "https://www.tsb.org.tr/tr/kasko-deger-listesi" in out
    assert "2026-02" in out
    assert "2026-01" in out


@respx.mock
def test_cli_list_only_prints_links_without_downloading_files(tmp_path, capsys):
    mock_month_list(respx)
    mock_archive_link(respx, 2026, 3, "/content/InsuranceExcelFiles/202602R1.xlsx")
    mock_archive_link(respx, 2026, 2, "/content/InsuranceExcelFiles/202601R2.xlsx")
    download = mock_file(respx, "202602R1.xlsx")

    exit_code = tsb.main(
        [
            "--list-only",
            "--out",
            str(tmp_path),
            "--from-year",
            "2026",
            "--delay",
            "0",
            "--user-agent",
            UA,
        ],
        today=FEB_2026,
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert not download.called
    assert list(tmp_path.iterdir()) == []
    assert "https://www.tsb.org.tr/content/InsuranceExcelFiles/202602R1.xlsx" in out
    assert "https://www.tsb.org.tr/content/InsuranceExcelFiles/202601R2.xlsx" in out


@respx.mock
def test_month_without_a_published_list_is_recorded_as_missing(client, tmp_path):
    # Site, listesi olmayan ay için JSON `null` döndürüyor (2027-01 için gözlendi).
    mock_month_list(respx)
    mock_archive_link(respx, 2027, 2, None)
    mock_archive_link(respx, 2026, 12, "/content/InsuranceExcelFiles/202612R1.xlsx")
    mock_file(respx, "202612R1.xlsx")

    report = tsb.archive(client, tsb.LocalTarget(tmp_path), periods=[(2027, 1), (2026, 12)])

    assert report.missing == [(2027, 1)]
    assert [f.filename for f in report.downloaded] == ["202612R1.xlsx"]
    assert report.blocked is False


def mock_archive_links(router: respx.Router, links: dict[tuple[int, int], str]) -> respx.Route:
    """(yıl, site ay Id'si) -> yol eşlemesi; eşlemede olmayan her dönem `null` döner."""

    def respond(request: httpx.Request) -> httpx.Response:
        key = (int(request.url.params["Year"]), int(request.url.params["MonthId"]))
        return json_response(links.get(key))

    return router.get(f"{BASE}/InsuranceData/GetInsuranceDataArchiveFile").mock(side_effect=respond)


@respx.mock
def test_cli_goes_back_year_by_year_and_stops_after_a_year_with_no_lists(tmp_path):
    mock_month_list(respx)
    links = mock_archive_links(
        respx,
        {
            (2026, 3): "/content/InsuranceExcelFiles/202602R1.xlsx",  # Şubat 2026
            (2025, 12): "/content/InsuranceExcelFiles/202512R1.xlsx",  # Aralık 2025
        },
    )
    mock_file(respx, "202602R1.xlsx")
    mock_file(respx, "202512R1.xlsx")

    exit_code = tsb.main(
        ["--out", str(tmp_path), "--delay", "0", "--user-agent", UA], today=FEB_2026
    )

    assert exit_code == 0
    assert sorted(p.name for p in tmp_path.glob("*.xlsx")) == ["202512R1.xlsx", "202602R1.xlsx"]
    requested_years = {int(call.request.url.params["Year"]) for call in links.calls}
    # 2024'te hiç liste yok: 2023 ve öncesi sorulmaz.
    assert requested_years == {2026, 2025, 2024}
