"""Purge de la base MarineData — à lancer depuis la racine du projet.

Usage :
  python scripts/reset_db.py                 # état de la base (aucune suppression)
  python scripts/reset_db.py --all           # TOUT vider (tables + fichiers uploadés)
  python scripts/reset_db.py --data          # vider projets/datasets/historique/cache/sessions,
                                             #   mais CONSERVER les comptes utilisateurs
  python scripts/reset_db.py --cache         # vider uniquement le cache proxy
  python scripts/reset_db.py --sessions      # révoquer toutes les sessions (déconnecte tout le monde)
  python scripts/reset_db.py --table users   # vider une table précise
  ... -y                                     # sans demande de confirmation

Le schéma est recréé après un --all : la base reste utilisable immédiatement.
Compatible SQLite et PostgreSQL (tout passe par SQLAlchemy).
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, func, select  # noqa: E402

from app.config import UPLOAD_DIR  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
import app.models  # noqa: F401,E402  (enregistre les tables dans Base.metadata)

TABLES = {t.name: t for t in Base.metadata.sorted_tables}
DATA_TABLES = ["proxy_cache", "auth_sessions", "search_history", "datasets", "projects"]


def show_state() -> None:
    with SessionLocal() as db:
        print(f"{'table':<16} lignes")
        print("-" * 24)
        for name, t in TABLES.items():
            print(f"{name:<16} {db.scalar(select(func.count()).select_from(t))}")
    files = list(UPLOAD_DIR.glob("*")) if UPLOAD_DIR.exists() else []
    print(f"{'uploads/':<16} {len(files)} fichier(s)")


def confirm(msg: str, assume_yes: bool) -> None:
    if assume_yes:
        return
    if input(f"{msg} — confirmer ? [oui/N] ").strip().lower() not in ("oui", "o", "yes", "y"):
        sys.exit("Abandonné.")


def clear_uploads() -> int:
    if not UPLOAD_DIR.exists():
        return 0
    n = 0
    for f in UPLOAD_DIR.iterdir():
        if f.is_file():
            f.unlink()
            n += 1
        elif f.is_dir():
            shutil.rmtree(f)
            n += 1
    return n


def clear_tables(names: list[str]) -> None:
    with SessionLocal() as db:
        for name in names:
            n = db.execute(delete(TABLES[name])).rowcount
            print(f"  {name}: {n} ligne(s) supprimée(s)")
        db.commit()


def main() -> None:
    p = argparse.ArgumentParser(description="Purge de la base MarineData")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--all", action="store_true",
                   help="tout vider : toutes les tables + fichiers uploadés")
    g.add_argument("--data", action="store_true",
                   help="vider les données mais conserver les comptes utilisateurs")
    g.add_argument("--cache", action="store_true", help="vider le cache proxy uniquement")
    g.add_argument("--sessions", action="store_true",
                   help="révoquer toutes les sessions (déconnexion générale)")
    g.add_argument("--table", choices=sorted(TABLES), help="vider une table précise")
    p.add_argument("-y", "--yes", action="store_true", help="ne pas demander confirmation")
    a = p.parse_args()

    Base.metadata.create_all(bind=engine)   # au cas où la base n'existe pas encore

    if a.all:
        confirm("Suppression de TOUTES les données (comptes inclus) et des fichiers uploadés", a.yes)
        # Enfants avant parents (sorted_tables est ordonné parents→enfants) :
        # indispensable pour PostgreSQL qui applique les contraintes FK
        clear_tables([t.name for t in reversed(Base.metadata.sorted_tables)])
        print(f"  uploads/: {clear_uploads()} élément(s) supprimé(s)")
        print("✓ Base entièrement vidée — le premier compte réinscrit sera admin.")
    elif a.data:
        confirm("Suppression des projets, datasets, historique, cache et sessions "
                "(les comptes sont conservés)", a.yes)
        clear_tables(DATA_TABLES)
        print(f"  uploads/: {clear_uploads()} élément(s) supprimé(s)")
        print("✓ Données vidées, comptes conservés (tout le monde devra se reconnecter).")
    elif a.cache:
        confirm("Vidage du cache proxy", a.yes)
        clear_tables(["proxy_cache"])
        print("✓ Cache vidé.")
    elif a.sessions:
        confirm("Révocation de toutes les sessions", a.yes)
        clear_tables(["auth_sessions"])
        print("✓ Sessions révoquées — reconnexion requise pour tous.")
    elif a.table:
        extra = " + fichiers uploadés" if a.table == "datasets" else ""
        confirm(f"Vidage de la table '{a.table}'{extra}", a.yes)
        clear_tables([a.table])
        if a.table == "datasets":
            print(f"  uploads/: {clear_uploads()} élément(s) supprimé(s)")
        print("✓ Table vidée.")
    else:
        show_state()
        print("\nRien supprimé — voir --help pour les options de purge.")


if __name__ == "__main__":
    main()
