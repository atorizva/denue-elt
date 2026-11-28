"""Tests for the gold star schema and the mart views built on top of it.

The fixture is a miniature silver layer: 11 establishments covering five SCIAN
classes, five AGEBs across four area geoestadísticas (including one outside
Querétaro, to exercise the geographic key parsing), and all seven size bands.
The SQL files are executed exactly as they run against the real database, so
these tests also assert that the gold/mart scripts stay self-contained and
idempotent.
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
SILVER_CSV = FIXTURES / "silver_unidades_economicas_sample.csv"
GOLD_SQL = sorted((ROOT / "sql" / "gold").glob("*.sql"))
MART_SQL = sorted((ROOT / "sql" / "mart").glob("*.sql"))


def build_gold_mart_db() -> duckdb.DuckDBPyConnection:
    """Load the silver fixture, then run every gold and mart SQL file."""
    con = duckdb.connect()
    con.execute("CREATE SCHEMA silver")
    con.execute(
        f"""
        CREATE TABLE silver.unidades_economicas AS
        SELECT * REPLACE (
            CAST(longitud AS DOUBLE) AS longitud,
            CAST(latitud AS DOUBLE) AS latitud
        )
        FROM read_csv('{SILVER_CSV.as_posix()}', header = true, all_varchar = true)
        """
    )
    for path in [*GOLD_SQL, *MART_SQL]:
        con.execute(path.read_text(encoding="utf-8"))
    return con


def test_gold_counts_and_grains() -> None:
    con = build_gold_mart_db()

    assert len(GOLD_SQL) == 4
    assert con.execute("SELECT count(*) FROM gold.dim_actividad").fetchone() == (5,)
    assert con.execute("SELECT count(*) FROM gold.dim_ubicacion").fetchone() == (5,)
    assert con.execute("SELECT count(*) FROM gold.dim_estrato").fetchone() == (7,)
    assert con.execute(
        "SELECT count(*), count(DISTINCT id) FROM gold.fact_unidades_economicas"
    ).fetchone() == (11, 11)
    assert con.execute(
        "SELECT count(*) FROM (SELECT clase_actividad_id FROM gold.dim_actividad "
        "GROUP BY 1 HAVING count(*) > 1)"
    ).fetchone() == (0,)
    assert con.execute(
        "SELECT count(*) FROM (SELECT area_geo, ageb FROM gold.dim_ubicacion "
        "GROUP BY 1, 2 HAVING count(*) > 1)"
    ).fetchone() == (0,)


def test_fact_foreign_keys_resolve_to_dimension_rows() -> None:
    con = build_gold_mart_db()

    assert con.execute(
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

    assert con.execute(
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


def test_star_join_returns_expected_counts_per_dimension() -> None:
    con = build_gold_mart_db()

    assert con.execute(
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

    assert con.execute(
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
    assert con.execute(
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
    assert con.execute(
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


def test_dim_ubicacion_parses_area_geo() -> None:
    con = build_gold_mart_db()

    assert con.execute(
        """
        SELECT entidad_clave, municipio_clave, localidad_clave, ubicacion
        FROM gold.dim_ubicacion
        WHERE area_geo = '220140001' AND ageb = '0286'
        """
    ).fetchone() == ("22", "014", "0001", "SANTIAGO DE QUERÉTARO,Querétaro,QUERÉTARO")
    assert con.execute(
        """
        SELECT entidad_clave, municipio_clave, localidad_clave
        FROM gold.dim_ubicacion
        WHERE area_geo = '090150001' AND ageb = '0001'
        """
    ).fetchone() == ("09", "015", "0001")


def test_mart_views_are_queryable_and_non_empty() -> None:
    con = build_gold_mart_db()

    assert len(MART_SQL) == 3
    assert con.execute("SELECT count(*) FROM mart.cobertura_geografica").fetchone() == (5,)
    assert con.execute(
        "SELECT sum(unidades_economicas) FROM mart.cobertura_geografica"
    ).fetchone() == (11,)
    assert con.execute("SELECT count(*) FROM mart.distribucion_actividad").fetchone() == (14,)
    assert con.execute("SELECT count(*) FROM mart.tamano_estrato").fetchone() == (7,)


def test_mart_cobertura_geografica_counts_units_per_ageb() -> None:
    con = build_gold_mart_db()

    assert con.execute(
        """
        SELECT entidad_clave, municipio_clave, localidad_clave, unidades_economicas
        FROM mart.cobertura_geografica
        WHERE area_geo = '220140001' AND ageb = '0286'
        """
    ).fetchone() == ("22", "014", "0001", 3)


def test_mart_distribucion_actividad_rolls_up_scian_levels() -> None:
    con = build_gold_mart_db()

    assert con.execute(
        """
        SELECT nivel, count(*), sum(unidades_economicas)
        FROM mart.distribucion_actividad
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchall() == [("clase", 5, 11), ("sector", 4, 11), ("subsector", 5, 11)]
    assert con.execute(
        """
        SELECT unidades_economicas
        FROM mart.distribucion_actividad
        WHERE nivel = 'sector' AND sector_id = '46'
        """
    ).fetchone() == (5,)
    assert con.execute(
        """
        SELECT clase_actividad, unidades_economicas
        FROM mart.distribucion_actividad
        WHERE nivel = 'clase' AND clase_actividad_id = '466312'
        """
    ).fetchone() == ("Comercio al por menor de plantas y flores naturales", 3)


def test_mart_tamano_estrato_is_ordered_by_size_band() -> None:
    con = build_gold_mart_db()

    assert con.execute(
        "SELECT estrato, orden, unidades_economicas FROM mart.tamano_estrato"
    ).fetchall() == [
        ("0 a 5 personas", 1, 4),
        ("6 a 10 personas", 2, 2),
        ("11 a 30 personas", 3, 1),
        ("31 a 50 personas", 4, 1),
        ("51 a 100 personas", 5, 1),
        ("101 a 250 personas", 6, 1),
        ("251 y más personas", 7, 1),
    ]


def test_gold_and_mart_sql_are_idempotent() -> None:
    con = build_gold_mart_db()
    queried = [
        "SELECT count(*) FROM gold.dim_actividad",
        "SELECT count(*) FROM gold.dim_ubicacion",
        "SELECT count(*) FROM gold.dim_estrato",
        "SELECT count(*) FROM gold.fact_unidades_economicas",
        "SELECT count(*) FROM mart.cobertura_geografica",
        "SELECT count(*) FROM mart.distribucion_actividad",
        "SELECT count(*) FROM mart.tamano_estrato",
    ]
    before = [con.execute(query).fetchone() for query in queried]

    for path in [*GOLD_SQL, *MART_SQL]:
        con.execute(path.read_text(encoding="utf-8"))

    assert [con.execute(query).fetchone() for query in queried] == before
