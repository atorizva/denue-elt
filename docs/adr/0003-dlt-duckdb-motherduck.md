# ADR-0003: dlt para EL, DuckDB local → MotherDuck para el destino

**Status:** accepted

**Date:** 2026-11-27

## Context

Necesitamos extraer y cargar desde el API DENUE y transformar después. Las alternativas eran
herramientas de orquestación/ELT (Airbyte, Singer, Meltano), scripts ad-hoc con `requests`, o
procesamiento con pandas/polars. El destino objetivo es MotherDuck, pero la primera fase corre
100% en local.

## Decision

- **Extracción y carga (EL) con `dlt`**: fuente custom para DENUE (token en el path, paginación
  por `registro_inicial`/`registro_final`) con destino DuckDB.
- **Transformación (T) con DuckDB** vía SQL versionado: permite probar en local y, cuando
  MotherDuck esté disponible, apuntar el mismo SQL al warehouse sin reescribir (MotherDuck es
  DuckDB).
- **Destino**: DuckDB local (archivo) primero; MotherDuck después, vía el destino `duckdb` de
  `dlt` con el esquema `md:`.

## Consequences

- `dlt` aporta retries, paginación, metadatos `_dlt_*` (incluido `_dlt_load_id` para el dedupe)
  y el destino DuckDB sin código de carga propio.
- El lock-in es doble: `dlt` (EL) y el ecosistema DuckDB/MotherDuck (T + destino). Ambos son
  reversibles, pero cambiarlos implicaría reescribir las capas de extracción o transformación.
- La fase actual no requiere credenciales de MotherDuck; se configura cuando el usuario las
  comparta.
