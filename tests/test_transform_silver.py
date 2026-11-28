import json
import re
from pathlib import Path
from typing import Any

import duckdb

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_PATH = FIXTURES / "denue_queretaro_sample.json"
SILVER_SQL = Path(__file__).resolve().parents[1] / "sql" / "silver" / "001_unidades_economicas.sql"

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
BRONZE_COLUMNS = [*DATA_COLUMNS, "_dlt_load_id", "_dlt_id"]


def load_sample() -> list[dict[str, Any]]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def snake_case(name: str) -> str:
    """Normalize API field names the way dlt's naming convention does."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def bronze_rows() -> list[dict[str, Any]]:
    """Mirror dlt's snake_case landing shape from the API fixture."""
    rows = []
    for index, record in enumerate(load_sample()):
        row = {snake_case(key): value for key, value in record.items()}
        row["_dlt_load_id"] = "100.0"
        row["_dlt_id"] = f"row-{index}"
        rows.append(row)
    return rows


def build_silver_db(rows: list[dict[str, Any]]) -> duckdb.DuckDBPyConnection:
    """Create an in-memory bronze table, run the silver SQL, return the connection."""
    con = duckdb.connect()
    con.execute("CREATE SCHEMA bronze")
    columns = ", ".join(f"{column} VARCHAR" for column in BRONZE_COLUMNS)
    con.execute(f"CREATE TABLE bronze.denue ({columns})")
    placeholders = ", ".join("?" for _ in BRONZE_COLUMNS)
    con.executemany(
        f"INSERT INTO bronze.denue ({', '.join(BRONZE_COLUMNS)}) VALUES ({placeholders})",
        [tuple(row[column] for column in BRONZE_COLUMNS) for row in rows],
    )
    con.execute(SILVER_SQL.read_text(encoding="utf-8"))
    return con


def test_fixture_covers_every_canonical_column() -> None:
    record = load_sample()[0]

    assert {snake_case(key) for key in record} == set(DATA_COLUMNS)


def test_silver_keeps_the_latest_load_per_id() -> None:
    rows = bronze_rows()
    first = next(row for row in rows if row["id"] == "9544041")
    older = {**first, "nombre": "OLD VERSION", "_dlt_load_id": "50.0", "_dlt_id": "old"}
    newer = {**first, "nombre": "NEW VERSION", "_dlt_load_id": "200.0", "_dlt_id": "new"}

    # Insert the newest row before the oldest one: ordering must follow the
    # dlt load id, not insertion order.
    con = build_silver_db([*rows, newer, older])

    assert con.execute(
        "SELECT nombre FROM silver.unidades_economicas WHERE id = '9544041'"
    ).fetchall() == [("NEW VERSION",)]
    assert con.execute(
        "SELECT count(*), count(DISTINCT id) FROM silver.unidades_economicas"
    ).fetchone() == (len(rows), len(rows))


def test_silver_tie_breaks_equal_loads_deterministically() -> None:
    rows = bronze_rows()
    first = next(row for row in rows if row["id"] == "9544041")
    base = [row for row in rows if row["id"] != "9544041"]
    alpha = {**first, "nombre": "ALPHA", "_dlt_load_id": "100.0", "_dlt_id": "row-a"}
    beta = {**first, "nombre": "BETA", "_dlt_load_id": "100.0", "_dlt_id": "row-b"}

    con = build_silver_db([*base, alpha, beta])

    # Same load id -> highest _dlt_id wins, regardless of insertion order.
    assert con.execute(
        "SELECT nombre FROM silver.unidades_economicas WHERE id = '9544041'"
    ).fetchall() == [("BETA",)]


def test_silver_casts_coordinates_and_keeps_codes_as_text() -> None:
    con = build_silver_db(bronze_rows())

    types = {
        row[0]: row[1] for row in con.execute("DESCRIBE silver.unidades_economicas").fetchall()
    }

    assert types["longitud"] == "DOUBLE"
    assert types["latitud"] == "DOUBLE"
    for code in ("clee", "id", "cp", "ageb", "clase_actividad_id", "fecha_alta"):
        assert types[code] == "VARCHAR"
    assert con.execute(
        "SELECT longitud, latitud FROM silver.unidades_economicas WHERE id = '9544041'"
    ).fetchone() == (-100.37872716, 20.60434275)


def test_silver_exposes_exactly_the_data_columns_plus_load_id() -> None:
    con = build_silver_db(bronze_rows())

    columns = [row[0] for row in con.execute("DESCRIBE silver.unidades_economicas").fetchall()]

    assert set(columns) == {*DATA_COLUMNS, "_dlt_load_id"}
    assert len(columns) == len(DATA_COLUMNS) + 1
    assert "_dlt_id" not in columns


def test_silver_sql_is_idempotent() -> None:
    con = build_silver_db(bronze_rows())

    con.execute(SILVER_SQL.read_text(encoding="utf-8"))

    assert con.execute(
        "SELECT count(*), count(DISTINCT id) FROM silver.unidades_economicas"
    ).fetchone() == (len(load_sample()), len(load_sample()))
