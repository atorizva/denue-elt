import json
from pathlib import Path
from typing import Any

import duckdb
import pytest
from dlt.extract import DltResource

from denue_elt.extract.source import (
    DenueTokenError,
    build_buscar_area_act_url,
    denue_source,
    get_token,
    iter_denue_records,
)
from denue_elt.load.pipeline import DATASET_NAME, run_extract

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_PATH = FIXTURES / "denue_queretaro_sample.json"
NO_RESULTS_PATH = FIXTURES / "denue_no_results.json"


def load_sample() -> list[dict[str, Any]]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def load_no_results() -> str:
    return json.loads(NO_RESULTS_PATH.read_text(encoding="utf-8"))


class RecordingFetch:
    """Fake fetch keyed by the ``(registro_inicial, registro_final)`` window."""

    def __init__(self, pages: dict[tuple[int, int], Any]) -> None:
        self.pages = pages
        self.calls: list[tuple[int, int]] = []

    def __call__(self, url: str) -> Any:
        _, registro_inicial, registro_final, _, _ = url.rsplit("/", 4)
        window = (int(registro_inicial), int(registro_final))
        self.calls.append(window)
        return self.pages.get(window, load_no_results())


def test_url_targets_all_queretaro() -> None:
    url = build_buscar_area_act_url("test-token", 1, 5000)
    assert url.endswith("/BuscarAreaAct/22/0/0/0/0/0/0/0/0/0/1/5000/0/test-token")


def test_pagination_advances_by_page_size_and_stops_on_string_marker() -> None:
    pages = {
        (1, 2): [{"Id": "1"}, {"Id": "2"}],
        (3, 4): [{"Id": "3"}],
        (5, 6): load_no_results(),
    }
    fetch = RecordingFetch(pages)

    records = list(iter_denue_records(fetch, token="test-token", page_size=2))

    assert [record["Id"] for record in records] == ["1", "2", "3"]
    assert fetch.calls == [(1, 2), (3, 4), (5, 6)]


def test_pagination_stops_on_empty_array() -> None:
    fetch = RecordingFetch({(1, 2): []})

    assert list(iter_denue_records(fetch, token="test-token", page_size=2)) == []
    assert fetch.calls == [(1, 2)]


def test_fixture_is_the_end_of_data_marker() -> None:
    assert load_no_results() == "No hay resultados. "


def test_records_pass_through_unchanged_with_all_fields() -> None:
    sample = load_sample()
    fetch = RecordingFetch({(1, 5000): sample})

    records = list(iter_denue_records(fetch, token="test-token"))

    assert records == sample
    assert len(records[0]) == 34
    # Mixed casing from the API survives the extract layer untouched.
    assert {"CLEE", "CLASE_ACTIVIDAD_ID", "numero_local", "Fecha_Alta"} <= set(records[0])
    # The recorded sample covers blank optional fields.
    assert any(value == "" for record in records for value in record.values())


def test_missing_token_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INEGI_API_KEY", raising=False)
    fetch = RecordingFetch({})

    with pytest.raises(DenueTokenError, match="INEGI_API_KEY"):
        list(iter_denue_records(fetch, page_size=2))

    assert fetch.calls == []


def test_blank_token_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "   ")

    with pytest.raises(DenueTokenError, match="INEGI_API_KEY"):
        get_token()


def test_source_resource_uses_passed_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "test-token")
    sample = load_sample()
    fetch = RecordingFetch({(1, 2): sample})

    resource = denue_source(fetch=fetch, page_size=2)

    assert isinstance(resource, DltResource)
    assert list(resource) == sample


def test_pipeline_appends_records_with_dlt_load_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "test-token")
    monkeypatch.setenv("DLT_DATA_DIR", str(tmp_path / "dlt-data"))
    sample = load_sample()
    fetch = RecordingFetch({(1, 2): sample})
    db_path = tmp_path / "denue.duckdb"

    run_extract(db_path=db_path, fetch=fetch, page_size=2)
    run_extract(db_path=db_path, fetch=fetch, page_size=2)

    with duckdb.connect(str(db_path), read_only=True) as con:
        columns = [row[0] for row in con.execute(f"describe {DATASET_NAME}.denue").fetchall()]
        row = con.execute(
            f'select count(*), count("_dlt_load_id") from {DATASET_NAME}.denue'
        ).fetchone()

    assert "_dlt_load_id" in columns
    assert row == (len(sample) * 2, len(sample) * 2)
