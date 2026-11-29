"""Tests for the gold star schema and the mart views built on top of it.

The fixture is a miniature silver layer: 11 establishments covering five SCIAN
classes, five AGEBs across four area geoestadísticas (including one outside
Querétaro, to exercise the geographic key parsing), and all seven size bands.
The SQL files are executed exactly as they run against the real database, so
these tests also assert that the gold/mart scripts stay self-contained and
idempotent.
"""

from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

ESTRATO_ROWS = [
    ("0 a 5 personas", 1, 4),
    ("6 a 10 personas", 2, 2),
    ("11 a 30 personas", 3, 1),
    ("31 a 50 personas", 4, 1),
    ("51 a 100 personas", 5, 1),
    ("101 a 250 personas", 6, 1),
    ("251 y más personas", 7, 1),
]


@pytest.fixture(scope="session")
def gold_sql_paths(root_dir: Path) -> list[Path]:
    return sorted((root_dir / "sql" / "gold").glob("*.sql"))


@pytest.fixture(scope="session")
def mart_sql_paths(root_dir: Path) -> list[Path]:
    return sorted((root_dir / "sql" / "mart").glob("*.sql"))


@pytest.fixture(scope="session")
def gold_mart_sql(gold_sql_paths: list[Path], mart_sql_paths: list[Path]) -> list[str]:
    return [path.read_text(encoding="utf-8") for path in [*gold_sql_paths, *mart_sql_paths]]


@pytest.fixture
def gold_mart_db(
    fixtures_dir: Path, gold_mart_sql: list[str]
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Load the silver fixture, then run every gold and mart SQL file."""
    silver_csv = fixtures_dir / "silver_unidades_economicas_sample.csv"
    con = duckdb.connect()
    con.execute("CREATE SCHEMA silver")
    con.execute(
        f"""
        CREATE TABLE silver.unidades_economicas AS
        SELECT * REPLACE (
            CAST(longitud AS DOUBLE) AS longitud,
            CAST(latitud AS DOUBLE) AS latitud
        )
        FROM read_csv('{silver_csv.as_posix()}', header = true, all_varchar = true)
        """
    )
    for sql in gold_mart_sql:
        con.execute(sql)
    yield con
    con.close()


def test_sql_files_are_discovered(gold_sql_paths: list[Path], mart_sql_paths: list[Path]) -> None:
    assert len(gold_sql_paths) == 4
    assert len(mart_sql_paths) == 3


def test_gold_counts_and_grains(gold_mart_db: duckdb.DuckDBPyConnection) -> None:
    assert gold_mart_db.execute("SELECT count(*) FROM gold.dim_actividad").fetchone() == (5,)
    assert gold_mart_db.execute("SELECT count(*) FROM gold.dim_ubicacion").fetchone() == (5,)
    assert gold_mart_db.execute("SELECT count(*) FROM gold.dim_estrato").fetchone() == (7,)
    assert gold_mart_db.execute(
        "SELECT count(*), count(DISTINCT id) FROM gold.fact_unidades_economicas"
    ).fetchone() == (11, 11)
    assert gold_mart_db.execute(
        "SELECT count(*) FROM (SELECT clase_actividad_id FROM gold.dim_actividad "
        "GROUP BY 1 HAVING count(*) > 1)"
    ).fetchone() == (0,)
    assert gold_mart_db.execute(
        "SELECT count(*) FROM (SELECT area_geo, ageb FROM gold.dim_ubicacion "
        "GROUP BY 1, 2 HAVING count(*) > 1)"
    ).fetchone() == (0,)


def test_fact_foreign_keys_resolve_to_dimension_rows(
    gold_mart_db: duckdb.DuckDBPyConnection,
) -> None:
    assert gold_mart_db.execute(
        """
        SELECT
            count(*) FILTER (
                WHERE clase_actividad_id IS NULL
                   OR area_geo IS NULL
                   OR ageb IS NULL
                   OR estrato IS NULL
            ),
            count(*)
        FROM gold.fact_unidades_economicas
        """
    ).fetchone() == (0, 11)

    assert gold_mart_db.execute(
        """
        SELECT count(*)
        FROM gold.fact_unidades_economicas AS f
        LEFT JOIN gold.dim_actividad AS a
            ON f.clase_actividad_id = a.clase_actividad_id
        LEFT JOIN gold.dim_ubicacion AS u
            ON f.area_geo = u.area_geo
            AND f.ageb = u.ageb
        LEFT JOIN gold.dim_estrato AS e
            ON f.estrato = e.estrato
        WHERE a.clase_actividad_id IS NULL
           OR u.area_geo IS NULL
           OR e.estrato IS NULL
        """
    ).fetchone() == (0,)


def test_star_join_returns_expected_counts_per_dimension(
    gold_mart_db: duckdb.DuckDBPyConnection,
) -> None:
    assert gold_mart_db.execute(
        """
        SELECT count(*), count(DISTINCT f.id)
        FROM gold.fact_unidades_economicas AS f
        INNER JOIN gold.dim_actividad AS a
            ON f.clase_actividad_id = a.clase_actividad_id
        INNER JOIN gold.dim_ubicacion AS u
            ON f.area_geo = u.area_geo
            AND f.ageb = u.ageb
        INNER JOIN gold.dim_estrato AS e
            ON f.estrato = e.estrato
        """
    ).fetchone() == (11, 11)

    assert gold_mart_db.execute(
        """
        SELECT a.clase_actividad_id, count(*)
        FROM gold.fact_unidades_economicas AS f
        INNER JOIN gold.dim_actividad AS a
            ON f.clase_actividad_id = a.clase_actividad_id
        GROUP BY 1
        ORDER BY 2 DESC, 1
        """
    ).fetchall() == [
        ("466312", 3),
        ("722515", 3),
        ("236111", 2),
        ("461110", 2),
        ("522110", 1),
    ]
    assert gold_mart_db.execute(
        """
        SELECT u.area_geo, u.ageb, count(*)
        FROM gold.fact_unidades_economicas AS f
        INNER JOIN gold.dim_ubicacion AS u
            ON f.area_geo = u.area_geo
            AND f.ageb = u.ageb
        GROUP BY 1, 2
        ORDER BY 3 DESC, 1, 2
        """
    ).fetchall() == [
        ("220060001", "002A", 3),
        ("220140001", "0286", 3),
        ("220010001", "0095", 2),
        ("220160001", "037A", 2),
        ("090150001", "0001", 1),
    ]
    assert gold_mart_db.execute(
        """
        SELECT e.estrato, count(*)
        FROM gold.fact_unidades_economicas AS f
        INNER JOIN gold.dim_estrato AS e
            ON f.estrato = e.estrato
        GROUP BY e.estrato, e.orden
        ORDER BY e.orden
        """
    ).fetchall() == [
        ("0 a 5 personas", 4),
        ("6 a 10 personas", 2),
        ("11 a 30 personas", 1),
        ("31 a 50 personas", 1),
        ("51 a 100 personas", 1),
        ("101 a 250 personas", 1),
        ("251 y más personas", 1),
    ]


@pytest.mark.parametrize(
    ("area_geo", "ageb", "expected"),
    [
        ("220140001", "0286", ("22", "014", "0001")),
        ("090150001", "0001", ("09", "015", "0001")),
    ],
)
def test_dim_ubicacion_parses_area_geo(
    gold_mart_db: duckdb.DuckDBPyConnection,
    area_geo: str,
    ageb: str,
    expected: tuple[str, str, str],
) -> None:
    assert (
        gold_mart_db.execute(
            """
        SELECT entidad_clave, municipio_clave, localidad_clave
        FROM gold.dim_ubicacion
        WHERE area_geo = ? AND ageb = ?
        """,
            [area_geo, ageb],
        ).fetchone()
        == expected
    )


def test_dim_ubicacion_keeps_location_name(
    gold_mart_db: duckdb.DuckDBPyConnection,
) -> None:
    assert gold_mart_db.execute(
        """
        SELECT ubicacion
        FROM gold.dim_ubicacion
        WHERE area_geo = '220140001' AND ageb = '0286'
        """
    ).fetchone() == ("SANTIAGO DE QUERÉTARO,Querétaro,QUERÉTARO",)


@pytest.mark.parametrize(
    ("view", "expected_count"),
    [
        ("mart.cobertura_geografica", 5),
        ("mart.distribucion_actividad", 14),
        ("mart.tamano_estrato", 7),
    ],
)
def test_mart_views_are_queryable_and_non_empty(
    gold_mart_db: duckdb.DuckDBPyConnection, view: str, expected_count: int
) -> None:
    assert gold_mart_db.execute(f"SELECT count(*) FROM {view}").fetchone() == (expected_count,)


def test_mart_cobertura_geografica_sums_to_fact(
    gold_mart_db: duckdb.DuckDBPyConnection,
) -> None:
    assert gold_mart_db.execute(
        "SELECT sum(unidades_economicas) FROM mart.cobertura_geografica"
    ).fetchone() == (11,)


def test_mart_cobertura_geografica_counts_units_per_ageb(
    gold_mart_db: duckdb.DuckDBPyConnection,
) -> None:
    assert gold_mart_db.execute(
        """
        SELECT entidad_clave, municipio_clave, localidad_clave, unidades_economicas
        FROM mart.cobertura_geografica
        WHERE area_geo = '220140001' AND ageb = '0286'
        """
    ).fetchone() == ("22", "014", "0001", 3)


def test_mart_distribucion_actividad_rolls_up_scian_levels(
    gold_mart_db: duckdb.DuckDBPyConnection,
) -> None:
    assert gold_mart_db.execute(
        """
        SELECT nivel, count(*), sum(unidades_economicas)
        FROM mart.distribucion_actividad
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchall() == [("clase", 5, 11), ("sector", 4, 11), ("subsector", 5, 11)]
    assert gold_mart_db.execute(
        """
        SELECT unidades_economicas
        FROM mart.distribucion_actividad
        WHERE nivel = 'sector' AND sector_id = '46'
        """
    ).fetchone() == (5,)
    assert gold_mart_db.execute(
        """
        SELECT clase_actividad, unidades_economicas
        FROM mart.distribucion_actividad
        WHERE nivel = 'clase' AND clase_actividad_id = '466312'
        """
    ).fetchone() == ("Comercio al por menor de plantas y flores naturales", 3)


@pytest.mark.parametrize(("position", "expected"), list(enumerate(ESTRATO_ROWS)))
def test_mart_tamano_estrato_is_ordered_by_size_band(
    gold_mart_db: duckdb.DuckDBPyConnection,
    position: int,
    expected: tuple[str, int, int],
) -> None:
    rows = gold_mart_db.execute(
        "SELECT estrato, orden, unidades_economicas FROM mart.tamano_estrato"
    ).fetchall()

    assert len(rows) == len(ESTRATO_ROWS)
    assert rows[position] == expected


def test_gold_and_mart_sql_are_idempotent(
    gold_mart_db: duckdb.DuckDBPyConnection, gold_mart_sql: list[str]
) -> None:
    queried = [
        "SELECT count(*) FROM gold.dim_actividad",
        "SELECT count(*) FROM gold.dim_ubicacion",
        "SELECT count(*) FROM gold.dim_estrato",
        "SELECT count(*) FROM gold.fact_unidades_economicas",
        "SELECT count(*) FROM mart.cobertura_geografica",
        "SELECT count(*) FROM mart.distribucion_actividad",
        "SELECT count(*) FROM mart.tamano_estrato",
    ]
    before = [gold_mart_db.execute(query).fetchone() for query in queried]

    for sql in gold_mart_sql:
        gold_mart_db.execute(sql)

    assert [gold_mart_db.execute(query).fetchone() for query in queried] == before
