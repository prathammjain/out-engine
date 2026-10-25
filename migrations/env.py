from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

import out_engine.lab.models  # noqa: F401  (register lab tables)
import out_engine.warehouse.models  # noqa: F401  (register warehouse tables)
from out_engine.db import Base, normalize_db_url
from out_engine.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    return normalize_db_url(context.get_x_argument(as_dictionary=True).get("url") or get_settings().database_url)


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as connection:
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
