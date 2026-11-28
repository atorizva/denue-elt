-- Mart: economic units per establishment-size band, ordered smallest first.

CREATE SCHEMA IF NOT EXISTS mart;

CREATE OR REPLACE VIEW mart.tamano_estrato AS
SELECT
    e.estrato,
    e.orden,
    count(*) AS unidades_economicas
FROM gold.fact_unidades_economicas AS f
INNER JOIN gold.dim_estrato AS e
    ON f.estrato = e.estrato
GROUP BY e.estrato, e.orden
ORDER BY e.orden;
