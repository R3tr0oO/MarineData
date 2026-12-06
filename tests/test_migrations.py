"""Garde-fou Alembic : les modèles et les migrations ne doivent jamais diverger.

Ces tests travaillent sur des bases jetables et ne touchent jamais aux
modules globaux de l'application (sinon ils casseraient les autres tests).
"""
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.command import upgrade
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect

ROOT = Path(__file__).resolve().parents[1]


def test_migration_initiale_presente():
    assert list((ROOT / "migrations" / "versions").glob("*.py")), \
        "aucune migration dans migrations/versions"


def test_creation_depuis_zero(tmp_path):
    from app.database import Base
    from app.services.migrate import upgrade_database
    url = f"sqlite:///{tmp_path / 'neuve.db'}"
    msg = upgrade_database(url)
    tables = set(inspect(create_engine(url)).get_table_names())
    assert "créé" in msg or "mis à niveau" in msg
    assert set(Base.metadata.tables) | {"alembic_version"} <= tables


def test_upgrade_idempotent(tmp_path):
    from app.services.migrate import upgrade_database
    url = f"sqlite:///{tmp_path / 'deuxfois.db'}"
    upgrade_database(url)
    assert "à jour" in upgrade_database(url)


def test_adoption_base_anterieure(tmp_path):
    """Une base créée avant Alembic est adoptée, sans perte de données."""
    from app.database import Base
    from app.models import User
    from app.services.migrate import upgrade_database
    path = tmp_path / "ancienne.db"
    url = f"sqlite:///{path}"
    eng = create_engine(url)
    Base.metadata.create_all(bind=eng)                     # ancien monde
    with eng.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO users (username, password_hash, is_admin, created_at) "
            "VALUES ('ancien', 'x', 1, '2026-01-01 00:00:00')")
    assert "alembic_version" not in set(inspect(eng).get_table_names())

    upgrade_database(url)

    eng2 = create_engine(url)
    tables = set(inspect(eng2).get_table_names())
    assert "alembic_version" in tables
    with eng2.connect() as conn:
        noms = [r[0] for r in conn.exec_driver_sql("SELECT username FROM users")]
    assert noms == ["ancien"], "données perdues pendant l'adoption"
    assert User.__tablename__ in tables


def test_modeles_et_migrations_synchronises(tmp_path):
    """Si un modèle change sans migration, ce test échoue — c'est le but."""
    from app.database import Base
    from app.services.migrate import _alembic_config
    url = f"sqlite:///{tmp_path / 'sync.db'}"
    upgrade(_alembic_config(url), "head")
    with create_engine(url).connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert not diff, (
        "Modèles et migrations désynchronisés. Lancez :\n"
        '  python -m alembic revision --autogenerate -m "décrire le changement"\n'
        f"Différences : {diff}")
