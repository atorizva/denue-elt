-- Gold: geographic dimension, one row per AGEB within an area geoestadística.
--
-- `area_geo` is the 9-digit INEGI key: 2 (entidad) + 3 (municipio) + 4
-- (localidad). The AGEB is only unique inside its area geoestadística, so the
-- dimension's grain and natural key are `(area_geo, ageb)`.

CREATE SCHEMA IF NOT EXISTS gold;

CREATE OR REPLACE TABLE gold.dim_ubicacion AS
SELECT
    area_geo,
    ageb,
    substr(area_geo, 1, 2) AS entidad_clave,
    substr(area_geo, 3, 3) AS municipio_clave,
    substr(area_geo, 6, 4) AS localidad_clave,
    any_value(ubicacion) AS ubicacion
FROM silver.unidades_economicas
GROUP BY area_geo, ageb;
