"""Tests for the ordered SQL transform runner."""

from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from denue_elt.transform.runner import (
    LAYER_ORDER,
    SqlExecutionError,
    discover_sql_files,
    run_sql_files,
)


@pytest.fixture
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect()
    yield connection
    connection.close()


def write_sql(root: Path, layer: str, name: str, sql: str) -> Path:
    """Write a SQL file under ``root/sql/<layer>`` and return its path."""
    path = root / "sql" / layer / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sql, encoding="utf-8")
    return path


def test_run_sql_files_builds_dependent_layers_in_order(
    con: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    silver = write_sql(
        tmp_path,
        "silver",
        "001_unidades.sql",
        "CREATE SCHEMA silver; CREATE TABLE silver.unidades_economicas AS SELECT 1 AS id;",
    )
    gold = write_sql(
        tmp_path,
        "gold",
        "001_fact.sql",
        "CREATE SCHEMA gold; "
        "CREATE TABLE gold.fact_unidades_economicas AS "
        "SELECT * FROM silver.unidades_economicas;",
    )
    mart = write_sql(
        tmp_path,
        "mart",
        "001_view.sql",
        "CREATE SCHEMA mart; "
        "CREATE VIEW mart.resumen AS "
        "SELECT count(*) AS unidades FROM gold.fact_unidades_economicas;",
    )

    assert run_sql_files(con, [silver, gold, mart]) == [silver, gold, mart]
    assert con.execute("SELECT * FROM mart.resumen").fetchone() == (1,)


def test_run_sql_files_stops_on_first_error_and_names_the_file(
    con: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    first = write_sql(
        tmp_path, "silver", "001_first.sql", "CREATE TABLE first_table AS SELECT 1 AS id;"
    )
    broken = write_sql(tmp_path, "gold", "002_broken.sql", "SELECT * FROM missing_table;")
    later = write_sql(
        tmp_path, "mart", "003_later.sql", "CREATE TABLE later_table AS SELECT 1 AS id;"
    )

    with pytest.raises(SqlExecutionError) as raised:
        run_sql_files(con, [first, broken, later])

    assert raised.value.path == broken
    assert "002_broken.sql" in str(raised.value)
    assert "missing_table" in str(raised.value)
    # Earlier work stands, but nothing after the failure ran.
    assert con.execute("SELECT count(*) FROM first_table").fetchone() == (1,)
    assert con.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'later_table'"
    ).fetchone() == (0,)


def test_discover_sql_files_orders_layers_silver_gold_mart(tmp_path: Path) -> None:
    # Written in reverse layer order on purpose.
    write_sql(tmp_path, "mart", "001_mart.sql", "SELECT 1;")
    write_sql(tmp_path, "gold", "002_gold.sql", "SELECT 1;")
    write_sql(tmp_path, "gold", "001_gold.sql", "SELECT 1;")
    write_sql(tmp_path, "silver", "001_silver.sql", "SELECT 1;")

    files = discover_sql_files(tmp_path / "sql")

    assert [path.relative_to(tmp_path / "sql").as_posix() for path in files] == [
        "silver/001_silver.sql",
        "gold/001_gold.sql",
        "gold/002_gold.sql",
        "mart/001_mart.sql",
    ]


def test_repository_sql_files_follow_layer_order(root_dir: Path) -> None:
    files = discover_sql_files(root_dir / "sql")

    layers = [path.parent.name for path in files]
    assert set(layers) == set(LAYER_ORDER)
    assert [LAYER_ORDER.index(layer) for layer in layers] == sorted(
        LAYER_ORDER.index(layer) for layer in layers
    )
