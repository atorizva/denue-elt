import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

SilverDbFactory = Callable[[list[dict[str, Any]]], duckdb.DuckDBPyConnection]


def snake_case(name: str) -> str:
    """Normalize API field names the way dlt's naming convention does."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


@pytest.fixture(scope="session")
def silver_sql(root_dir: Path) -> str:
    path = root_dir / "sql" / "silver" / "001_unidades_economicas.sql"
    return path.read_text(encoding="utf-8")


@pytest.fixture
def bronze_rows(
    sample_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Mirror dlt's snake_case landing shape from the API fixture."""
    rows = []
    for index, record in enumerate(sample_records):
        row = {snake_case(key): value for key, value in record.items()}
        row["_dlt_load_id"] = "100.0"
        row["_dlt_id"] = f"row-{index}"
        rows.append(row)
    return rows


@pytest.fixture
def silver_db_factory(bronze_columns: list[str], silver_sql: str) -> Iterator[SilverDbFactory]:
    """Build in-memory bronze tables and run the silver SQL on each.

    Every connection created through the factory is closed at teardown, so
    tests that need custom bronze rows can still request a fresh database
    without leaking handles.
    """
    connections: list[duckdb.DuckDBPyConnection] = []

    def build(rows: list[dict[str, Any]]) -> duckdb.DuckDBPyConnection:
        con = duckdb.connect()
        connections.append(con)
        con.execute("CREATE SCHEMA bronze")
        columns = ", ".join(f"{column} VARCHAR" for column in bronze_columns)
        con.execute(f"CREATE TABLE bronze.denue ({columns})")
        placeholders = ", ".join("?" for _ in bronze_columns)
        con.executemany(
            f"INSERT INTO bronze.denue ({', '.join(bronze_columns)}) VALUES ({placeholders})",
            [tuple(row[column] for column in bronze_columns) for row in rows],
        )
        con.execute(silver_sql)
        return con

    yield build
    for con in connections:
        con.close()


@pytest.fixture
def silver_db(
    silver_db_factory: SilverDbFactory, bronze_rows: list[dict[str, Any]]
) -> duckdb.DuckDBPyConnection:
    """Silver database built from the recorded sample fixture."""
    return silver_db_factory(bronze_rows)


@pytest.fixture
def silver_types(silver_db: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return {
        row[0]: row[1]
        for row in silver_db.execute("DESCRIBE silver.unidades_economicas").fetchall()
    }


def test_fixture_covers_every_canonical_column(
    sample_records: list[dict[str, Any]], data_columns: list[str]
) -> None:
    record = sample_records[0]

    assert {snake_case(key) for key in record} == set(data_columns)


def test_silver_keeps_the_latest_load_per_id(
    silver_db_factory: SilverDbFactory, bronze_rows: list[dict[str, Any]]
) -> None:
    first = next(row for row in bronze_rows if row["id"] == "9544041")
    older = {**first, "nombre": "OLD VERSION", "_dlt_load_id": "50.0", "_dlt_id": "old"}
    newer = {**first, "nombre": "NEW VERSION", "_dlt_load_id": "200.0", "_dlt_id": "new"}

    # Insert the newest row before the oldest one: ordering must follow the
    # dlt load id, not insertion order.
    con = silver_db_factory([*bronze_rows, newer, older])

    assert con.execute(
        "SELECT nombre FROM silver.unidades_economicas WHERE id = '9544041'"
    ).fetchall() == [("NEW VERSION",)]
    assert con.execute(
        "SELECT count(*), count(DISTINCT id) FROM silver.unidades_economicas"
    ).fetchone() == (len(bronze_rows), len(bronze_rows))


def test_silver_tie_breaks_equal_loads_deterministically(
    silver_db_factory: SilverDbFactory, bronze_rows: list[dict[str, Any]]
) -> None:
    first = next(row for row in bronze_rows if row["id"] == "9544041")
    base = [row for row in bronze_rows if row["id"] != "9544041"]
    alpha = {**first, "nombre": "ALPHA", "_dlt_load_id": "100.0", "_dlt_id": "row-a"}
    beta = {**first, "nombre": "BETA", "_dlt_load_id": "100.0", "_dlt_id": "row-b"}

    con = silver_db_factory([*base, alpha, beta])

    # Same load id -> highest _dlt_id wins, regardless of insertion order.
    assert con.execute(
        "SELECT nombre FROM silver.unidades_economicas WHERE id = '9544041'"
    ).fetchall() == [("BETA",)]


@pytest.mark.parametrize(
    ("column", "expected_type"),
    [
        ("longitud", "DOUBLE"),
        ("latitud", "DOUBLE"),
        ("clee", "VARCHAR"),
        ("id", "VARCHAR"),
        ("cp", "VARCHAR"),
        ("ageb", "VARCHAR"),
        ("clase_actividad_id", "VARCHAR"),
        ("fecha_alta", "VARCHAR"),
    ],
)
def test_silver_column_types(silver_types: dict[str, str], column: str, expected_type: str) -> None:
    assert silver_types[column] == expected_type


def test_silver_casts_coordinate_values(silver_db: duckdb.DuckDBPyConnection) -> None:
    assert silver_db.execute(
        "SELECT longitud, latitud FROM silver.unidades_economicas WHERE id = '9544041'"
    ).fetchone() == (-100.37872716, 20.60434275)


def test_silver_exposes_exactly_the_data_columns_plus_load_id(
    silver_db: duckdb.DuckDBPyConnection, data_columns: list[str]
) -> None:
    columns = [
        row[0] for row in silver_db.execute("DESCRIBE silver.unidades_economicas").fetchall()
    ]

    assert set(columns) == {*data_columns, "_dlt_load_id"}
    assert len(columns) == len(data_columns) + 1
    assert "_dlt_id" not in columns


def test_silver_sql_is_idempotent(
    silver_db: duckdb.DuckDBPyConnection,
    silver_sql: str,
    sample_records: list[dict[str, Any]],
) -> None:
    silver_db.execute(silver_sql)

    assert silver_db.execute(
        "SELECT count(*), count(DISTINCT id) FROM silver.unidades_economicas"
    ).fetchone() == (len(sample_records), len(sample_records))
