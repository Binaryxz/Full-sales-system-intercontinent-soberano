"""O dono não pode receber o mesmo aviso várias vezes (aconteceu em produção)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from tests.test_api import app_client  # noqa: F401


def test_um_aviso_por_fila_nova(app_client, monkeypatch):  # noqa: F811
    from bx import aprovacao_whatsapp
    from bx.db.models import ExecAction, Workspace
    from bx.db.session import factory
    from bx.executor.service import _avisar_pendentes
    env = []
    monkeypatch.setattr(aprovacao_whatsapp, "avisar", lambda *a, **k: env.append(a[0]))
    t = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)      # 12h em São Paulo
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        def item(quando):
            db.add(ExecAction(workspace_id=ws.id, atuacao="voz_ligacoes", tipo="ligacao", risco="R3", status="aguardando_aprovacao", conteudo={}, created_at=quando))
            db.commit()
        item(t)
        for i in range(200):                                    # 200 batidas com a fila parada = 1 aviso
            _avisar_pendentes(db, ws, t + timedelta(minutes=i))
        assert len(env) == 1
        item(t + timedelta(hours=4))
        assert _avisar_pendentes(db, ws, t + timedelta(hours=5)) and len(env) == 2
        item(t + timedelta(hours=6))
        assert not _avisar_pendentes(db, ws, t + timedelta(hours=6))        # menos de 3 h do último
        assert not _avisar_pendentes(db, ws, t + timedelta(hours=13))       # madrugada
