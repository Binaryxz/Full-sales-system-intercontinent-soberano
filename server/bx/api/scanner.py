"""Scanner das operações: último snapshot (agregados, achados, aberturas, números, modelos), conversas com histórico,
importação de snapshot e varredura ao vivo (quando há token configurado)."""
from __future__ import annotations

import json
import threading

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select

from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.db.models import ScanSnapshot, Workspace
from bx.scanner import store
from bx.settings import get_settings

router = APIRouter(prefix="/api")
MAX_UPLOAD = 200 * 1024 * 1024
_runner = None  # testes substituem: (base_url, token, days) -> snapshot
_running = threading.Lock()


def _latest(sc: Scope) -> ScanSnapshot | None:
    return sc.db.scalar(select(ScanSnapshot).where(ScanSnapshot.workspace_id == sc.ws.id)
                        .order_by(ScanSnapshot.generated_at.desc(), ScanSnapshot.id.desc()).limit(1))


@router.get("/w/{ws_slug}/scanner")
def overview(sc: Scope = Depends(scoped("scanner.read"))):
    snap = _latest(sc)
    s = get_settings()
    base = {"live_disponivel": bool(__import__("bx.cofre").cofre.chatwoot_token()), "rodando": _running.locked()}
    if snap is None:
        return base | {"snapshot": None}
    hist = sc.db.execute(select(ScanSnapshot.id, ScanSnapshot.generated_at, ScanSnapshot.window_days, ScanSnapshot.created_by)
                         .where(ScanSnapshot.workspace_id == sc.ws.id).order_by(ScanSnapshot.generated_at.desc()).limit(10)).all()
    return base | {"snapshot": {"id": snap.id, "generated_at": snap.generated_at.isoformat(), "window_days": snap.window_days,
                                "source": snap.source, "created_by": snap.created_by, "conversas": len(snap.conversations),
                                **snap.summary},
                   "historico": [{"id": i, "generated_at": g.isoformat(), "window_days": w, "por": b} for i, g, w, b in hist]}


@router.get("/w/{ws_slug}/scanner/conversas")
def conversas(inbox: int | None = None, classe: str | None = None, sem_resposta: bool = False, iniciada_por: str | None = None,
              etiqueta: str | None = None, q: str | None = None, limite: int = 100, pagina: int = 1,
              sc: Scope = Depends(scoped("scanner.read"))):
    snap = _latest(sc)
    if snap is None:
        return {"total": 0, "itens": []}
    itens = snap.conversations
    if inbox:
        itens = [c for c in itens if c.get("inbox_id") == inbox]
    if classe:
        itens = [c for c in itens if (c.get("classes") or {}).get(classe)]
    if sem_resposta:
        itens = [c for c in itens if c.get("sem_resposta_nossa")]
    if iniciada_por in ("nos", "contato"):
        itens = [c for c in itens if c.get("iniciada_por") == iniciada_por]
    if etiqueta:
        itens = [c for c in itens if etiqueta in (c.get("labels") or [])]
    if q:
        ql = q.lower()
        itens = [c for c in itens if ql in (c.get("contato") or "").lower() or
                 any(ql in (m.get("texto") or "").lower() for m in c.get("historico") or [])]
    itens = sorted(itens, key=lambda c: -(c.get("ultima_atividade") or 0))
    limite = max(1, min(limite, 200))
    ini = (max(pagina, 1) - 1) * limite
    return {"total": len(itens), "itens": [store.resumo_conversa(c) for c in itens[ini:ini + limite]]}


@router.get("/w/{ws_slug}/scanner/conversas/{account_id}/{conv_id}")
def conversa(account_id: int, conv_id: int, sc: Scope = Depends(scoped("scanner.read"))):
    snap = _latest(sc)
    c = next((c for c in (snap.conversations if snap else []) if c.get("account_id") == account_id and c.get("id") == conv_id), None)
    if c is None:
        raise HTTPException(404, "conversa não encontrada no último snapshot")
    base = get_settings().chatwoot_url.rstrip("/")
    return c | {"deep_link": f"{base}/app/accounts/{account_id}/conversations/{conv_id}"}


def _gravar(db, snap: dict, actor: str, so_ws: Workspace | None = None) -> dict[str, int]:
    partes = store.split(snap, store.account_map(get_settings().chatwoot_accounts))
    gravados = {}
    for slug, part in partes.items():
        ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
        if ws is None or (so_ws is not None and ws.id != so_ws.id):
            continue
        n = len(part.get("conversations", []))
        row = store.save(db, ws, part, actor)
        audit(db, actor, "scanner.snapshot", workspace_id=ws.id, target=str(row.id),
              detail={"conversas": n, "janela": row.window_days, "fonte": row.source})
        gravados[slug] = row.id
    return gravados


@router.post("/w/{ws_slug}/scanner/importar")
async def importar(arquivo: UploadFile = File(...), sc: Scope = Depends(scoped("scanner.write"))):
    """Importa um snapshot gerado por `bx scanner` (ex.: rodado onde o Chatwoot está acessível). Só a parte deste
    workspace é gravada; contas de outros workspaces são ignoradas."""
    bruto = await arquivo.read(MAX_UPLOAD + 1)
    if len(bruto) > MAX_UPLOAD:
        raise HTTPException(413, "arquivo grande demais")
    try:
        snap = json.loads(bruto)
        assert isinstance(snap, dict) and "accounts" in snap
    except Exception:
        raise HTTPException(422, "snapshot inválido")
    gravados = _gravar(sc.db, snap, sc.user.email, so_ws=sc.ws)
    if not gravados:
        raise HTTPException(422, "nenhuma conta do Chatwoot deste workspace no arquivo")
    return {"gravados": gravados}


def _iniciar_varredura(dias: int, actor: str) -> threading.Thread:
    """Varre em segundo plano. Quem chama já pegou `_running`; a thread solta no fim."""
    def job():
        from bx.db.session import factory
        s = get_settings()
        try:
            if _runner:
                snap = _runner(s.chatwoot_url, None, dias)
            else:
                from bx import cofre
                from bx.scanner.chatwoot import meta_graph, scan
                mt = s.meta_token.get_secret_value() if s.meta_token else cofre.get("meta_token")
                snap = scan(s.chatwoot_url, cofre.chatwoot_token(), days=dias, meta=meta_graph(mt) if mt else None, log=lambda m: None)
            with factory()() as db:
                _gravar(db, snap, actor)
                _podar(db)
                db.commit()
        except Exception as e:   # noqa: BLE001
            print(f"[scanner] varredura falhou: {type(e).__name__}"[:200], flush=True)
        finally:
            _running.release()
    t = threading.Thread(target=job, daemon=True)
    t.start()
    return t


AUTOMATICA = "sistema:varredura"


def _podar(db, manter: int = 5) -> None:
    """Fotos automáticas são grandes: ficam só as últimas de cada workspace. Foto feita ou importada por gente não sai."""
    from sqlalchemy import delete
    from bx.db.models import ScanSnapshot
    for ws in db.scalars(select(Workspace)):
        ids = list(db.scalars(select(ScanSnapshot.id).where(ScanSnapshot.workspace_id == ws.id, ScanSnapshot.created_by == AUTOMATICA)
                              .order_by(ScanSnapshot.id.desc()).offset(manter)))
        if ids:
            db.execute(delete(ScanSnapshot).where(ScanSnapshot.id.in_(ids)))


_tentou: dict = {}


def talvez_varrer(db, ws, agora) -> bool:
    """Varredura diária sozinha, a partir das 7h (antes das medições das 9h30). Uma tentativa a cada 3 h se falhar."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    from bx import cofre
    from bx.db.models import IntegrationSetting, KillSwitchRow, ScanSnapshot
    if agora.astimezone(ZoneInfo("America/Sao_Paulo")).hour < 7 or not (_runner or cofre.chatwoot_token()):
        return False
    if db.scalar(select(IntegrationSetting.mode).where(IntegrationSetting.workspace_id == ws.id, IntegrationSetting.integration == "scanner")) != "on" or \
            db.scalar(select(KillSwitchRow.id).where(KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None), (KillSwitchRow.scope == "workspace")
                      | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "scanner"))).limit(1)):
        return False
    ult = db.scalar(select(ScanSnapshot.generated_at).where(ScanSnapshot.workspace_id == ws.id).order_by(ScanSnapshot.generated_at.desc()).limit(1))
    if (ult and agora - ult < timedelta(hours=20)) or (_tentou.get("em") and agora - _tentou["em"] < timedelta(hours=3)):
        return False
    if not _running.acquire(blocking=False):
        return False
    _tentou["em"] = agora
    t = _iniciar_varredura(14, AUTOMATICA)
    if _runner:
        t.join()
    return True


@router.post("/w/{ws_slug}/scanner/rodar")
def rodar(dias: int = 30, sc: Scope = Depends(scoped("scanner.write"))):
    """Varredura ao vivo (somente leitura) em segundo plano. Precisa de BX_CHATWOOT_TOKEN e da integração `scanner`
    fora de off; respeita kill switch."""
    from bx.db.models import IntegrationSetting, KillSwitchRow
    killed = sc.db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == sc.ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "scanner"))))
    row = sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id,
                                                        IntegrationSetting.integration == "scanner"))
    if killed or row is None or row.mode == "off":
        raise HTTPException(409, "integração scanner em off ou com kill switch")
    s = get_settings()
    tok = __import__("bx.cofre").cofre.chatwoot_token()
    if not tok and _runner is None:
        raise HTTPException(409, "token do Chatwoot não está no cofre (Integrações): use a importação de snapshot")
    if not _running.acquire(blocking=False):
        raise HTTPException(409, "já existe uma varredura em andamento")
    dias = max(1, min(dias, 90))
    actor = sc.user.email
    audit(sc.db, actor, "scanner.rodar", workspace_id=sc.ws.id, detail={"dias": dias})
    sc.db.commit()

    t = _iniciar_varredura(dias, actor)
    if _runner:
        t.join()
    return {"iniciado": True, "dias": dias}


@router.get("/w/{ws_slug}/rotinas")
def rotinas(sc: Scope = Depends(scoped("read"))):
    from bx.routines.catalog import REQUISITOS, VERSAO, para_workspace
    return {"versao": VERSAO, "rotinas": para_workspace(sc.ws.slug), "requisitos": REQUISITOS}
