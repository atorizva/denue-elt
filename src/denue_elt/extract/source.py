"""Custom dlt source for INEGI's DENUE ``BuscarAreaAct`` endpoint.

The endpoint returns a bare JSON array of flat records for a given record
window (``registro_inicial`` .. ``registro_final``). When the window starts
past the last record, it returns the JSON string ``"No hay resultados. "``
instead of an empty array, which is how pagination terminates.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import dlt

TOKEN_ENV_VAR = "INEGI_API_KEY"
API_BASE_URL = "https://www.inegi.org.mx/app/api/denue/v1/consulta"
QUERETARO_ENTIDAD = "22"
PAGE_SIZE = 5000
"""Maximum number of records returned per request (observed API page cap)."""

FetchCallable = Callable[[str], Any]
"""Takes a request URL and returns the decoded JSON response (an array or a string)."""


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


def build_buscar_area_act_url(
    token: str,
    registro_inicial: int,
    registro_final: int,
    *,
    entidad: str = QUERETARO_ENTIDAD,
) -> str:
    """Build a ``BuscarAreaAct`` URL for "all of Querétaro" in a record window.

    Every selector other than ``entidad`` is ``0`` (wildcard), matching the
    validated "all Querétaro" query.
    """
    selectors = "/".join(["0"] * 9)
    return (
        f"{API_BASE_URL}/BuscarAreaAct/{entidad}/{selectors}"
        f"/{registro_inicial}/{registro_final}/0/{token}"
    )


def default_fetch(url: str, *, timeout: float = 60.0) -> Any:
    """Fetch and JSON-decode a DENUE response.

    Errors are re-raised without the request URL so the token embedded in the
    path can never leak into logs or tracebacks.
    """
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "denue-elt/0.2 (+https://github.com/atorizva/denue-elt)",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise DenueRequestError(f"DENUE API request failed with HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise DenueRequestError(f"DENUE API request failed: {exc.reason}") from None

    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise DenueRequestError("DENUE API returned a body that is not valid JSON") from exc


def iter_denue_records(
    fetch: FetchCallable = default_fetch,
    *,
    token: str | None = None,
    entidad: str = QUERETARO_ENTIDAD,
    page_size: int = PAGE_SIZE,
    first_record: int = 1,
) -> Iterator[dict[str, Any]]:
    """Yield DENUE records page by page until the API signals end-of-data.

    Windows never overlap: ``registro_inicial`` advances by ``page_size``
    regardless of how many rows the API returned, so a partial final page is
    yielded in full and the next (past-the-end) request terminates the loop.
    A non-array response — including the ``"No hay resultados. "`` marker —
    stops pagination.

    ``token`` defaults to :func:`get_token` and is resolved lazily, on first
    iteration, so constructing the source never touches the environment.
    """
    if page_size <= 0:
        raise ValueError(f"page_size must be a positive integer, got {page_size!r}")

    resolved_token = get_token() if token is None else token
    registro_inicial = first_record

    while True:
        registro_final = registro_inicial + page_size - 1
        url = build_buscar_area_act_url(
            resolved_token,
            registro_inicial,
            registro_final,
            entidad=entidad,
        )
        response = fetch(url)

        if not isinstance(response, list):
            # End-of-data marker ("No hay resultados. ") or any other
            # non-array response: stop paginating.
            return
        if not response:
            # Defensive: treat an empty page as end-of-data instead of
            # looping forever on the same window.
            return

        for record in response:
            if not isinstance(record, dict):
                raise DenueResponseError(
                    "DENUE API returned an array item that is not a JSON object"
                )
            yield record

        registro_inicial += page_size


@dlt.resource(name="denue", write_disposition="append")
def denue_source(
    fetch: FetchCallable = default_fetch,
    *,
    token: str | None = None,
    entidad: str = QUERETARO_ENTIDAD,
    page_size: int = PAGE_SIZE,
    first_record: int = 1,
) -> Iterator[dict[str, Any]]:
    """dlt resource yielding the raw DENUE records for all of Querétaro.

    Fields are passed through untouched; dlt normalizes them into bronze
    columns and stamps each row with ``_dlt_load_id``.
    """
    yield from iter_denue_records(
        fetch,
        token=token,
        entidad=entidad,
        page_size=page_size,
        first_record=first_record,
    )
