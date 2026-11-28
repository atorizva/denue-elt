-- Gold: SCIAN activity dimension, one row per activity class (clase).
--
-- The DENUE source carries the full SCIAN hierarchy on every establishment
-- row, so the dimension is derived by collapsing that hierarchy to its
-- finest grain. The longer source names are shortened to the dimension's
-- conventional `*_id` names; `clase_actividad` keeps the human-readable
-- class name.

CREATE SCHEMA IF NOT EXISTS gold;

CREATE OR REPLACE TABLE gold.dim_actividad AS
SELECT
    clase_actividad_id,
    any_value(clase_actividad) AS clase_actividad,
    any_value(sector_actividad_id) AS sector_id,
    any_value(subsector_actividad_id) AS subsector_id,
    any_value(rama_actividad_id) AS rama_id,
    any_value(subrama_actividad_id) AS subrama_id
FROM silver.unidades_economicas
GROUP BY clase_actividad_id;
