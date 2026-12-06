"""Mise à niveau du schéma au démarrage, via Alembic.

Trois situations possibles :
- base absente         → Alembic crée tout (upgrade head)
- base déjà suivie     → Alembic applique les migrations manquantes
- base créée AVANT     → on « adopte » la base existante : elle est estampillée
  Alembic (stamp) à la révision initiale, puis les migrations suivantes
  s'appliquent normalement. Plus besoin de supprimer marinedata.db.
"""
import logging

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from ..config import BASE_DIR
from ..database import engine

log = logging.getLogger("marinedata.migrate")
INITIAL_REVISION = "7514506ab367"


def _alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    if url:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def upgrade_database(url: str | None = None) -> str:
    """Amène la base au dernier schéma. Retourne un court message d'état.

    `url` permet de viser une autre base que celle de l'application — utile
    aux tests, qui n'ont ainsi pas à recharger les modules globaux.
    """
    from sqlalchemy import create_engine
    cfg = _alembic_config(url)
    target = create_engine(url) if url else engine
    insp = inspect(target)
    tables = set(insp.get_table_names())

    with target.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    head = ScriptDirectory.from_config(cfg).get_current_head()

    if current is None and tables - {"alembic_version"}:
        # Base antérieure à Alembic : on l'adopte sans la recréer.
        command.stamp(cfg, INITIAL_REVISION)
        log.info("Base existante adoptée par Alembic (révision %s)", INITIAL_REVISION)
        current = INITIAL_REVISION

    if current == head:
        return f"schéma à jour ({head[:8]})"

    command.upgrade(cfg, "head")
    return (f"schéma créé ({head[:8]})" if current is None
            else f"schéma mis à niveau {current[:8]} → {head[:8]}")
