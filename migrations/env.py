"""Environnement Alembic — branché sur les modèles et l'URL de l'application."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import DATABASE_URL
from app.database import Base
from app import models  # noqa: F401  (import nécessaire : peuple Base.metadata)

config = context.config
# Une URL fournie par l'appelant (tests, scripts) prime sur celle de l'application.
if not config.get_main_option("sqlalchemy.url", None):
    config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
if config.config_file_name is not None:
    # disable_existing_loggers=False : sinon fileConfig éteint le logger
    # « marinedata » déjà créé par l'application (messages de démarrage perdus).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata,
                      literal_binds=True, compare_type=True,
                      render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          compare_type=True,
                          # batch mode : indispensable pour ALTER TABLE sous SQLite
                          render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
