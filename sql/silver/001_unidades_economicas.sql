-- Silver: canonical, typed, deduplicated DENUE economic units.
--
-- Bronze (bronze.denue) is the append-only dlt landing table. dlt has already
-- normalized the API's mixed-case field names to snake_case, so this transform
-- only needs to:
--   * cast the string coordinates Longitud/Latitud to DOUBLE,
--   * keep the latest row per establishment `id` (full refresh -> current
--     state), ordered by dlt load id and tie-broken deterministically by
--     dlt's unique row id,
--   * drop dlt's `_dlt_id` while retaining `_dlt_load_id` for lineage.
--
-- Codes and identifiers intentionally stay VARCHAR: `cp` and `ageb` carry
-- meaningful leading zeros/letters, and `id`/`clee` are opaque identifiers.

CREATE SCHEMA IF NOT EXISTS silver;

CREATE OR REPLACE TABLE silver.unidades_economicas AS
WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY id
            ORDER BY TRY_CAST(_dlt_load_id AS DOUBLE) DESC NULLS LAST, _dlt_id DESC
        ) AS _row_number
    FROM bronze.denue
)
SELECT
    clee,
    id,
    nombre,
    razon_social,
    clase_actividad,
    estrato,
    tipo_vialidad,
    calle,
    num_exterior,
    num_interior,
    colonia,
    cp,
    ubicacion,
    telefono,
    correo_e,
    sitio_internet,
    tipo,
    CAST(longitud AS DOUBLE) AS longitud,
    CAST(latitud AS DOUBLE) AS latitud,
    tipo_corredor_industrial,
    nom_corredor_industrial,
    numero_local,
    ageb,
    manzana,
    clase_actividad_id,
    edificio_piso,
    sector_actividad_id,
    subsector_actividad_id,
    rama_actividad_id,
    subrama_actividad_id,
    edificio,
    tipo_asentamiento,
    fecha_alta,
    area_geo,
    _dlt_load_id
FROM ranked
WHERE _row_number = 1;
