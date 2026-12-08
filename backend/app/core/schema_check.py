"""Verify live database schema (tables, columns, types, FKs, indexes) against SQLAlchemy ORM."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
import json
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import Enum as SQLEnum, JSON, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

import app.models  # noqa: F401
from app.core.database import Base, UTCDateTime, engine


@dataclass
class SchemaCheckReport:
    ok: bool
    dialect: str
    alembic_version: Optional[str] = None
    orm_table_count: int = 0
    db_business_table_count: int = 0
    orm_column_count: int = 0
    db_column_count: int = 0
    orm_fk_count: int = 0
    db_fk_count: int = 0
    errors: List[str] = field(default_factory=list)
    tables: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _normalize_ondelete(value: Optional[str]) -> str:
    upper = (value or "RESTRICT").strip().upper()
    if upper in {"NO ACTION", "RESTRICT", ""}:
        return "RESTRICT"
    return upper


def _inspect_schema_sync(sync_conn) -> SchemaCheckReport:
    inspector = inspect(sync_conn)
    dialect = sync_conn.dialect.name
    orm_tables = Base.metadata.tables

    all_db_tables = set(inspector.get_table_names())
    alembic_version: Optional[str] = None
    if "alembic_version" in all_db_tables:
        alembic_version = sync_conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()

    db_business_tables = all_db_tables - {"alembic_version"}
    expected_tables = set(orm_tables.keys())
    errors: List[str] = []

    missing_tables = sorted(expected_tables - db_business_tables)
    extra_tables = sorted(db_business_tables - expected_tables)
    if missing_tables:
        errors.append(f"Missing business tables: {missing_tables}")
    if extra_tables:
        errors.append(f"Unexpected extra tables: {extra_tables}")

    mysql_table_meta: Dict[str, Tuple[str, str]] = {}
    mysql_col_meta: Dict[Tuple[str, str], Dict[str, Any]] = {}
    mysql_fk_ondelete: Dict[Tuple[str, str], str] = {}
    if dialect == "mysql":
        rows = sync_conn.execute(
            text(
                "SELECT TABLE_NAME, ENGINE, TABLE_COLLATION "
                "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"
            )
        ).fetchall()
        for tname, eng, coll in rows:
            mysql_table_meta[tname] = (str(eng or ""), str(coll or ""))

        col_rows = sync_conn.execute(
            text(
                "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, DATETIME_PRECISION, IS_NULLABLE, COLUMN_DEFAULT "
                "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()"
            )
        ).fetchall()
        for tname, cname, dtype, ctype, dt_prec, is_null, col_def in col_rows:
            mysql_col_meta[(tname, cname)] = {
                "data_type": str(dtype or "").lower(),
                "column_type": str(ctype or ""),
                "datetime_precision": dt_prec,
                "is_nullable": str(is_null or "").upper() == "YES",
                "column_default": col_def,
            }

        fk_rows = sync_conn.execute(
            text(
                "SELECT rc.TABLE_NAME, rc.CONSTRAINT_NAME, rc.DELETE_RULE "
                "FROM information_schema.REFERENTIAL_CONSTRAINTS rc "
                "WHERE rc.CONSTRAINT_SCHEMA = DATABASE()"
            )
        ).fetchall()
        for tname, cname, del_rule in fk_rows:
            mysql_fk_ondelete[(tname, cname)] = _normalize_ondelete(del_rule)

    orm_col_total = sum(len(t.columns) for t in orm_tables.values())
    orm_fk_total = sum(len(t.foreign_keys) for t in orm_tables.values())
    db_col_total = 0
    db_fk_total = 0
    table_summaries: Dict[str, Dict[str, Any]] = {}

    for tname in sorted(expected_tables & db_business_tables):
        table = orm_tables[tname]

        if dialect == "mysql" and tname in mysql_table_meta:
            eng, coll = mysql_table_meta[tname]
            if eng.lower() != "innodb":
                errors.append(f"{tname}: expected InnoDB engine, got {eng}")
            if not coll.lower().startswith("utf8mb4"):
                errors.append(f"{tname}: expected utf8mb4 collation, got {coll}")

        db_cols = inspector.get_columns(tname)
        db_col_total += len(db_cols)
        db_col_map = {col["name"]: col for col in db_cols}
        orm_col_map = {col.name: col for col in table.columns}

        missing_cols = sorted(set(orm_col_map) - set(db_col_map))
        extra_cols = sorted(set(db_col_map) - set(orm_col_map))
        if missing_cols:
            errors.append(f"{tname}: missing columns {missing_cols}")
        if extra_cols:
            errors.append(f"{tname}: unexpected columns {extra_cols}")

        for cname in sorted(set(orm_col_map) & set(db_col_map)):
            orm_col = orm_col_map[cname]
            db_col = db_col_map[cname]
            if not orm_col.primary_key and bool(orm_col.nullable) != bool(db_col.get("nullable", True)):
                errors.append(
                    f"{tname}.{cname}: nullability mismatch (orm={orm_col.nullable}, db={db_col.get('nullable')})"
                )

            if dialect == "mysql" and (tname, cname) in mysql_col_meta:
                meta = mysql_col_meta[(tname, cname)]
                if isinstance(orm_col.type, UTCDateTime):
                    if meta["data_type"] != "datetime" or meta["datetime_precision"] != 6:
                        errors.append(
                            f"{tname}.{cname}: expected DATETIME(6), got {meta['column_type']}"
                        )
                elif isinstance(orm_col.type, SQLEnum):
                    if meta["data_type"] != "enum":
                        errors.append(f"{tname}.{cname}: expected ENUM, got {meta['column_type']}")
                    else:
                        expected_vals = list(orm_col.type.enums)
                        raw_inner = meta["column_type"][len("enum("):-1]
                        actual_vals = [v.strip().strip("'") for v in raw_inner.split(",")] if raw_inner else []
                        if actual_vals != expected_vals:
                            errors.append(
                                f"{tname}.{cname}: ENUM mismatch (orm={expected_vals}, db={actual_vals})"
                            )
                elif isinstance(orm_col.type, JSON):
                    if meta["data_type"] != "json":
                        errors.append(f"{tname}.{cname}: expected JSON, got {meta['column_type']}")

        db_fks = inspector.get_foreign_keys(tname)
        db_fk_total += len(db_fks)
        actual_fks: Set[Tuple[Tuple[str, ...], str, Tuple[str, ...], str]] = set()
        for fk in db_fks:
            on_del = _normalize_ondelete(
                mysql_fk_ondelete.get((tname, fk.get("name") or ""), (fk.get("options") or {}).get("ondelete"))
            )
            actual_fks.add(
                (
                    tuple(fk.get("constrained_columns") or ()),
                    fk.get("referred_table") or "",
                    tuple(fk.get("referred_columns") or ()),
                    on_del,
                )
            )
        expected_fks: Set[Tuple[Tuple[str, ...], str, Tuple[str, ...], str]] = set()
        for fk in table.foreign_keys:
            expected_fks.add(
                (
                    (fk.parent.name,),
                    fk.column.table.name,
                    (fk.column.name,),
                    _normalize_ondelete(fk.ondelete),
                )
            )
        missing_fks = expected_fks - actual_fks
        if missing_fks:
            errors.append(f"{tname}: missing/mismatched foreign keys {sorted(missing_fks)}")

        db_unique_cols: Set[Tuple[str, ...]] = {
            tuple(uq["column_names"]) for uq in inspector.get_unique_constraints(tname) if uq.get("column_names")
        }
        db_index_cols: Set[Tuple[str, ...]] = set(db_unique_cols)
        for idx in inspector.get_indexes(tname):
            cols = tuple(idx.get("column_names") or ())
            if cols:
                db_index_cols.add(cols)
                if idx.get("unique"):
                    db_unique_cols.add(cols)

        for constraint in table.constraints:
            cols = tuple(col.name for col in getattr(constraint, "columns", []))
            if cols and constraint.__class__.__name__ == "UniqueConstraint" and cols not in db_unique_cols:
                errors.append(f"{tname}: missing unique constraint on {cols}")

        for idx in table.indexes:
            cols = tuple(col.name for col in idx.columns)
            if cols and cols not in db_index_cols:
                errors.append(f"{tname}: missing index on {cols} ({idx.name})")
            if idx.unique and cols and cols not in db_unique_cols:
                errors.append(f"{tname}: expected unique index on {cols} ({idx.name})")

        table_summaries[tname] = {
            "columns": len(db_cols),
            "foreign_keys": len(db_fks),
            "indexes": len(inspector.get_indexes(tname)),
        }

    return SchemaCheckReport(
        ok=len(errors) == 0,
        dialect=dialect,
        alembic_version=alembic_version,
        orm_table_count=len(expected_tables),
        db_business_table_count=len(db_business_tables),
        orm_column_count=orm_col_total,
        db_column_count=db_col_total,
        orm_fk_count=orm_fk_total,
        db_fk_count=db_fk_total,
        errors=errors,
        tables=table_summaries,
    )


async def verify_schema_matches_orm(async_engine: AsyncEngine) -> SchemaCheckReport:
    """Inspect live DB schema and verify full alignment with SQLAlchemy ORM metadata."""
    async with async_engine.connect() as conn:
        return await conn.run_sync(_inspect_schema_sync)


async def _cli_main() -> int:
    try:
        report = await verify_schema_matches_orm(engine)
    finally:
        await engine.dispose()
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_cli_main()))
