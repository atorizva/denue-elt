-- Mart: economic units per activity, at three SCIAN rollup levels.
--
-- Long format: `nivel` is 'sector', 'subsector', or 'clase'. The identifier
-- columns that do not apply to a level are NULL, so consumers can filter one
-- `nivel` at a time. Every level sums back to the same fact-row count.

CREATE SCHEMA IF NOT EXISTS mart;

CREATE OR REPLACE VIEW mart.distribucion_actividad AS
WITH por_clase AS (
    SELECT
        a.sector_id,
        a.subsector_id,
        a.clase_actividad_id,
        a.clase_actividad,
        count(*) AS unidades_economicas
    FROM gold.fact_unidades_economicas AS f
    INNER JOIN gold.dim_actividad AS a
        ON f.clase_actividad_id = a.clase_actividad_id
    GROUP BY ALL
)
SELECT
    'sector' AS nivel,
    sector_id,
    NULL::VARCHAR AS subsector_id,
    NULL::VARCHAR AS clase_actividad_id,
    NULL::VARCHAR AS clase_actividad,
    sum(unidades_economicas) AS unidades_economicas
FROM por_clase
GROUP BY sector_id
UNION ALL
SELECT
    'subsector' AS nivel,
    sector_id,
    subsector_id,
    NULL::VARCHAR AS clase_actividad_id,
    NULL::VARCHAR AS clase_actividad,
    sum(unidades_economicas) AS unidades_economicas
FROM por_clase
GROUP BY sector_id, subsector_id
UNION ALL
SELECT
    'clase' AS nivel,
    sector_id,
    subsector_id,
    clase_actividad_id,
    clase_actividad,
    unidades_economicas
FROM por_clase
ORDER BY nivel, sector_id, subsector_id, clase_actividad_id;
