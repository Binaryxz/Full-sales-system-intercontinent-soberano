from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from bx.ai.polimata import ACTION_TOOLS, READ_TOOLS, Polimata, PolimataError, guard, http_transport
from bx.api.deps import Scope, scoped
from bx.auth.core import audit, can
from bx.db.models import IntegrationSetting, KillSwitchRow
from bx.settings import get_settings

router = APIRouter(prefix="/api")
_client_factory = None  # testes substituem


def client() -> Polimata:
    if _client_factory:
        return _client_factory()
    from bx import cofre
    s = get_settings()
    url = s.polimata_url or cofre.get("polimata_url")
    if not url:
        raise HTTPException(503, "Polímata não configurado (cofre em Integrações)")
    tok = s.polimata_token.get_secret_value() if s.polimata_token else cofre.get("polimata_token")
    return Polimata(http_transport(url, tok))


def _integration(sc: Scope) -> IntegrationSetting | None:
    return sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id,
                                                        IntegrationSetting.integration == "polimata"))


def _killed(sc: Scope) -> bool:
    rows = sc.db.scalars(select(KillSwitchRow).where(KillSwitchRow.workspace_id == sc.ws.id,
                                                     KillSwitchRow.released_at.is_(None))).all()
    return any(k.scope == "workspace" or (k.scope == "integration" and k.value == "polimata") for k in rows)


@router.get("/w/{ws_slug}/ai/factory")
def factory_overview(sc: Scope = Depends(scoped("ai.read"))) -> dict:
    integ = _integration(sc)
    from bx.atendimento import limitar
    out: dict[str, Any] = {"mode": limitar(sc.db, sc.ws, integ.mode) if integ else "off", "killed": _killed(sc),
                           "actions": {k: {"permission": p, "risk": r} for k, (p, r) in ACTION_TOOLS.items()}}
    try:
        c = client()
        out.update(reachable=True, status=c.call("status"), ias=c.call("listar_ias"),
                   models=c.call("listar_modelos"), forja=c.call("forja_status"))
    except HTTPException:
        raise
    except Exception as e:
        out.update(reachable=False, error=type(e).__name__ if not isinstance(e, PolimataError) else str(e))
    return out


class ToolCall(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(min_length=3, max_length=2000)


@router.post("/w/{ws_slug}/ai/tools/{tool}")
def call_tool(tool: str, body: ToolCall, sc: Scope = Depends(scoped("read"))) -> dict:
    return executar(sc.db, sc.ws, sc.role, sc.user.email, tool, body.arguments, body.reason)


def executar(db, ws, role: str | None, actor: str, tool: str, arguments: dict, reason: str | None) -> dict:
    """Chama uma ferramenta do Polímata passando pela guarda (modo, kill switch, papel, isolamento Core)."""
    integ = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                       IntegrationSetting.integration == "polimata"))
    killed = db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "polimata")))) is not None
    from bx.atendimento import limitar
    g = guard(tool, mode=limitar(db, ws, integ.mode) if integ else "off", role=role, killed=killed, workspace_slug=ws.slug,
              core_training_authorized=bool(integ and integ.config.get("core_training_authorized")), can=can)
    detail = {"tool": tool, "args_keys": sorted(arguments), "reason": reason, "guard": g.reason}
    if tool in READ_TOOLS and not can(role, "ai.read"):
        raise HTTPException(403, "papel sem permissão ai.read")
    if not g.allowed:
        audit(db, actor, "ai.denied", workspace_id=ws.id, target=tool, detail=detail)
        db.commit()
        raise HTTPException(403 if "papel" in g.reason else 409, g.reason)
    if g.simulate:
        audit(db, actor, "ai.simulated", workspace_id=ws.id, target=tool, detail=detail)
        return {"simulated": True, "tool": tool, "would_send": arguments, "guard": g.reason}
    try:
        text = client().call(tool, arguments)
    except PolimataError as e:
        audit(db, actor, "ai.failed", workspace_id=ws.id, target=tool, detail={**detail, "error": str(e)})
        db.commit()
        raise HTTPException(502, str(e))
    if tool not in READ_TOOLS:
        audit(db, actor, "ai.called", workspace_id=ws.id, target=tool, detail=detail)
    return {"simulated": False, "tool": tool, "result": text}


# ---- modo das integrações (off → dry_run → allowlist → shadow → canary → on) ---------------------------
MODES = ("off", "dry_run", "allowlist", "shadow", "canary", "on")


@router.get("/w/{ws_slug}/integrations")
def integrations(sc: Scope = Depends(scoped())) -> dict:
    rows = sc.db.scalars(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id)
                         .order_by(IntegrationSetting.integration)).all()
    return {"modes": list(MODES), "items": [{"integration": r.integration, "mode": r.mode,
                                             "has_secret": bool(r.secret_ref)} for r in rows]}


class ModeIn(BaseModel):
    mode: str = Field(pattern="^(off|dry_run|allowlist|shadow|canary|on)$")
    reason: str = Field(min_length=3, max_length=2000)


@router.patch("/w/{ws_slug}/integrations/{name}")
def set_mode(name: str, body: ModeIn, sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    r = sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id,
                                                     IntegrationSetting.integration == name))
    if r is None:
        raise HTTPException(404, "integração não encontrada")
    if sc.ws.is_demo and body.mode != "off":
        raise HTTPException(409, "workspace demo não liga integrações")
    before, r.mode = r.mode, body.mode
    audit(sc.db, sc.user.email, "integration.mode", workspace_id=sc.ws.id, target=name,
          detail={"before": before, "after": body.mode, "reason": body.reason})
    return {"integration": name, "mode": r.mode}
