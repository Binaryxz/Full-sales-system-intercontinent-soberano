"""Chatwoot ao vivo: lê quem está esperando resposta AGORA e entrega o que uma pessoa aprovou.

Entregar só acontece quando tudo isto é verdade, conferido na hora do envio:
- uma pessoa (não um agente) aprovou o item, e aprovou DEPOIS de o envio ter sido ligado;
- as integrações `executor` e `chatwoot` estão em on, sem kill switch, dentro do horário;
- a conversa é de uma conta deste workspace, sem etiqueta de bloqueio e sem o telefone na lista de bloqueio;
- a última mensagem da conversa é a mesma que a IA leu para escrever: se a pessoa escreveu de novo, ou se alguém do
  time já respondeu, o item cai e a próxima rodada escreve outro;
- no WhatsApp, a janela de 24 h está aberta.
O item vira `em_envio` antes da chamada: se a resposta se perder, ele nunca é mandado de novo sozinho.
Três falhas seguidas pausam o envio até alguém religar."""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from bx.auth.core import audit
from bx.db.models import ExecAction, IntegrationSetting, KillSwitchRow, Suppression
from bx.policy.suppression import key_hash, suppressed_hashes
from bx.scanner.chatwoot import _client, _get, _mask
from bx.scanner.classify import classificar

BLOQUEIO = {"nao_contatar", "perdido", "perdido_valor", "fup_desligado", "cliente", "sem_interesse", "nao-ligar-nunca"}
TIPOS_ENVIO = ("mensagem", "ligacao", "nota")
JANELA = 23 * 3600 + 40 * 60
MAX_POR_BATIDA = 10
HORAS = (8, 21)
_http_factory = None
_dormir = time.sleep


def _http() -> httpx.Client | None:
    if _http_factory:
        return _http_factory()
    from bx import cofre
    from bx.settings import get_settings
    tok = cofre.chatwoot_token()
    return _client(get_settings().chatwoot_url, tok, timeout=30) if tok else None


def ligado(db, ws) -> bool:
    """Integração chatwoot em on e sem kill switch."""
    if db.scalar(select(KillSwitchRow.id).where(KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None),
                                                (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "chatwoot"))).limit(1)):
        return False
    return db.scalar(select(IntegrationSetting.mode).where(IntegrationSetting.workspace_id == ws.id,
                                                           IntegrationSetting.integration == "chatwoot")) == "on"


def _contas(ws) -> set[int]:
    from bx.scanner.store import account_map
    from bx.settings import get_settings
    return {c for c, slug in account_map(get_settings().chatwoot_accounts).items() if slug == ws.slug}


def _publicas(msgs: list[dict]) -> list[dict]:
    ms = [m for m in msgs if not m.get("private") and m.get("message_type") in (0, 1)]
    return sorted(ms, key=lambda m: (m.get("created_at") or 0, m.get("id") or 0))


def _nome_bloqueado(nome: str, nomes: list[str]) -> bool:
    from bx.executor.service import _norm
    n = _norm(nome)
    return any(b and re.search(rf"\b{re.escape(_norm(b))}\b", n) for b in nomes)


def _suprimir(db, ws, telefone: str) -> None:
    h = key_hash(telefone)
    if not suppressed_hashes(db, ws.id, {h}):
        db.add(Suppression(workspace_id=ws.id, channel="*", key_hash=h, key_hint="•••" + telefone[-4:], reason="pediu para sair",
                           source="chatwoot ao vivo"))
        db.flush()


# ------------------------------------------------------------------ leitura
def ler(db, ws, conta: int, caixas: list[int], alvo: str = "esperando_nos", dias: int = 3, nomes_bloqueados: list[str] | None = None,
        http: httpx.Client | None = None, agora: float | None = None) -> dict:
    """Conversas que precisam de uma mensagem nossa, no mesmo formato das do scanner. Quem pediu para sair entra na
    lista de bloqueio; robô, bloqueado e quem o time está atendendo ficam de fora (contados em `fora`)."""
    http = http or _http()
    agora = agora or time.time()
    out, fora = [], {"robo": 0, "saiu": 0, "bloqueado": 0, "time_atendendo": 0, "fora_da_janela": 0}
    if http is None or conta not in _contas(ws):
        return {"conversas": out, "fora": fora, "erro": "sem token do Chatwoot ou conta de outro workspace"}
    if alvo != "esperando_nos":
        dias = 1.2          # a janela de 24 h só pode estar aberta em conversa de ontem para cá
    for caixa in caixas:
        for pagina in range(1, 21):
            lote = (_get(http, f"/api/v1/accounts/{conta}/conversations", {"inbox_id": caixa, "status": "all", "page": pagina,
                                                                        "sort_by": "last_activity_at_desc"}).get("data") or {}).get("payload") or []
            recentes = [c for c in lote if agora - (c.get("last_activity_at") or 0) <= dias * 86400]
            ler_msgs = [c for c in recentes if _precisa_ler(c, alvo)]
            with ThreadPoolExecutor(6) as ex:       # só a leitura é paralela; banco e regras seguem em ordem
                msgs = dict(zip([c["id"] for c in ler_msgs], ex.map(lambda c: _get(
                    http, f"/api/v1/accounts/{conta}/conversations/{c['id']}/messages").get("payload") or [], ler_msgs)))
            for c in recentes:
                r = _avaliar(db, ws, conta, caixa, c, msgs.get(c["id"]), alvo, nomes_bloqueados or [], agora)
                if isinstance(r, dict):
                    out.append(r)
                elif r:
                    fora[r] += 1
            if not lote or len(recentes) < len(lote):
                break
    return {"conversas": out, "fora": fora, "erro": None}


def caixas_do_canal(ws, contas: list[int], canais: list[str], http: httpx.Client | None = None) -> dict[str, list[int]]:
    """Caixas que existem agora no Chatwoot para estes canais (ex.: Email). Não depende da última varredura."""
    http = http or _http()
    if http is None:
        return {}
    out: dict[str, list[int]] = {}
    for conta in sorted(set(contas) & _contas(ws)):
        ids = [int(i["id"]) for i in _get(http, f"/api/v1/accounts/{conta}/inboxes").get("payload") or []
               if str(i.get("channel_type") or "").split("::")[-1] in canais]
        if ids:
            out[str(conta)] = sorted(ids)
    return out


_MAQUINA = re.compile(r"no-?_?reply|nao-?_?responda|do-?not-?reply|mailer-daemon|postmaster|newsletter|notifica|notification|"
                      r"^(news|alerts?|marketing|bounce|support|billing|info-?auto)[@+._-]", re.I)


def _zap(c: dict) -> bool:
    """Canal da Meta com janela de 24 h (WhatsApp, Instagram e Messenger)."""
    canal = str((c.get("meta") or {}).get("channel") or "").lower()
    return any(x in canal for x in ("whatsapp", "instagram", "facebook"))


def _vez_certa(c: dict, alvo: str) -> bool:
    dela = 0 if alvo == "esperando_nos" else 1
    u = c.get("last_non_activity_message") or {}
    return not u or bool(u.get("private")) or u.get("message_type") not in (0, 1) or u["message_type"] == dela


def _precisa_ler(c: dict, alvo: str) -> bool:
    return _vez_certa(c, alvo) and not (_zap(c) and c.get("can_reply") is False) and not BLOQUEIO & set(c.get("labels") or [])


def _avaliar(db, ws, conta, caixa, c, msgs, alvo, nomes, agora):
    dela = 0 if alvo == "esperando_nos" else 1
    if not _vez_certa(c, alvo):
        return None
    pessoa = (c.get("meta") or {}).get("sender") or {}
    tel = pessoa.get("phone_number") or ""
    if BLOQUEIO & set(c.get("labels") or []) or _nome_bloqueado(pessoa.get("name") or "", nomes) or (
            tel and suppressed_hashes(db, ws.id, {key_hash(tel)})):
        return "bloqueado"
    if "email" in str((c.get("meta") or {}).get("channel") or "").lower() and _MAQUINA.search(pessoa.get("email") or ""):
        return "robo"
    if msgs is None:
        return "fora_da_janela" if alvo == "esperando_nos" else None
    ms = _publicas(msgs)
    if not ms or ms[-1]["message_type"] != dela:
        return None
    do_contato = [m for m in ms if m["message_type"] == 0]
    classes = [classificar(m.get("content")) for m in do_contato]
    if "optout" in classes:
        if tel:
            _suprimir(db, ws, tel)
        return "saiu"
    novas = []
    for m in reversed(ms):
        if m["message_type"] == 1:
            break
        novas.append(m)
    ult_contato = do_contato[-1]["created_at"] if do_contato else 0
    if alvo == "esperando_nos":
        if all(classificar(m.get("content")) == "robo" for m in novas):
            return "robo"
    else:   # janela_sem_retorno: respondemos há 4 h+, a pessoa parou, a janela de 24 h ainda está aberta
        seguidas = 0
        for m in reversed(ms):
            if m["message_type"] == 0:
                break
            seguidas += 1
        if not do_contato or seguidas > 1 or agora - ms[-1]["created_at"] < 4 * 3600 or {"negativo", "reclamacao"} & set(classes) or \
                all(k == "robo" for k in classes):
            return None
    if _zap(c) and agora - ult_contato > JANELA:
        return "fora_da_janela"
    if any(m["message_type"] == 1 and re.match(r"\s*aline\b", (m.get("sender") or {}).get("name") or "", re.I)
           and agora - m["created_at"] < 5 * 86400 for m in ms):
        return "time_atendendo"
    return {"account_id": conta, "inbox_id": caixa, "id": c["id"], "status": c.get("status"), "labels": c.get("labels") or [],
            "contato": (pessoa.get("name") or "")[:80], "telefone": _mask(tel), "iniciada_por": "nos" if ms[0]["message_type"] == 1 else "contato",
            "ultima_atividade": c.get("last_activity_at"), "sem_resposta_nossa": ms[-1]["message_type"] == 0, "classes": {k: classes.count(k) for k in set(classes)},
            "ultima_msg_id": ms[-1].get("id"),
            "historico": [{"t": m.get("created_at"), "de": "nos" if m["message_type"] == 1 else "contato",
                           "texto": (m.get("content") or "[anexo]")[:600]} for m in ms]}


# ------------------------------------------------------------------ entrega
class Recusa(Exception):
    """A conferência na hora do envio não passou: nada foi mandado."""


def _dentro_do_horario(x: ExecAction, agora: datetime) -> bool:
    from bx.executor.atuacoes import POR_ID
    local = agora.astimezone(ZoneInfo((POR_ID.get(x.atuacao) or {}).get("fuso") or "America/Sao_Paulo"))
    return HORAS[0] <= local.hour < HORAS[1]


def _entregar(db, ws, x: ExecAction, http: httpx.Client, agora: datetime, nomes: list[str]) -> dict:
    m = re.fullmatch(r"chatwoot:(\d+)/(\d+)", x.destino_ref or "")
    if not m or int(m[1]) not in _contas(ws):
        raise Recusa("destino não é uma conversa deste workspace")
    base = f"/api/v1/accounts/{m[1]}/conversations/{m[2]}"
    conv = _get(http, base)
    pessoa = (conv.get("meta") or {}).get("sender") or {}
    tel, labels = pessoa.get("phone_number") or "", list(conv.get("labels") or [])
    ms = _publicas(_get(http, base + "/messages").get("payload") or [])
    if x.tipo != "nota":
        if BLOQUEIO & set(labels) or _nome_bloqueado(pessoa.get("name") or "", nomes):
            raise Recusa("a conversa tem bloqueio (cliente, não contatar ou nome na lista)")
        if tel and suppressed_hashes(db, ws.id, {key_hash(tel)}):
            raise Recusa("o telefone está na lista de bloqueio")
        if any(k["message_type"] == 0 and classificar(k.get("content")) == "optout" for k in ms):
            raise Recusa("a pessoa pediu para sair")
    if x.tipo == "ligacao":
        if {"nao-ligar", "ligacao-feita", "ligacao-em-andamento", "ligacao-bloqueada"} & set(labels):
            raise Recusa("a conversa já tem etiqueta que impede a ligação")
        rota, corpo = base + "/labels", {"labels": sorted({*labels, "ligar"})}
    else:
        texto = str((x.conteudo or {}).get("texto") or "").strip()
        if not texto:
            raise Recusa("sem texto")
        if x.tipo == "mensagem":
            lida = (x.conteudo or {}).get("ultima_msg_id")
            if not ms or not lida or ms[-1].get("id") != lida:
                raise Recusa("a conversa andou depois do rascunho (a pessoa escreveu de novo ou alguém já respondeu)")
            if conv.get("can_reply") is False:
                raise Recusa("a janela de 24 h do WhatsApp fechou: agora só com modelo aprovado")
        rota, corpo = base + "/messages", {"content": texto, "message_type": "outgoing", "private": x.tipo == "nota"}
    x.status, x.resultado = "em_envio", {**(x.resultado or {}), "tentativa_em": agora.isoformat()}
    db.commit()         # antes da chamada: um item nunca sai duas vezes
    r = http.post(rota, json=corpo)
    if r.status_code >= 400:
        raise RuntimeError(f"o Chatwoot respondeu {r.status_code}")
    d = r.json() if r.content else {}
    return {"mensagem_id": d.get("id") if isinstance(d, dict) else None}


def despachar(db, ws, agora: datetime | None = None) -> dict:
    """Manda o que está aprovado. Chamado a cada batida do executor."""
    from bx.executor import service as S
    agora = agora or datetime.now(timezone.utc)
    cfg = S.config(db, ws)
    env = cfg.get("envio") or {}
    out = {"enviados": 0, "recusados": 0, "falhas": 0}
    if not env.get("desde") or env.get("pausado") or S.modo(db, ws) != "on" or not ligado(db, ws):
        return out
    http = _http()
    if http is None:
        return out
    _confirmar(db, ws, http, agora)
    desde = datetime.fromisoformat(env["desde"])
    seguidas = int(env.get("falhas") or 0)
    fila = db.scalars(select(ExecAction).where(ExecAction.workspace_id == ws.id, ExecAction.status == "aprovado", ExecAction.tipo.in_(TIPOS_ENVIO),
                                               ExecAction.destino_ref.like("chatwoot:%"), ExecAction.decidido_em >= desde,
                                               ExecAction.decidido_por.like("%@%")).order_by(ExecAction.decidido_em).limit(50))
    feitos = 0
    for x in list(fila):
        if feitos >= MAX_POR_BATIDA:
            break
        if x.expira_em and x.expira_em < agora:
            x.status = "expirado"
            db.commit()
            continue
        if S.modo(db, ws, x.atuacao) != "on" or not ligado(db, ws) or (x.tipo != "nota" and not _dentro_do_horario(x, agora)):
            continue
        if feitos:
            _dormir(2)
        feitos += 1
        try:
            res = _entregar(db, ws, x, http, agora, cfg.get("nomes_bloqueados") or [])
            x.status, x.resultado = "enviado", {**(x.resultado or {}), **res, "enviado_em": agora.isoformat()}
            out["enviados"] += 1
            seguidas = 0
        except Recusa as e:
            x.status, x.resultado = "falhou", {**(x.resultado or {}), "erro": str(e), "nao_saiu": True}
            out["recusados"] += 1
        except Exception as e:   # noqa: BLE001 — uma falha não derruba a batida
            enviou = x.status == "em_envio"
            x.status = "falhou" if enviou else "aprovado"        # nem tentou: fica na fila para a próxima batida
            x.resultado = {**(x.resultado or {}), "erro": (f"{type(e).__name__}: {e}"[:200] + (". Confira na conversa se saiu antes de refazer." if enviou else ""))}
            out["falhas"] += 1
            seguidas += 1
        audit(db, "executor", "executor.entrega", workspace_id=ws.id, target=str(x.id),
              detail={"tipo": x.tipo, "status": x.status, "aprovado_por": x.decidido_por, "erro": (x.resultado or {}).get("erro")})
        db.commit()
        if seguidas >= 3:
            break
    if feitos or seguidas != int(env.get("falhas") or 0):
        _contar(db, ws, seguidas)
    return out


def _contar(db, ws, falhas: int) -> None:
    from bx.executor import service as S
    env = dict(S.config(db, ws).get("envio") or {})
    env["falhas"] = falhas
    if falhas >= 3:
        env["pausado"] = "três falhas seguidas ao enviar"
        audit(db, "executor", "executor.envio_pausado", workspace_id=ws.id, detail={"falhas": falhas})
    S.salvar_config(db, ws, envio=env)
    db.commit()


def _confirmar(db, ws, http, agora: datetime) -> None:
    """O Chatwoot aceita na hora e a Meta pode recusar depois: confere uma vez o que saiu há 2 a 60 minutos."""
    from bx.executor import service as S
    itens = [x for x in db.scalars(select(ExecAction).where(
        ExecAction.workspace_id == ws.id, ExecAction.status == "enviado", ExecAction.tipo == "mensagem", ExecAction.destino_ref.like("chatwoot:%"),
        ExecAction.updated_at >= agora - timedelta(minutes=60)).limit(60)) if (x.resultado or {}).get("mensagem_id") and "entrega" not in x.resultado
        and datetime.fromisoformat(x.resultado["enviado_em"]) < agora - timedelta(minutes=2)]
    ruins = 0
    for x in itens[:15]:
        m = re.fullmatch(r"chatwoot:(\d+)/(\d+)", x.destino_ref)
        try:
            ms = _get(http, f"/api/v1/accounts/{m[1]}/conversations/{m[2]}/messages").get("payload") or []
        except Exception:   # noqa: BLE001
            continue
        msg = next((k for k in ms if k.get("id") == x.resultado["mensagem_id"]), None)
        erro = ((msg or {}).get("content_attributes") or {}).get("external_error")
        if (msg or {}).get("status") == "failed" or erro:
            x.status, x.resultado = "falhou", {**x.resultado, "entrega": "recusada", "erro": f"a Meta recusou: {str(erro or 'sem detalhe')[:160]}"}
            ruins += 1
        else:
            x.resultado = {**x.resultado, "entrega": (msg or {}).get("status") or "sem confirmação"}
    db.commit()
    if ruins:
        _contar(db, ws, int((S.config(db, ws).get("envio") or {}).get("falhas") or 0) + ruins)
