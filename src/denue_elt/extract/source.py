"""Custom dlt source for INEGI's DENUE ``BuscarAreaAct`` endpoint.

The source is built on dlt's REST client and paginator infrastructure instead
of a hand-rolled HTTP loop: ``DenueRESTClient`` reuses dlt's ``requests``
session (retries, timeouts, TLS/proxy settings), and ``DenueWindowPaginator``
advances the ``registro_inicial``/``registro_final`` URL path segments until
the API returns its ``"No hay resultados. "`` end-of-data marker.

The DENUE token must be the last path segment, which no built-in dlt auth
supports, and dlt's ``RESTClient`` URL logging only redacts query parameters.
``DenueRESTClient`` therefore masks the path token in logs and errors.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import dlt
from dlt.common import logger
from dlt.sources.helpers.rest_client import RESTClient
from dlt.sources.helpers.rest_client.paginators import BasePaginator
from requests import Request, Response, Session
from requests.exceptions import RequestException

TOKEN_ENV_VAR = "INEGI_API_KEY"
API_BASE_URL = "https://www.inegi.org.mx/app/api/denue/v1/consulta"
QUERETARO_ENTIDAD = "22"
PAGE_SIZE = 5000
"""Maximum number of records returned per request (observed API page cap)."""

REGISTRO_INICIAL_PLACEHOLDER = "{registro_inicial}"
REGISTRO_FINAL_PLACEHOLDER = "{registro_final}"
REDACTED = "***"


class DenueTokenError(RuntimeError):
    """Raised when the INEGI API token is not configured."""


class DenueRequestError(RuntimeError):
    """Raised when the DENUE API request fails or returns invalid JSON."""


class DenueResponseError(RuntimeError):
    """Raised when the DENUE API returns an unexpected record shape."""


def get_token(env: Mapping[str, str] | None = None) -> str:
    """Return the INEGI API token from the environment, or fail fast.

    The message deliberately does not include the token value. A missing or
    blank variable raises :class:`DenueTokenError` naming the expected
    variable so the fix is obvious.
    """
    source = os.environ if env is None else env
    token = source.get(TOKEN_ENV_VAR, "").strip()
    if not token:
        raise DenueTokenError(
            f"{TOKEN_ENV_VAR} is not set. Export the INEGI DENUE API token "
            f"(for example: export {TOKEN_ENV_VAR}=<token>) and retry."
        )
    return token


def _redact(value: str, token: str) -> str:
    """Replace the token wherever it appears in a string."""
    return value.replace(token, REDACTED) if token else value


def build_buscar_area_act_path(
    token: str,
    *,
    entidad: str = QUERETARO_ENTIDAD,
) -> str:
    """Build the ``BuscarAreaAct`` path template for "all of Querétaro".

    Every selector other than ``entidad`` is ``0`` (wildcard), matching the
    validated "all Querétaro" query. The record window is left as
    ``{registro_inicial}``/``{registro_final}`` placeholders for
    :class:`DenueWindowPaginator` to fill in per request.
    """
    selectors = "/".join(["0"] * 9)
    return (
        f"BuscarAreaAct/{entidad}/{selectors}"
        f"/{REGISTRO_INICIAL_PLACEHOLDER}/{REGISTRO_FINAL_PLACEHOLDER}/0/{token}"
    )


def build_buscar_area_act_url(
    token: str,
    registro_inicial: int,
    registro_final: int,
    *,
    entidad: str = QUERETARO_ENTIDAD,
) -> str:
    """Build a concrete ``BuscarAreaAct`` URL for one record window."""
    path = build_buscar_area_act_path(token, entidad=entidad)
    path = path.replace(REGISTRO_INICIAL_PLACEHOLDER, str(registro_inicial))
    path = path.replace(REGISTRO_FINAL_PLACEHOLDER, str(registro_final))
    return f"{API_BASE_URL}/{path}"


class DenueWindowPaginator(BasePaginator):
    """Advance record windows in URL path segments until end-of-data.

    dlt's built-in offset/page paginators only modify query parameters, but
    DENUE exposes the window as two path segments. This paginator rewrites
    those segments before every request. Windows never overlap: the start
    advances by the full page size, so a partial final page is still yielded
    and the following request returns the end-of-data marker.
    """

    def __init__(self, page_size: int = PAGE_SIZE, first_record: int = 1) -> None:
        super().__init__()
        if page_size <= 0:
            raise ValueError(f"page_size must be a positive integer, got {page_size!r}")
        self.page_size = page_size
        self.first_record = first_record
        self.end_of_data = False
        self._registro_inicial = first_record
        self._url_template: str = ""

    def init_request(self, request: Request) -> None:
        """Capture the URL template and position it at the first window."""
        self._has_next_page = True
        self.end_of_data = False
        self._registro_inicial = self.first_record
        url = request.url
        if not isinstance(url, str):
            raise ValueError("DENUE request URL must be a string")
        self._url_template = url
        self.update_request(request)

    def update_state(self, response: Response, data: list[Any] | None = None) -> None:
        """Stop on the string marker (or empty array), otherwise advance."""
        try:
            payload = response.json()
        except ValueError:
            raise DenueRequestError("DENUE API returned a body that is not valid JSON") from None

        if not isinstance(payload, list) or not payload:
            # End-of-data marker ("No hay resultados. ") or any other
            # non-array response: stop paginating.
            self._has_next_page = False
            self.end_of_data = True
            return

        self._registro_inicial += self.page_size

    def update_request(self, request: Request) -> None:
        """Point the request at the current record window."""
        registro_final = self._registro_inicial + self.page_size - 1
        request.url = self._url_template.replace(
            REGISTRO_INICIAL_PLACEHOLDER, str(self._registro_inicial)
        ).replace(REGISTRO_FINAL_PLACEHOLDER, str(registro_final))

    def __str__(self) -> str:
        registro_final = self._registro_inicial + self.page_size - 1
        return (
            super().__str__()
            + f": page_size: {self.page_size}"
            + f" current window: {self._registro_inicial}-{registro_final}"
        )


class DenueRESTClient(RESTClient):
    """REST client that keeps the DENUE path token out of logs and errors."""

    def __init__(
        self,
        *,
        token: str,
        paginator: DenueWindowPaginator,
        session: Session | None = None,
    ) -> None:
        self._token = token
        if session is None:
            super().__init__(base_url=API_BASE_URL, paginator=paginator)
        else:
            super().__init__(
                base_url=API_BASE_URL,
                paginator=paginator,
                session=session,
            )

    def _log_request(self, request: Request, prepared_url: str) -> None:
        # Do not call the base implementation: its debug branch logs the
        # unsanitized request URL, which contains the token in the path.
        method = (request.method or "GET").upper()
        logger.info(f"Making {method} request to {_redact(prepared_url, self._token)}")

    def _create_response_handler(self) -> Callable[[Response, Any, Any], None]:
        # The base handler includes the response URL, which would leak the
        # token in the path. Report the status code only.
        def handler(response: Response, *args: Any, **kwargs: Any) -> None:
            if response.status_code >= 400:
                raise DenueRequestError(
                    f"DENUE API request failed with HTTP {response.status_code}"
                )

        return handler


def iter_denue_records(
    *,
    token: str | None = None,
    entidad: str = QUERETARO_ENTIDAD,
    page_size: int = PAGE_SIZE,
    first_record: int = 1,
    session: Session | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield DENUE records page by page using dlt's REST client.

    ``token`` defaults to :func:`get_token` and is resolved on first
    iteration, before any request. ``session`` is a test seam: pass a
    ``requests.Session`` subclass with a canned ``send`` to exercise
    pagination without live network.
    """
    resolved_token = get_token() if token is None else token
    paginator = DenueWindowPaginator(page_size=page_size, first_record=first_record)
    client = DenueRESTClient(
        token=resolved_token,
        paginator=paginator,
        session=session,
    )
    path = build_buscar_area_act_path(resolved_token, entidad=entidad)

    try:
        for page in client.paginate(
            path=path,
            paginator=paginator,
            data_selector="$",
        ):
            if paginator.end_of_data:
                break
            for record in page:
                if not isinstance(record, dict):
                    raise DenueResponseError(
                        "DENUE API returned an array item that is not a JSON object"
                    )
                yield record
    except RequestException as exc:
        # Connection/timeout errors may embed the request URL; strip the token.
        raise DenueRequestError(
            f"DENUE API request failed: {_redact(str(exc), resolved_token)}"
        ) from None


@dlt.resource(name="denue", write_disposition="append")
def denue_source(
    *,
    token: str | None = None,
    entidad: str = QUERETARO_ENTIDAD,
    page_size: int = PAGE_SIZE,
    first_record: int = 1,
    session: Session | None = None,
) -> Iterator[dict[str, Any]]:
    """dlt resource yielding the raw DENUE records for all of Querétaro.

    Fields are passed through untouched; dlt normalizes them into bronze
    columns and stamps each row with ``_dlt_load_id``.
    """
    yield from iter_denue_records(
        token=token,
        entidad=entidad,
        page_size=page_size,
        first_record=first_record,
        session=session,
    )
