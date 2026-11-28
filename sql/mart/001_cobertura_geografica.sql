-- Mart: economic units per entidad / municipio / localidad / AGEB.
--
-- One row per (area_geo, ageb) with its parsed geographic keys and the number
-- of establishments located there.

CREATE SCHEMA IF NOT EXISTS mart;

CREATE OR REPLACE VIEW mart.cobertura_geografica AS
SELECT
    u.entidad_clave,
    u.municipio_clave,
    u.localidad_clave,
    u.ubicacion,
    u.area_geo,
    u.ageb,
    count(*) AS unidades_economicas
FROM gold.fact_unidades_economicas AS f
INNER JOIN gold.dim_ubicacion AS u
    ON f.area_geo = u.area_geo
    AND f.ageb = u.ageb
GROUP BY ALL
ORDER BY u.entidad_clave, u.municipio_clave, u.localidad_clave, u.area_geo, u.ageb;
