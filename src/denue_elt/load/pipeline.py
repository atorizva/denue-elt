"""dlt pipeline that appends raw DENUE records to a local DuckDB bronze layer."""

from __future__ import annotations

import argparse
from pathlib import Path

import dlt
from dlt.pipeline import LoadInfo
from requests import Session

from denue_elt.extract.source import PAGE_SIZE, denue_source

PIPELINE_NAME = "denue"
DATASET_NAME = "bronze"
DEFAULT_DB_PATH = Path("data") / "denue.duckdb"


def create_pipeline(db_path: str | Path = DEFAULT_DB_PATH) -> dlt.Pipeline:
    """Create the DENUE pipeline writing to ``db_path`` under the bronze schema."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return dlt.pipeline(
        pipeline_name=PIPELINE_NAME,
        destination=dlt.destinations.duckdb(credentials=str(path)),
        dataset_name=DATASET_NAME,
        progress="log",
    )


def run_extract(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    session: Session | None = None,
    page_size: int = PAGE_SIZE,
) -> LoadInfo:
    """Run the append-only bronze load and return dlt's load info.

    ``session`` is injectable so tests can drive pagination without live
    network access.
    """
    pipeline = create_pipeline(db_path)
    resource = denue_source(session=session, page_size=page_size)
    return pipeline.run(resource)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point used by ``just extract``."""
    parser = argparse.ArgumentParser(description="Extract DENUE Querétaro data into DuckDB bronze.")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"DuckDB file to write (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=PAGE_SIZE,
        help=f"Records requested per API call (default/max: {PAGE_SIZE})",
    )
    args = parser.parse_args(argv)

    load_info = run_extract(db_path=args.db_path, page_size=args.page_size)
    print(load_info)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
