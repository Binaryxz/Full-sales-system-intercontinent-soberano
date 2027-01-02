from __future__ import annotations

import re
from pathlib import Path

from fastapi.concurrency import run_in_threadpool
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from bx.api.ai import router as ai_router
from bx.api.radar import router as radar_router
from bx.api.social import router as social_router
from bx.api.prospect import router as prospect_router
from bx.api.scanner import router as scanner_router
from bx.api.executor import router as executor_router
from bx.api.verticais import router as verticais_router
from bx.api.cofre import router as cofre_router
from bx.api.screening import router as screening_router
from bx.api.ia_geral import router as ia_geral_router
from bx.api.deps import Scope, scoped
from bx.api.routes import router
from bx.auth.core import COOKIE, audit, renovar, user_for_token
from bx.plays.engine import PlayBusy, run_play
from bx.plays.registry import PLAYS, SqlPlayStore
from bx.settings import get_settings

MAX_BODY = 1_000_000
MAX_ARQUIVO = 310 * 1024 * 1024   # só nas rotas que recebem arquivo; cada uma ainda aplica o próprio limite
ROTAS_DE_ARQUIVO = re.compile(r"/api/(cofre/importar|importar-tudo|w/[^/]+/(scanner/importar|verticais/[^/]+/importar|prospect/importar|ia-geral/(com-anexos|stream)|social/agente/[^/]+/imagem))")


def _sessao_valida(token: str | None) -> bool:
    """Arquivo grande só é lido de quem está logado (o corpo chega antes das permissões da rota)."""
    if not token:
        return False
    from bx.db.session import factory
    with factory()() as db:
        return user_for_token(db, token) is not None


def _renovar(token: str, horas: int) -> int:
    from bx.db.session import factory
    with factory()() as db:
        seg = renovar(db, token, horas)
        if seg:
            db.commit()
        return seg


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Binary XZ — plataforma unificada", version="0.1.0",
                  docs_url="/api/docs" if s.env != "prod" else None, openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        tam = int(request.headers.get("content-length") or 0)
        if tam > MAX_BODY:
            if tam > MAX_ARQUIVO or not ROTAS_DE_ARQUIVO.fullmatch(request.url.path):
                return JSONResponse({"detail": "corpo grande demais"}, status_code=413)
            if not await run_in_threadpool(_sessao_valida, request.cookies.get(COOKIE)):
                return JSONResponse({"detail": "não autenticado"}, status_code=401)
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if request.url.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
            tok = request.cookies.get(COOKIE)
            if tok and resp.status_code < 400 and not request.url.path.startswith("/api/auth/"):
                try:
                    seg = await run_in_threadpool(_renovar, tok, s.session_hours)
                except Exception:
                    seg = 0     # renovar é conforto: nunca derruba a resposta
                if seg:
                    resp.set_cookie(COOKIE, tok, httponly=True, secure=s.cookie_secure, samesite="strict", max_age=seg, path="/")
        return resp

    app.include_router(router)
    app.include_router(ai_router)
    app.include_router(radar_router)
    app.include_router(social_router)
    app.include_router(prospect_router)
    app.include_router(scanner_router)
    app.include_router(executor_router)
    app.include_router(verticais_router)
    app.include_router(cofre_router)
    app.include_router(ia_geral_router)
    app.include_router(screening_router)
    from bx.api.inicio import router as inicio_router
    app.include_router(inicio_router)
    from bx.api.receita import router as receita_router
    app.include_router(receita_router)
    from bx.api.importar_tudo import router as importar_tudo_router
    app.include_router(importar_tudo_router)
    from bx.api.backup import router as backup_router
    app.include_router(backup_router)
    if s.env not in ("test", "dev"):
        @app.on_event("startup")
        def _backup() -> None:
            from bx.backup import iniciar_rotina
            iniciar_rotina()
    if s.screening_auto and s.env not in ("test", "dev"):
        @app.on_event("startup")
        def _screening() -> None:
            from bx.screening import iniciar_rotina
            iniciar_rotina()

    if s.env not in ("test", "dev"):
        @app.on_event("startup")
        def _reunioes_padrao() -> None:
            from bx.atendimento import aplicar_padrao
            from bx.db.session import factory
            aplicar_padrao(factory)
            try:
                from bx.verticais.service import sincronizar
                sincronizar(factory)
            except Exception as e:   # noqa: BLE001 — sincronização nunca derruba o boot
                print(f"[boot] sincronizar verticais falhou: {type(e).__name__}: {e}"[:300], flush=True)

    if s.executor_heartbeat:
        @app.on_event("startup")
        def _executor_heartbeat() -> None:
            from bx.db.session import factory
            from bx.executor.heartbeat import start_background as hb
            hb(factory, s.executor_tick_s)
    if s.radar_scheduler and s.env not in ("test", "dev"):
        @app.on_event("startup")
        def _radar_scheduler() -> None:
            from bx.db.session import factory
            from bx.radar.scheduler import start_background
            start_background(factory, s.radar_tick_seconds)

    @app.post("/api/w/{ws_slug}/plays/{name}/run")
    def run(name: str, sc: Scope = Depends(scoped("plays.run"))) -> dict:
        defn = PLAYS.get(name)
        if defn is None:
            raise HTTPException(404, "play não encontrado")
        try:
            r = run_play(defn, {"db": sc.db, "ws": sc.ws}, SqlPlayStore(sc.db, sc.ws), sc.ws.slug, "painel")
        except PlayBusy as e:
            raise HTTPException(409, str(e)) from e
        audit(sc.db, sc.user.email, "play.run", workspace_id=sc.ws.id, target=name, detail={"run": r.id, "status": r.status})
        return {"id": r.id, "status": r.status, "delta": r.delta(),
                "steps": [{"position": x.position, "step": x.step, "status": x.status, "result": x.result,
                           "log": x.log, "ms": x.ms} for x in r.steps]}

    @app.get("/api/plays")
    def available_plays() -> dict:
        return {"items": [{"name": p.name, "steps": [s.name for s in p.steps]} for p in PLAYS.values()]}

    import os
    web = Path(os.environ.get("BX_WEB_DIST") or Path(__file__).resolve().parents[3] / "web" / "dist")
    if web.is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            f = web / path
            return FileResponse(f if path and f.is_file() and web in f.resolve().parents else web / "index.html")

    return app


app = create_app()
