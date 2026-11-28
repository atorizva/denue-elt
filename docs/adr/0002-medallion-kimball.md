# ADR-0002: Arquitectura medallion + modelo dimensional Kimball

**Status:** accepted

**Date:** 2026-11-27

## Context

El pipeline tiene una única fuente (el API DENUE) y un único consumidor (análisis exploratorio:
cobertura geográfica, distribución por actividad SCIAN, tamaño por estrato). La alternativa
obvia era un flujo plano `raw → staging → vistas`, con el mínimo de capas para un caso tan
simple.

El usuario pidió explícitamente separar en **bronze → silver → gold → mart**, con un modelo
dimensional Kimball en la capa gold.

## Decision

Adoptamos una arquitectura medallion con modelado dimensional Kimball:

- **Bronze**: JSON crudo del API, append-only (historial completo por corrida).
- **Silver**: tabla canónica `unidades_economicas`, limpia, tipada y deduplicada por `load_id`.
- **Gold**: star schema — `fact_unidades_economicas` con `dim_actividad` (SCIAN),
  `dim_ubicacion` (jerarquía geográfica hasta AGEB) y `dim_estrato`.
- **Mart**: vistas de consumo sobre gold (cobertura, actividad, tamaño).

La transformación es SQL versionado plano (sin dbt), ejecutado con DuckDB, para que el paso de
DuckDB local a MotherDuck sea trivial.

## Consequences

- Más capas que lo estrictamente necesario para una fuente, a cambio de un modelo de consumo
  estable y separable de la forma cruda del API.
- Los cambios de esquema del API quedan contenidos en bronze/silver; gold y mart no cambian.
- El dedupe por `load_id` habilita el full refresh sin perder historia (append-only en bronze).
- No hay una dimensión de tiempo (`dim_tiempo`) en esta fase; se añadirá si un mart lo requiere.
