# DENUE ELT

Pipeline ELT que extrae el Directorio Estadístico Nacional de Unidades Económicas (DENUE) de
INEGI, lo carga a DuckDB (local, luego MotherDuck) y lo transforma en un modelo dimensional
Kimball para análisis exploratorio.

## Dominio DENUE

**DENUE**:
Directorio Estadístico Nacional de Unidades Económicas, el catálogo de INEGI con más de 6
millones de unidades económicas de México.
_Avoid_: directorio, censo

**Unidad económica**:
Un establecimiento individual registrado en DENUE; el grano del dato que extraemos. El API de
INEGI lo llama "establecimiento".
_Avoid_: establecimiento, negocio, registro, comercio

**CLEE**:
Clave de Localización de Establecimiento Económico, clave única de 18 caracteres de una unidad
económica en DENUE.
_Avoid_: clave, id

**SCIAN**:
Sistema de Clasificación Industrial de América del Norte; clasifica la actividad económica de
cada unidad en una jerarquía sector → subsector → rama → subrama → clase.
_Avoid_: giro, actividad (a secas)

**Clase de actividad**:
El nivel más granular de SCIAN (6 dígitos). En el API viene como `CLASE_ACTIVIDAD_ID` (código)
y `Clase_actividad` (nombre).
_Avoid_: actividad económica, giro

**Estrato**:
Rango de personal ocupado de una unidad económica ("0 a 5 personas", …, "251 y más personas").
_Avoid_: tamaño (a secas), empleados

**Entidad federativa**:
Primer nivel geográfico de México (32 estados). Clave de 2 dígitos; Querétaro es `22`.
_Avoid_: estado

**Municipio / Localidad**:
Segundo y tercer nivel geográfico. Con la entidad forman la clave de 9 dígitos del **área
geoestadística** (`AreaGeo`).

**Área geoestadística (AreaGeo)**:
Clave de 9 dígitos que codifica entidad (2) + municipio (3) + localidad (4).
_Avoid_: área geográfica, geo

**AGEB**:
Área Geoestadística Básica, subdivisión de la localidad (4 caracteres, puede incluir letra).
**Manzana**: subdivisión de la AGEB (3 dígitos).

## Arquitectura de datos

**Extracción (Extract)**:
Fase que lee los registros del API DENUE con `dlt`.

**Carga (Load)**:
Fase que escribe los registros extraídos a DuckDB con `dlt`. Cada corrida completa es una
**carga**, identificada por un `load_id` (`_dlt_load_id`).

**Transformación (Transform)**:
Fase que convierte bronze en silver, gold y mart con SQL versionado (DuckDB), sin dbt.

**Full refresh**:
Estrategia de sincronización: cada corrida re-extrae todo el subconjunto y **añade** (append)
los registros; el estado vigente se obtiene deduplicando por `load_id`.
_Avoid_: upsert, incremental

**Bronze**:
Capa raw: el JSON del API tal cual, cargado append-only con su historial completo.
_Avoid_: raw, landing, staging

**Silver**:
Capa canónica: tabla `unidades_economicas` limpia, tipada y deduplicada (estado actual).
_Avoid_: staging, curated (a secas)

**Gold**:
Capa dimensional Kimball: star schema con `fact_unidades_economicas` y sus dimensiones.
_Avoid_: presentación, analítica

**Mart**:
Vistas de consumo construidas sobre gold (cobertura geográfica, actividad SCIAN, tamaño por
estrato).
_Avoid_: reporte, dashboard

**Hecho (fact)**:
Tabla central del star schema: el grano observable (una unidad económica) y sus medidas.

**Dimensión (dim)**:
Tabla que describe un atributo de análisis del hecho (actividad, ubicación, estrato).

## Flujo de trabajo del repo

**Planner**:
Agente primario que refina el plan y solo edita archivos de agentes/docs/config.

**Worker**:
Subagente que implementa cambios en un worktree/rama y no edita archivos raíz de agentes/docs.

**Sandbox**:
Docker Sandbox (SBX) que ejecuta la imagen del agente OpenCode en modo `--clone`.

**Quality gate**:
`ruff check` + `ruff format --check` + `ty check` + `pytest`, ejecutado con `just check`.
