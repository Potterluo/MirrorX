"""Database setup: SQLite (default) and PostgreSQL via SQLAlchemy + psycopg 3.

SQLite remains the zero-config default at ``DB_PATH``. Set ``DATABASE_URL`` to
a PostgreSQL URL (``postgresql://...`` is normalized to the psycopg 3 driver)
to run on PostgreSQL. A fresh PostgreSQL database is bootstrapped with the
native PostgreSQL DDL in ``app/sql/postgresql_schema.sql`` and then stamped at
Alembic head; subsequent schema changes use Alembic migrations.
"""

import logging
import os
from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

_POSTGRES_SCHEMA = Path(__file__).resolve().parent / "sql" / "postgresql_schema.sql"

_NETWORK_FILESYSTEMS = {
    "nfs",
    "nfs4",
    "cifs",
    "smb3",
    "smbfs",
    "ceph",
    "cephfs",
    "fuse.ceph",
    "glusterfs",
    "9p",
    "afp",
}


def _unescape_mount_field(value: str) -> str:
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def filesystem_for_path(path: str, mounts_text: str | None = None) -> str:
    """Return the mounted filesystem type for *path* (best effort).

    Reads ``/proc/mounts`` on Linux and picks the longest matching mount point.
    Returns an empty string on platforms without procfs or when the path is not
    covered by a mount table.
    """
    if mounts_text is None:
        try:
            with open("/proc/mounts", encoding="utf-8", errors="replace") as handle:
                mounts_text = handle.read()
        except OSError:
            return ""
    if os.name == "nt" and mounts_text is not None:
        # Allow deterministic procfs parsing unit tests on Windows using POSIX paths.
        absolute = os.path.normpath(path).replace("\\", "/")
    else:
        absolute = os.path.abspath(path)
    best_mount = ""
    best_type = ""
    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        mount = _unescape_mount_field(parts[1])
        if not mount:
            continue
        prefix = mount.rstrip("/")
        if absolute == mount or absolute == prefix or absolute.startswith(prefix + "/"):
            if len(mount) > len(best_mount):
                best_mount = mount
                best_type = parts[2].lower()
    return best_type


def normalize_database_url(raw: str) -> str:
    """Normalize a database URL.

    PostgreSQL URLs without an explicit driver are mapped to psycopg 3 so both
    ``postgres://...`` and ``postgresql://...`` work out of the box. Explicit
    ``postgresql+psycopg://`` URLs are preserved unchanged.
    """
    value = (raw or "").strip()
    for prefix in ("postgres://", "postgresql://", "postgresql+psycopg2://"):
        if value.startswith(prefix):
            return "postgresql+psycopg://" + value[len(prefix):]
    return value


def resolve_database_url() -> str:
    raw = (getattr(settings, "DATABASE_URL", "") or "").strip()
    if raw:
        return normalize_database_url(raw)
    return f"sqlite:///{settings.DB_PATH}"


def database_backend_for_url(url: str) -> str:
    try:
        name = make_url(normalize_database_url(url)).get_backend_name()
    except Exception:
        name = ""
        lowered = (url or "").lower()
        if lowered.startswith(("postgres://", "postgresql")):
            name = "postgresql"
        elif lowered.startswith("sqlite"):
            name = "sqlite"
    return "postgresql" if name == "postgresql" else name or "sqlite"


def database_backend() -> str:
    return "postgresql" if engine.dialect.name == "postgresql" else engine.dialect.name


def _sqlite_path_from_url() -> str:
    """Return the file path from the active SQLite engine URL (empty for memory)."""
    if engine.dialect.name != "sqlite":
        return ""
    try:
        database = engine.url.database or ""
    except Exception:
        return ""
    return "" if database in ("", ":memory:") else database


def db_runs_on_network_filesystem(db_path: str | None = None) -> bool:
    if database_backend() != "sqlite":
        return False
    return filesystem_for_path(db_path or _sqlite_path_from_url() or settings.DB_PATH) in _NETWORK_FILESYSTEMS


def warn_if_network_database(db_path: str | None = None) -> None:
    """Emit a prominent warning when SQLite WAL is placed on network storage."""
    if database_backend() != "sqlite":
        return
    path = db_path or _sqlite_path_from_url() or settings.DB_PATH
    fs_type = filesystem_for_path(path)
    if fs_type in _NETWORK_FILESYSTEMS:
        logger.warning(
            "SQLITE NETWORK STORAGE WARNING: DB_PATH=%s is on %s. SQLite WAL needs "
            "reliable shared-memory/locking and may fail with 'disk I/O error' under "
            "concurrent writes and reads. Move DB_PATH to a node-local disk or a "
            "Docker named volume; keep IMAGE_STORE_PATH/model files on shared storage.",
            path,
            fs_type,
        )


def _set_sqlite_pragmas(dbapi_connection, connection_record) -> None:
    """Harden SQLite on every new DBAPI connection (WAL + synchronous=NORMAL)."""
    cursor = dbapi_connection.cursor()
    try:
        try:
            row = cursor.execute("PRAGMA journal_mode").fetchone()
            current_mode = str(row[0]).lower() if row else ""
            if current_mode != "memory":
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Could not apply SQLite pragmas: %s", exc)
    finally:
        cursor.close()


def _set_postgres_session(dbapi_connection, connection_record) -> None:
    """Run PostgreSQL session SQL on every new connection.

    All application timestamps are written as timezone-aware UTC values. Pinning
    the session timezone to UTC keeps ``timestamptz`` values deterministic even
    when the server or client defaults to a local timezone.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SET TIME ZONE 'UTC'")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Could not set PostgreSQL session timezone: %s", exc)
    finally:
        cursor.close()


def build_engine(url: str | None = None):
    """Create the SQLAlchemy engine for SQLite or PostgreSQL."""
    resolved = normalize_database_url(url) if url else resolve_database_url()
    kwargs: dict = {"pool_pre_ping": True}
    if database_backend_for_url(resolved) == "sqlite":
        database_path = make_url(resolved).database or ""
        if database_path and database_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(database_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        kwargs["connect_args"] = {
            "check_same_thread": False,  # Required for SQLite
            # Busy timeout (seconds): wait up to 30s for the writer to finish.
            "timeout": 30,
        }
    else:
        kwargs.update(
            pool_size=max(1, int(settings.DATABASE_POOL_SIZE)),
            max_overflow=max(0, int(settings.DATABASE_MAX_OVERFLOW)),
            pool_timeout=max(1, int(settings.DATABASE_POOL_TIMEOUT)),
            pool_recycle=max(60, int(settings.DATABASE_POOL_RECYCLE)),
            connect_args={
                "connect_timeout": max(1, int(settings.DATABASE_CONNECT_TIMEOUT)),
                "application_name": "mirrorx",
            },
        )
    created = create_engine(resolved, **kwargs)
    if created.dialect.name == "sqlite":
        event.listen(created, "connect", _set_sqlite_pragmas)
    elif created.dialect.name == "postgresql":
        event.listen(created, "connect", _set_postgres_session)
    return created


# Ensure the SQLite data directory exists (PostgreSQL does not use DB_PATH).
if not (getattr(settings, "DATABASE_URL", "") or "").strip():
    os.makedirs(os.path.dirname(os.path.abspath(settings.DB_PATH)), exist_ok=True)

DATABASE_URL = resolve_database_url()
engine = build_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session scoped to the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def set_alembic_url(config, url: str) -> None:
    """Set Alembic's URL while escaping ConfigParser interpolation tokens."""
    config.set_main_option("sqlalchemy.url", normalize_database_url(url).replace("%", "%%"))


def _alembic_config(url: str):
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    set_alembic_url(config, url)
    return config


def split_sql_statements(sql_text: str) -> list[str]:
    """Split the simple PostgreSQL DDL file into executable statements."""
    kept: list[str] = []
    for line in sql_text.splitlines():
        if line.strip().startswith("--"):
            continue
        kept.append(line)
    return [part.strip() for part in "\n".join(kept).split(";") if part.strip()]


def apply_postgres_schema(target_engine=None) -> int:
    """Execute the native PostgreSQL schema SQL on a fresh PG database.

    The SQL uses PostgreSQL DDL (SERIAL/BIGINT identity-style primary keys,
    TIMESTAMP WITH TIME ZONE, CREATE INDEX, etc.) and IF NOT EXISTS guards.
    """
    target = target_engine or engine
    sql = _POSTGRES_SCHEMA.read_text(encoding="utf-8")
    statements = split_sql_statements(sql)
    with target.begin() as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)
    return len(statements)


def _init_sqlite_db() -> None:
    from alembic import command

    url = resolve_database_url() if database_backend() == "sqlite" else str(engine.url.render_as_string(hide_password=False))
    alembic_cfg = _alembic_config(url)
    with engine.connect() as conn:
        tables = [r[0] for r in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ))]
        has_version_table = False
        if "alembic_version" in tables:
            row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
            has_version_table = row is not None
        has_tables = "sync_tasks" in tables

    if has_version_table:
        logger.info("Running pending database migrations...")
        command.upgrade(alembic_cfg, "head")
        logger.info("Database migrations applied")
    elif has_tables:
        logger.warning(
            "Existing database without migration history detected; "
            "stamping baseline and applying pending migrations"
        )
        command.stamp(alembic_cfg, "dfe80b83e432")  # initial_schema
        command.upgrade(alembic_cfg, "head")
    else:
        logger.info("Creating SQLite database tables...")
        Base.metadata.create_all(bind=engine)
        command.stamp(alembic_cfg, "head")
        logger.info("SQLite database tables created and stamped")


def _init_postgres_db() -> None:
    from alembic import command

    alembic_cfg = _alembic_config(str(engine.url.render_as_string(hide_password=False)))
    tables = set(inspect(engine).get_table_names())
    has_version_row = False
    if "alembic_version" in tables:
        with engine.connect() as conn:
            has_version_row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone() is not None
    if has_version_row:
        logger.info("Running pending PostgreSQL database migrations...")
        command.upgrade(alembic_cfg, "head")
        logger.info("PostgreSQL database migrations applied")
        return
    if "sync_tasks" in tables:
        logger.warning(
            "PostgreSQL schema exists without Alembic history; ensuring schema objects "
            "from postgresql_schema.sql and stamping head"
        )
        apply_postgres_schema(engine)
        command.stamp(alembic_cfg, "head")
        return
    logger.info("Initializing PostgreSQL schema with app/sql/postgresql_schema.sql...")
    count = apply_postgres_schema(engine)
    command.stamp(alembic_cfg, "head")
    logger.info("PostgreSQL schema created (%d statements) and stamped at head", count)


def init_db() -> None:
    """Initialize database: run Alembic migrations, or create the fresh schema.

    SQLite keeps the existing WAL/Pragma and legacy-database upgrade behavior.
    PostgreSQL runs native PostgreSQL DDL from ``app/sql/postgresql_schema.sql``
    for a fresh database and Alembic migrations for existing versioned schemas.
    """
    warn_if_network_database()
    if database_backend() == "postgresql":
        _init_postgres_db()
        return
    try:
        _init_sqlite_db()
    except Exception as exc:
        logger.warning("Alembic migration failed (%s), falling back to create_all", exc)
        Base.metadata.create_all(bind=engine)
