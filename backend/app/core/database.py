from collections.abc import Generator
import logging
import sqlalchemy as sa
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _resolve_sqlite_default_sql(col: sa.Column) -> str | None:
    """Derive a safe SQLite DEFAULT literal for adding a missing column."""
    if col.server_default is not None:
        arg = col.server_default.arg
        raw = str(arg.text) if hasattr(arg, "text") else str(arg)
        stripped = raw.strip()
        lowered = stripped.lower()
        if lowered == "true":
            return "1"
        if lowered == "false":
            return "0"
        if stripped:
            if isinstance(col.type, (sa.String, sa.Text)) and not (
                stripped.startswith("'") and stripped.endswith("'")
            ):
                return "'" + stripped.replace("'", "''") + "'"
            return stripped

    if col.default is not None and getattr(col.default, "is_scalar", False):
        val = col.default.arg
        if isinstance(val, bool):
            return "1" if val else "0"
        if isinstance(val, (int, float)):
            return str(val)
        if isinstance(val, str):
            return "'" + val.replace("'", "''") + "'"

    if not col.nullable:
        if isinstance(col.type, sa.Boolean):
            return "0"
        if isinstance(col.type, sa.Integer):
            return "0"
        if isinstance(col.type, (sa.Float, sa.Numeric)):
            return "0.0"
        if isinstance(col.type, sa.DateTime):
            return "'1970-01-01 00:00:00'"
        if isinstance(col.type, (sa.String, sa.Text)):
            return "''"

    return None


def ensure_orm_schema_columns(target_engine: Engine | None = None) -> list[str]:
    """Add any ORM-defined columns or non-unique indexes missing from existing SQLite tables."""
    eng = target_engine or engine
    if eng.dialect.name != "sqlite":
        return []

    added: list[str] = []
    inspector = sa.inspect(eng)
    existing_tables = set(inspector.get_table_names())

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue

        existing_cols = {c["name"] for c in inspector.get_columns(table.name)}
        tbl_quoted = _quote_ident(table.name)

        for col in table.columns:
            if col.name in existing_cols:
                continue

            col_type_sql = col.type.compile(dialect=eng.dialect)
            default_sql = _resolve_sqlite_default_sql(col)
            col_quoted = _quote_ident(col.name)

            if not col.nullable and default_sql is not None:
                sql = f"ALTER TABLE {tbl_quoted} ADD COLUMN {col_quoted} {col_type_sql} NOT NULL DEFAULT {default_sql}"
            elif default_sql is not None:
                sql = f"ALTER TABLE {tbl_quoted} ADD COLUMN {col_quoted} {col_type_sql} DEFAULT {default_sql}"
            else:
                sql = f"ALTER TABLE {tbl_quoted} ADD COLUMN {col_quoted} {col_type_sql}"

            with eng.begin() as conn:
                conn.execute(sa.text(sql))

            added.append(f"{table.name}.{col.name}")
            logger.info("Auto-added missing SQLite column %s.%s", table.name, col.name)

        existing_indexes = {
            idx["name"] for idx in inspector.get_indexes(table.name) if idx.get("name")
        }
        for idx in table.indexes:
            if idx.unique or not idx.name or idx.name in existing_indexes:
                continue
            cols_quoted = ", ".join(_quote_ident(c.name) for c in idx.columns)
            if not cols_quoted:
                continue
            idx_sql = f"CREATE INDEX IF NOT EXISTS {_quote_ident(idx.name)} ON {tbl_quoted} ({cols_quoted})"
            try:
                with eng.begin() as conn:
                    conn.execute(sa.text(idx_sql))
            except Exception as exc:
                logger.warning("Failed to create missing index %s on %s: %s", idx.name, table.name, exc)

    return added


def _build_engine() -> Engine:
    settings = get_settings()
    db_url = settings.resolved_database_url
    is_sqlite = db_url.startswith("sqlite")
    connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
    engine_kwargs: dict = {"connect_args": connect_args, "future": True}
    if is_sqlite and ":memory:" not in db_url:
        engine_kwargs["pool_size"] = 16
        engine_kwargs["max_overflow"] = 24
    eng = create_engine(db_url, **engine_kwargs)

    if db_url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=30000;")
            cursor.close()

    return eng


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    ensure_orm_schema_columns(engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
