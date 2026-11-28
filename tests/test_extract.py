import json
from pathlib import Path
from typing import Any

import duckdb
import pytest
from dlt.common import logger
from dlt.extract import DltResource
from requests import PreparedRequest, Response, Session
from requests.exceptions import ConnectionError

from denue_elt.extract.source import (
    REDACTED,
    DenueRequestError,
    DenueRESTClient,
    DenueTokenError,
    DenueWindowPaginator,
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


def make_response(payload: Any, url: str) -> Response:
    response = Response()
    response.status_code = 200
    response.headers["Content-Type"] = "application/json"
    response._content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    response.encoding = "utf-8"
    response.url = url
    return response


class FakeSession(Session):
    """Requests session with a canned response per record window."""

    def __init__(self, pages: dict[tuple[int, int], Any]) -> None:
        super().__init__()
        self.pages = pages
        self.windows: list[tuple[int, int]] = []

    def send(self, request: PreparedRequest, **kwargs: Any) -> Response:
        url = request.url or ""
        _, registro_inicial, registro_final, _, _ = url.rsplit("/", 4)
        window = (int(registro_inicial), int(registro_final))
        self.windows.append(window)
        return make_response(self.pages.get(window, load_no_results()), url)


class FailingSession(Session):
    """Session that fails with an exception containing the full URL."""

    def send(self, request: PreparedRequest, **kwargs: Any) -> Response:
        raise ConnectionError(f"connection failed for {request.url}")


def test_url_targets_all_queretaro() -> None:
    url = build_buscar_area_act_url("test-token", 1, 5000)
    assert url == (
        "https://www.inegi.org.mx/app/api/denue/v1/consulta/"
        "BuscarAreaAct/22/0/0/0/0/0/0/0/0/0/1/5000/0/test-token"
    )


def test_pagination_advances_by_page_size_and_stops_on_string_marker() -> None:
    pages = {
        (1, 2): [{"Id": "1"}, {"Id": "2"}],
        (3, 4): [{"Id": "3"}],
        (5, 6): load_no_results(),
    }
    session = FakeSession(pages)

    records = list(iter_denue_records(session=session, token="test-token", page_size=2))

    assert [record["Id"] for record in records] == ["1", "2", "3"]
    assert session.windows == [(1, 2), (3, 4), (5, 6)]


def test_pagination_stops_on_empty_array() -> None:
    session = FakeSession({(1, 2): []})

    assert list(iter_denue_records(session=session, token="test-token", page_size=2)) == []
    assert session.windows == [(1, 2)]


def test_fixture_is_the_end_of_data_marker() -> None:
    assert load_no_results() == "No hay resultados. "


def test_records_pass_through_unchanged_with_all_fields() -> None:
    sample = load_sample()
    session = FakeSession({(1, 5000): sample})

    records = list(iter_denue_records(session=session, token="test-token"))

    assert records == sample
    assert len(records[0]) == 34
    # Mixed casing from the API survives the extract layer untouched.
    assert {"CLEE", "CLASE_ACTIVIDAD_ID", "numero_local", "Fecha_Alta"} <= set(records[0])
    # The recorded sample covers blank optional fields.
    assert any(value == "" for record in records for value in record.values())


def test_missing_token_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INEGI_API_KEY", raising=False)
    session = FakeSession({})

    with pytest.raises(DenueTokenError, match="INEGI_API_KEY"):
        list(iter_denue_records(session=session, page_size=2))

    assert session.windows == []


def test_blank_token_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "   ")

    with pytest.raises(DenueTokenError, match="INEGI_API_KEY"):
        get_token()


def test_source_resource_uses_passed_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "test-token")
    sample = load_sample()
    session = FakeSession({(1, 2): sample})

    resource = denue_source(session=session, page_size=2)

    assert isinstance(resource, DltResource)
    assert list(resource) == sample


def test_token_is_redacted_from_request_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    messages: list[str] = []
    monkeypatch.setattr(logger, "info", lambda message, *args, **kwargs: messages.append(message))
    token = "super-secret-token"
    session = FakeSession({(1, 2): [{"Id": "1"}]})

    list(iter_denue_records(session=session, token=token, page_size=2))

    assert messages
    assert all(token not in message for message in messages)
    assert any(REDACTED in message for message in messages)


def test_connection_errors_redact_token() -> None:
    token = "super-secret-token"

    with pytest.raises(DenueRequestError) as excinfo:
        list(iter_denue_records(session=FailingSession(), token=token, page_size=2))

    message = str(excinfo.value)
    assert token not in message
    assert REDACTED in message


def test_http_errors_redact_token() -> None:
    token = "super-secret-token"
    client = DenueRESTClient(token=token, paginator=DenueWindowPaginator())
    response = Response()
    response.status_code = 500
    response.url = f"https://example.test/{token}"
    handler = client._create_response_handler()

    with pytest.raises(DenueRequestError, match="HTTP 500") as excinfo:
        handler(response, None, None)

    assert token not in str(excinfo.value)


def test_pipeline_appends_records_with_dlt_load_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "test-token")
    monkeypatch.setenv("DLT_DATA_DIR", str(tmp_path / "dlt-data"))
    sample = load_sample()
    session = FakeSession({(1, 2): sample})
    db_path = tmp_path / "denue.duckdb"

    run_extract(db_path=db_path, session=session, page_size=2)
    run_extract(db_path=db_path, session=session, page_size=2)

    with duckdb.connect(str(db_path), read_only=True) as con:
        columns = [row[0] for row in con.execute(f"describe {DATASET_NAME}.denue").fetchall()]
        row = con.execute(
            f'select count(*), count("_dlt_load_id") from {DATASET_NAME}.denue'
        ).fetchone()

    assert "_dlt_load_id" in columns
    assert row == (len(sample) * 2, len(sample) * 2)
