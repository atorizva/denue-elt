"""Run the versioned SQL transforms in medallion order against DuckDB.

The SQL lives in ``sql/silver``, ``sql/gold``, and ``sql/mart``; each layer
depends on the one before it, so files must run silver -> gold -> mart rather
than in plain filesystem order (``gold`` sorts before ``mart`` before
``silver``). ``run_sql_files`` is the connection-agnostic core: callers supply
an open DuckDB connection and an ordered list of files, which keeps the
execution path testable against an in-memory database.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path

import duckdb

from denue_elt.config import DEFAULT_DB_PATH

DEFAULT_SQL_DIR = Path("sql")
LAYER_ORDER = ("silver", "gold", "mart")


class SqlExecutionError(RuntimeError):
    """A SQL file failed; carries the offending path and the driver error."""

    def __init__(self, path: Path, error: Exception) -> None:
        super().__init__(f"{path}: {error}")
        self.path = path
        self.error = error


def discover_sql_files(sql_dir: str | Path = DEFAULT_SQL_DIR) -> list[Path]:
    """Return the SQL files under ``sql_dir`` in execution order.

    Layers run in :data:`LAYER_ORDER`, and files within a layer run sorted by
    filename. Unknown directories are ignored.
    """
    base = Path(sql_dir)
    return [path for layer in LAYER_ORDER for path in sorted((base / layer).glob("*.sql"))]


def run_sql_files(
    con: duckdb.DuckDBPyConnection,
    files: Iterable[str | Path],
) -> list[Path]:
    """Execute ``files`` in order on ``con``, returning the files that ran.

    Execution stops at the first failure and raises :class:`SqlExecutionError`
    naming the failing file, so no later layer runs on a broken one.
    """
    executed: list[Path] = []
    for file in files:
        path = Path(file)
        try:
            con.execute(path.read_text(encoding="utf-8"))
        except duckdb.Error as error:
            raise SqlExecutionError(path, error) from error
        executed.append(path)
    return executed


def main(argv: list[str] | None = None) -> int:
    """CLI entry point used by ``just transform``."""
    parser = argparse.ArgumentParser(
        description="Transform DENUE bronze data into silver, gold, and mart with DuckDB."
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"DuckDB file to transform (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--sql-dir",
        type=Path,
        default=DEFAULT_SQL_DIR,
        help=f"Root directory holding the layer subdirectories (default: {DEFAULT_SQL_DIR})",
    )
    args = parser.parse_args(argv)

    files = discover_sql_files(args.sql_dir)
    if not files:
        print(f"error: no SQL files found under {args.sql_dir}", file=sys.stderr)
        return 1

    db_path = Path(args.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        for path in run_sql_files(con, files):
            print(f"applied {path}")
    except SqlExecutionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
