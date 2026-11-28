-- Gold: establishment-size dimension, one row per DENUE `estrato` band.
--
-- `estrato` is the source's free-text size band ("0 a 5 personas", ...).
-- `orden` materializes the band's natural order (1 = smallest) so consumers
-- can sort without parsing the label.

CREATE SCHEMA IF NOT EXISTS gold;

CREATE OR REPLACE TABLE gold.dim_estrato AS
WITH estratos AS (
    SELECT DISTINCT estrato
    FROM silver.unidades_economicas
)
SELECT
    estrato,
    CASE estrato
        WHEN '0 a 5 personas' THEN 1
        WHEN '6 a 10 personas' THEN 2
        WHEN '11 a 30 personas' THEN 3
        WHEN '31 a 50 personas' THEN 4
        WHEN '51 a 100 personas' THEN 5
        WHEN '101 a 250 personas' THEN 6
        WHEN '251 y más personas' THEN 7
    END AS orden
FROM estratos;
