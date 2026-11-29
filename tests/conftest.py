"""Shared, read-only fixtures for the DENUE ELT test suite.

Database builders stay in their own test modules: each one is only used by a
single module and needs function-scoped teardown. The fixtures here are
session-scoped because they only read repository files once.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

DATA_COLUMNS = [
    "clee",
    "id",
    "nombre",
    "razon_social",
    "clase_actividad",
    "estrato",
    "tipo_vialidad",
    "calle",
    "num_exterior",
    "num_interior",
    "colonia",
    "cp",
    "ubicacion",
    "telefono",
    "correo_e",
    "sitio_internet",
    "tipo",
    "longitud",
    "latitud",
    "tipo_corredor_industrial",
    "nom_corredor_industrial",
    "numero_local",
    "ageb",
    "manzana",
    "clase_actividad_id",
    "edificio_piso",
    "sector_actividad_id",
    "subsector_actividad_id",
    "rama_actividad_id",
    "subrama_actividad_id",
    "edificio",
    "tipo_asentamiento",
    "fecha_alta",
    "area_geo",
]


@pytest.fixture(scope="session")
def root_dir() -> Path:
    """The repository root, used to locate SQL files."""
    return Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """The directory holding the JSON/CSV test fixtures."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def sample_records(fixtures_dir: Path) -> list[dict[str, Any]]:
    """The recorded DENUE API response, loaded once per test session."""
    path = fixtures_dir / "denue_queretaro_sample.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def no_results(fixtures_dir: Path) -> str:
    """The DENUE end-of-data marker payload."""
    path = fixtures_dir / "denue_no_results.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def data_columns() -> list[str]:
    """The 34 canonical snake_case DENUE data columns."""
    return list(DATA_COLUMNS)


@pytest.fixture(scope="session")
def bronze_columns(data_columns: list[str]) -> list[str]:
    """The data columns plus dlt's load id and row id."""
    return [*data_columns, "_dlt_load_id", "_dlt_id"]
