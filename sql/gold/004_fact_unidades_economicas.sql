-- Gold: economic-unit fact table, one row per establishment (`id`).
--
-- FKs: `clase_actividad_id` -> dim_actividad, `(area_geo, ageb)` ->
-- dim_ubicacion, `estrato` -> dim_estrato. The silver layer retains dlt's
-- load id as `_dlt_load_id`; the fact exposes it as `load_id` for lineage.

CREATE SCHEMA IF NOT EXISTS gold;

CREATE OR REPLACE TABLE gold.fact_unidades_economicas AS
SELECT
    id,
    clee,
    nombre,
    razon_social,
    clase_actividad_id,
    area_geo,
    ageb,
    estrato,
    latitud,
    longitud,
    cp AS codigo_postal,
    tipo_vialidad,
    calle,
    num_exterior,
    num_interior,
    colonia,
    tipo,
    telefono,
    correo_e,
    sitio_internet,
    fecha_alta,
    manzana,
    _dlt_load_id AS load_id
FROM silver.unidades_economicas;
