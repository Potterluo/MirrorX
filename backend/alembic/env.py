from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

from app.config import settings
from app.database import Base, normalize_database_url, resolve_database_url

# Import all models so autogenerate detects them
from app.models import SyncTask, SyncLog  # noqa: F401

config = context.config

# Use the URL supplied by the programmatic Alembic Config when present;
# otherwise resolve DATABASE_URL / DB_PATH from app settings. Keep percent
# signs escaped for ConfigParser interpolation.
configured_url = (config.get_main_option("sqlalchemy.url") or "").strip()
sqlalchemy_url = normalize_database_url(configured_url) if configured_url else resolve_database_url()
config.set_main_option("sqlalchemy.url", sqlalchemy_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
