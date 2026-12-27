"""bx — operação da plataforma.

  bx migrate                         aplica as migrações (alembic upgrade head)
  bx seed                            workspaces Binary/Core, frentes, integrações em off, catálogo legado
  bx seed-demo                       workspace demo isolado com dados fictícios
  bx radar-collect [--limit N]       coleta as páginas dos concorrentes monitorados (rodar 1x/dia)
  bx create-user EMAIL NOME --role ws=papel [...] [--superadmin]
                                     senha lida de BX_NEW_USER_PASSWORD ou digitada (nunca por argumento)
  bx import-catalog RAIZ_DOS_REPOS   regenera bx/catalog/seed/legacy_catalog.json a partir dos repos
  bx ingest-chatwoot ARQUIVO.json --workspace SLUG [--base-url URL --account-id N]
                                     ingere um export de conversas do Chatwoot (lista de conversas com messages)
  bx bootstrap [--admin-email E --demo] migra + seed + admin inicial (senha de uso único no log)
  bx serve [--host H --port P]       sobe a API (e o painel, se web/dist existir)
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path


def _db():
    from bx.db.session import factory
    return factory()()


def cmd_migrate(_):
    from alembic import command
    from alembic.config import Config

    here = Path(os.environ.get("BX_APP_ROOT") or Path(__file__).resolve().parent.parent)
    if not (here / "alembic.ini").exists():
        here = Path.cwd()
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "migrations"))
    command.upgrade(cfg, "head")


def cmd_seed(_):
    from bx.seed import seed
    with _db() as db:
        seed(db)
        db.commit()
    print("seed ok")


def cmd_seed_demo(_):
    from bx.seed import seed_demo
    with _db() as db:
        seed_demo(db)
        db.commit()
    print("demo ok")


def cmd_create_user(a):
    from bx.seed import create_user
    pw = os.environ.get("BX_NEW_USER_PASSWORD") or getpass.getpass("senha (12+ caracteres): ")
    roles = dict(r.split("=", 1) for r in a.role)
    with _db() as db:
        create_user(db, a.email, a.name, pw, roles, superadmin=a.superadmin)
        db.commit()
    print(f"usuário {a.email.lower()} ok: {roles}")


def cmd_import_catalog(a):
    from bx.catalog.importer import main
    out = Path(__file__).resolve().parent / "catalog" / "seed" / "legacy_catalog.json"
    main(a.root, str(out))


def cmd_ingest_chatwoot(a):
    from sqlalchemy import select

    from bx.db.models import Workspace
    from bx.ingest.normalize import ingest_chatwoot
    data = json.loads(Path(a.file).read_text(encoding="utf-8"))
    convs = data.get("payload", data) if isinstance(data, dict) else data
    with _db() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == a.workspace))
        if ws is None:
            sys.exit(f"workspace {a.workspace} não existe")
        rep = ingest_chatwoot(db, ws, convs, a.base_url, a.account_id)
        db.commit()
    print(json.dumps(rep.__dict__, ensure_ascii=False))


def cmd_bootstrap(a):
    """Primeira subida de um ambiente: migra, semeia e cria o admin inicial se não houver usuários.

    A senha inicial é aleatória e sai UMA vez no log do container (nunca em variável de ambiente,
    que no Flux fica pública na especificação do app). Troque-a no primeiro acesso.
    """
    import secrets

    from sqlalchemy import func, select

    from bx.db.models import User
    from bx.seed import create_user, seed, seed_demo
    cmd_migrate(a)
    with _db() as db:
        seed(db)
        if a.demo:
            seed_demo(db)
        if not db.scalar(select(func.count()).select_from(User)) and a.admin_email:
            pw = secrets.token_urlsafe(18)
            roles = {"binary": "admin", "core": "admin", **({"demo": "admin"} if a.demo else {})}
            create_user(db, a.admin_email, "Administrador", pw, roles, superadmin=True)
            print(f"[bootstrap] admin inicial {a.admin_email.lower()} — senha de uso único: {pw}", flush=True)
            print("[bootstrap] troque a senha no primeiro acesso; esta linha não se repete.", flush=True)
        db.commit()
    print("[bootstrap] ok", flush=True)


def cmd_radar_collect(a):
    """Uma passada do radar (para cron, se o agendador interno estiver desligado)."""
    from bx.radar.scheduler import run_cycle
    with _db() as db:
        st = run_cycle(db, limit=a.limit)
        print("outra instância já está coletando" if st is None else st)


def cmd_serve(a):
    import uvicorn
    uvicorn.run("bx.api.app:app", host=a.host, port=a.port, proxy_headers=True)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="bx", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    sub.add_parser("seed").set_defaults(fn=cmd_seed)
    sub.add_parser("seed-demo").set_defaults(fn=cmd_seed_demo)
    rc = sub.add_parser("radar-collect")
    rc.add_argument("--limit", type=int, default=200)
    rc.set_defaults(fn=cmd_radar_collect)
    u = sub.add_parser("create-user")
    u.add_argument("email")
    u.add_argument("name")
    u.add_argument("--role", action="append", default=[], help="workspace=papel, ex.: binary=director")
    u.add_argument("--superadmin", action="store_true")
    u.set_defaults(fn=cmd_create_user)
    i = sub.add_parser("import-catalog")
    i.add_argument("root")
    i.set_defaults(fn=cmd_import_catalog)
    c = sub.add_parser("ingest-chatwoot")
    c.add_argument("file")
    c.add_argument("--workspace", required=True)
    c.add_argument("--base-url")
    c.add_argument("--account-id", type=int)
    c.set_defaults(fn=cmd_ingest_chatwoot)
    b = sub.add_parser("bootstrap")
    b.add_argument("--admin-email", default=os.environ.get("BX_ADMIN_EMAIL"))
    b.add_argument("--demo", action="store_true", default=os.environ.get("BX_SEED_DEMO") == "true")
    b.set_defaults(fn=cmd_bootstrap)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
