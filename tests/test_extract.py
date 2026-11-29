import json
from collections.abc import Callable, Iterator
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

ResponseFactory = Callable[[Any, str], Response]


class _FakeSession(Session):
    """Requests session with a canned response per record window."""

    def __init__(
        self,
        pages: dict[tuple[int, int], Any],
        no_results: str,
        make_response: ResponseFactory,
    ) -> None:
        super().__init__()
        self.pages = pages
        self.no_results = no_results
        self._make_response = make_response
        self.windows: list[tuple[int, int]] = []

    def send(self, request: PreparedRequest, **kwargs: Any) -> Response:
        url = request.url or ""
        _, registro_inicial, registro_final, _, _ = url.rsplit("/", 4)
        window = (int(registro_inicial), int(registro_final))
        self.windows.append(window)
        return self._make_response(self.pages.get(window, self.no_results), url)


class _FailingSession(Session):
    """Session that fails with an exception containing the full URL."""

    def send(self, request: PreparedRequest, **kwargs: Any) -> Response:
        raise ConnectionError(f"connection failed for {request.url}")


FakeSessionFactory = Callable[[dict[tuple[int, int], Any]], _FakeSession]


@pytest.fixture(scope="session")
def api_token() -> str:
    return "test-token"


@pytest.fixture(scope="session")
def secret_token() -> str:
    return "super-secret-token"


@pytest.fixture
def make_response() -> ResponseFactory:
    def _make_response(payload: Any, url: str) -> Response:
        response = Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        response.encoding = "utf-8"
        response.url = url
        return response

    return _make_response


@pytest.fixture
def fake_session(make_response: ResponseFactory, no_results: str) -> Iterator[FakeSessionFactory]:
    sessions: list[_FakeSession] = []

    def build(pages: dict[tuple[int, int], Any]) -> _FakeSession:
        session = _FakeSession(pages, no_results, make_response)
        sessions.append(session)
        return session

    yield build
    for session in sessions:
        session.close()


@pytest.fixture
def failing_session() -> Iterator[_FailingSession]:
    session = _FailingSession()
    yield session
    session.close()


@pytest.fixture
def rest_client(secret_token: str) -> DenueRESTClient:
    return DenueRESTClient(token=secret_token, paginator=DenueWindowPaginator())


def test_url_targets_all_queretaro(api_token: str) -> None:
    url = build_buscar_area_act_url(api_token, 1, 5000)
    assert url == (
        "https://www.inegi.org.mx/app/api/denue/v1/consulta/"
        "BuscarAreaAct/22/0/0/0/0/0/0/0/0/0/1/5000/0/test-token"
    )


def test_pagination_advances_by_page_size_and_stops_on_string_marker(
    fake_session: FakeSessionFactory, no_results: str, api_token: str
) -> None:
    pages = {
        (1, 2): [{"Id": "1"}, {"Id": "2"}],
        (3, 4): [{"Id": "3"}],
        (5, 6): no_results,
    }
    session = fake_session(pages)

    records = list(iter_denue_records(session=session, token=api_token, page_size=2))

    assert [record["Id"] for record in records] == ["1", "2", "3"]
    assert session.windows == [(1, 2), (3, 4), (5, 6)]


def test_pagination_stops_on_empty_array(fake_session: FakeSessionFactory, api_token: str) -> None:
    session = fake_session({(1, 2): []})

    assert list(iter_denue_records(session=session, token=api_token, page_size=2)) == []
    assert session.windows == [(1, 2)]


def test_fixture_is_the_end_of_data_marker(no_results: str) -> None:
    assert no_results == "No hay resultados. "


def test_records_pass_through_unchanged_with_all_fields(
    fake_session: FakeSessionFactory,
    sample_records: list[dict[str, Any]],
    api_token: str,
) -> None:
    session = fake_session({(1, 5000): sample_records})

    records = list(iter_denue_records(session=session, token=api_token))

    assert records == sample_records
    assert len(records[0]) == 34
    # Mixed casing from the API survives the extract layer untouched.
    assert {"CLEE", "CLASE_ACTIVIDAD_ID", "numero_local", "Fecha_Alta"} <= set(records[0])
    # The recorded sample covers blank optional fields.
    assert any(value == "" for record in records for value in record.values())


def test_missing_token_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch, fake_session: FakeSessionFactory
) -> None:
    monkeypatch.delenv("INEGI_API_KEY", raising=False)
    session = fake_session({})

    with pytest.raises(DenueTokenError, match="INEGI_API_KEY"):
        list(iter_denue_records(session=session, page_size=2))

    assert session.windows == []


def test_blank_token_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INEGI_API_KEY", "   ")

    with pytest.raises(DenueTokenError, match="INEGI_API_KEY"):
        get_token()


def test_source_resource_uses_passed_session(
    monkeypatch: pytest.MonkeyPatch,
    fake_session: FakeSessionFactory,
    sample_records: list[dict[str, Any]],
    api_token: str,
) -> None:
    monkeypatch.setenv("INEGI_API_KEY", api_token)
    session = fake_session({(1, 2): sample_records})

    resource = denue_source(session=session, page_size=2)

    assert isinstance(resource, DltResource)
    assert list(resource) == sample_records


def test_token_is_redacted_from_request_logs(
    monkeypatch: pytest.MonkeyPatch,
    fake_session: FakeSessionFactory,
    secret_token: str,
) -> None:
    messages: list[str] = []
    monkeypatch.setattr(logger, "info", lambda message, *args, **kwargs: messages.append(message))
    session = fake_session({(1, 2): [{"Id": "1"}]})

    list(iter_denue_records(session=session, token=secret_token, page_size=2))

    assert messages
    assert all(secret_token not in message for message in messages)
    assert any(REDACTED in message for message in messages)


def test_connection_errors_redact_token(
    failing_session: _FailingSession, secret_token: str
) -> None:
    with pytest.raises(DenueRequestError) as excinfo:
        list(iter_denue_records(session=failing_session, token=secret_token, page_size=2))

    message = str(excinfo.value)
    assert secret_token not in message
    assert REDACTED in message


def test_http_errors_redact_token(rest_client: DenueRESTClient, secret_token: str) -> None:
    response = Response()
    response.status_code = 500
    response.url = f"https://example.test/{secret_token}"
    handler = rest_client._create_response_handler()

    with pytest.raises(DenueRequestError, match="HTTP 500") as excinfo:
        handler(response, None, None)

    assert secret_token not in str(excinfo.value)


def test_pipeline_appends_records_with_dlt_load_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_session: FakeSessionFactory,
    sample_records: list[dict[str, Any]],
    api_token: str,
) -> None:
    monkeypatch.setenv("INEGI_API_KEY", api_token)
    monkeypatch.setenv("DLT_DATA_DIR", str(tmp_path / "dlt-data"))
    session = fake_session({(1, 2): sample_records})
    db_path = tmp_path / "denue.duckdb"

    run_extract(db_path=db_path, session=session, page_size=2)
    run_extract(db_path=db_path, session=session, page_size=2)

    with duckdb.connect(str(db_path), read_only=True) as con:
        columns = [row[0] for row in con.execute(f"describe {DATASET_NAME}.denue").fetchall()]
        row = con.execute(
            f'select count(*), count("_dlt_load_id") from {DATASET_NAME}.denue'
        ).fetchone()

    assert "_dlt_load_id" in columns
    assert row == (len(sample_records) * 2, len(sample_records) * 2)
