# app/db/migrations/env.py

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text
from sqlalchemy.engine import URL, make_url

from app.core.config import get_settings

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# =========================================================
# SQLALCHEMY METADATA
# =========================================================

from app.db.base import Base  # noqa: E402

# Регистрирует все ORM-модели в Base.metadata.
import app.db.models  # noqa: F401,E402


target_metadata = Base.metadata


PUBLIC_SCHEMA = "public"
VERSION_TABLE = "alembic_version"


def include_object(
    _object,
    name,
    type_,
    _reflected,
    _compare_to,
):
    if (
        type_ == "table"
        and name == VERSION_TABLE
    ):
        return False

    return True


def database_url() -> URL:
    # Match the application's .env / process environment, never alembic.ini.
    try:
        value = get_settings().DATABASE_URL
        url = make_url(value)
    except Exception:
        raise RuntimeError(
            "Unable to load application DATABASE_URL; check application settings."
        ) from None
    if url.get_backend_name() != "postgresql":
        raise RuntimeError("Alembic requires a PostgreSQL DATABASE_URL.")
    # Alembic's synchronous environment needs psycopg2 instead of asyncpg.
    # Pass the URL object directly: passwords never enter ConfigParser.
    return url.set(drivername="postgresql+psycopg2")


def run_migrations_offline() -> None:
    url = database_url()

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        compare_server_default=False,
        include_object=include_object,
        version_table=VERSION_TABLE,
        version_table_schema=PUBLIC_SCHEMA,
        dialect_opts={
            "paramstyle": "named",
        },
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(
        database_url(),
        poolclass=pool.NullPool,
        future=True,
        hide_parameters=True,
        echo=False,
    )

    with connectable.connect() as connection:
        bootstrap = connection.execution_options(
            isolation_level="AUTOCOMMIT"
        )

        bootstrap.execute(
            text("SET search_path TO public")
        )

        # Finish SQLAlchemy autobegin before Alembic takes ownership.
        bootstrap.commit()
        connection.execution_options(isolation_level="READ COMMITTED")

        context.configure(
            transaction_per_migration=True,
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=False,
            include_object=include_object,
            version_table=VERSION_TABLE,
            version_table_schema=PUBLIC_SCHEMA,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
