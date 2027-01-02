"""Começar o dia: uma lista curta do que falta para o sistema trabalhar, cada item com o link de onde resolver.
Só lê estado (nunca valores de chave) e não muda nada."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from bx import cofre
from bx.api.deps import Scope, scoped
from bx.db.models import ActuationPlan, ExecAction, ExecutorBeat, IAGeralConversa, IntegrationSetting, ProspectLead
from bx.executor import service as ex
from bx.settings import get_settings

router = APIRouter(prefix="/api")


def _item(id, titulo, estado, detalhe, link, acao):
    return {"id": id, "titulo": titulo, "estado": estado, "detalhe": detalhe, "link": link, "acao": acao}


@router.get("/w/{ws_slug}/inicio")
def inicio(sc: Scope = Depends(scoped())) -> dict:
    db, ws, s = sc.db, sc.ws, get_settings()
    tem = lambda n: bool(cofre.get(n))   # noqa: E731
    modos = {r.integration: r.mode for r in db.scalars(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id))}
    base = f"/w/{ws.slug}"
    itens = []

    from bx import ia_saude
    (p_ok, p_txt), (o_ok, o_txt) = ia_saude.plat(), ia_saude.opus()
    sem = "" if (p_ok or o_ok) else " Sem nenhuma IA, o chat e as respostas da rotina ficam parados."
    itens.append(_item("ia", "IA (Binary plat)", "ok" if p_ok else ("atencao" if o_ok else "falta"),
                       p_txt + (" Por enquanto o Opus assume." if o_ok and not p_ok else sem),
                       f"{base}/ia-geral" if p_ok else f"{base}/integrations", "Abrir o chat" if p_ok else "Trocar a chave"))
    itens.append(_item("opus", "Opus de reserva", "ok" if o_ok else "atencao", o_txt, f"{base}/integrations", "Ver o cofre"))

    def canal(id, titulo, chave, integ, sem_chave):
        m = modos.get(integ, "off")
        if not tem(chave):
            return _item(id, titulo, "falta", sem_chave, f"{base}/integrations", "Pôr a chave")
        if m == "off":
            return _item(id, titulo, "atencao", "Chave guardada, integração desligada. Suba para dry-run para testar sem enviar.",
                         f"{base}/integrations", "Mudar o modo")
        return _item(id, titulo, "ok", f"Modo {m}.", f"{base}/integrations", "Ver")
    itens.append(canal("chatwoot", "Chatwoot (conversas)", "chatwoot_token", "chatwoot", "Falta o token do Chatwoot."))
    itens.append(canal("whatsapp", "WhatsApp (Meta)", "meta_token", "meta_whatsapp", "Falta o token da Meta."))

    from bx import email_zoho
    me = modos.get("email", "off")
    if not email_zoho.configurado():
        itens.append(_item("email", "E-mail (Zoho)", "falta", "Faltam as chaves da API do Zoho no cofre.", f"{base}/integrations", "Pôr no cofre"))
    else:
        itens.append(_item("email", "E-mail (Zoho)", "ok" if me == "on" else "atencao",
                           f"Chaves do Zoho guardadas · integração email em {me}. Use \"Verificar Zoho\" e \"Enviar teste para mim\" em Integrações."
                           + ("" if me == "on" else " Só sai e-mail aprovado e com a integração em on."),
                           f"{base}/integrations", "Testar e-mail"))
    from datetime import timedelta as _td

    from bx import backup
    bk = backup.estado()
    velho = not bk["feito_em"] or datetime.now(timezone.utc) - datetime.fromisoformat(bk["feito_em"]) > _td(hours=48)
    itens.append(_item("backup", "Backup do banco", "ok" if not velho and not bk["erro"] and bk["fora_ligado"] and bk["fora_em"] and not bk["fora_erro"] else "atencao",
                       f"A última cópia falhou: {bk['erro']}." if bk["erro"] else "Ainda não há cópia recente." if velho
                       else "Há cópia diária só neste servidor. Ligue a cópia de fora para não perder tudo se ele cair." if not bk["fora_ligado"]
                       else f"A cópia de fora falhou: {bk['fora_erro']}." if bk["fora_erro"]
                       else "Cópia diária no servidor e, criptografada, na caixa do Zoho." if bk["fora_em"] else "A primeira cópia de fora está a caminho.",
                       f"{base}/integrations", "Abrir o backup"))
    from bx.prospect import agente_plat
    brave, nav = bool(s.brave_key or tem("brave_key")), agente_plat.disponivel()
    itens.append(_item("busca", "Busca na internet (enriquecer leads)", "ok" if (brave or nav) else "atencao",
                       "Chave da Brave guardada." if brave else ("Navegador da Binary plat (até 6 empresas por rodada)." if nav
                       else "Sem busca: a prospecção segue só com telefone, e-mail e sócio da Receita (sem site e LinkedIn)."),
                       f"{base}/prospect", "Abrir prospecção"))
    from bx.prospect import receita as _rf
    ap = _rf.rotina_estado().get("apollo") or {}
    if not tem("apollo_key"):
        itens.append(_item("apollo", "Apollo (lista e quem já foi chamado)", "atencao",
                           "Sem chave do Apollo: o cruzamento usa só Chatwoot, WhatsApp, e-mail, executor e CRM.",
                           f"{base}/integrations", "Guardar chave"))
    elif ap.get("erro"):
        itens.append(_item("apollo", "Apollo (lista e quem já foi chamado)", "falta", ap["erro"], f"{base}/integrations", "Trocar chave"))
    else:
        itens.append(_item("apollo", "Apollo (lista e quem já foi chamado)", "ok",
                           f"Lista sincronizada: {ap['contatos']} contatos, {ap['contas']} contas, {ap['em_sequencia']} já em sequência."
                           if ap.get("contatos") is not None else "Chave guardada; o agente sincroniza a lista na próxima rodada.",
                           f"{base}/prospect", "Abrir prospecção"))

    agora = datetime.now(timezone.utc)
    beat = db.scalar(select(ExecutorBeat).order_by(ExecutorBeat.ultimo.desc()).limit(1))
    vivo = bool(beat and (agora - beat.ultimo).total_seconds() < 3 * s.executor_tick_s)
    modo_ex = ex.modo(db, ws)
    itens.append(_item("executor", "Executor (rotinas nos horários)",
                       "ok" if vivo and modo_ex != "off" else "atencao",
                       f"Ciclo {'rodando' if vivo else 'parado'} · modo {modo_ex}.", f"{base}/executor", "Abrir o executor"))

    pend_saidas = db.scalar(select(func.count()).select_from(ExecAction).where(
        ExecAction.workspace_id == ws.id, ExecAction.status == "aguardando_aprovacao")) or 0
    pend_planos = db.scalar(select(func.count()).select_from(ActuationPlan).where(
        ActuationPlan.workspace_id == ws.id, ActuationPlan.status == "proposto")) or 0
    pend_ia = 0
    for c in db.scalars(select(IAGeralConversa).where(IAGeralConversa.workspace_id == ws.id)
                        .order_by(IAGeralConversa.updated_at.desc()).limit(30)):
        for turno in c.artefatos or []:
            for a in (turno if isinstance(turno, list) else [turno]):
                if isinstance(a, dict) and a.get("tipo") == "aprovacao" and a.get("status") == "pendente":
                    pend_ia += 1
    total = pend_saidas + pend_planos + pend_ia
    itens.append(_item("aprovacoes", "Esperando a sua aprovação", "atencao" if total else "ok",
                       f"{pend_saidas} envios, {pend_planos} planos e {pend_ia} propostas da IA." if total else "Nada pendente.",
                       f"{base}/executor" if pend_saidas or pend_planos else f"{base}/ia-geral", "Revisar"))

    por_v = dict(db.execute(select(ProspectLead.vertical, func.count()).where(ProspectLead.workspace_id == ws.id)
                            .group_by(ProspectLead.vertical)).all())
    vazias = [n for v, n in (("fintech", "Fintech"), ("agro", "Agro"), ("retail", "Retail")) if not por_v.get(v)]
    from bx.prospect import receita
    rf = receita.estado()
    if rf.get("rodando"):
        det = f"Baixando da Receita ({rf.get('mes') or 'último mês'}): {rf.get('fase')}, {len(rf.get('feitos') or [])} de 30 partes."
    elif vazias and ws.slug in receita.workspaces_auto():
        det = (f"Sem base ainda: {', '.join(vazias)}. O agente baixa da Receita sozinho e segue o pipeline "
               "(filtro, decisor, telefone, enriquecimento); você só aprova no fim.")
        vazias = [] if rf.get("fase") != "erro" else vazias
    elif vazias:
        det = f"Sem base: {', '.join(vazias)}. Em Prospecção, clique em Rodar agora."
    else:
        det = f"Leads: {', '.join(f'{k} {v}' for k, v in sorted(por_v.items()))}."
    itens.append(_item("prospeccao", "Prospecção (base de CNPJ)", "atencao" if vazias or rf.get("rodando") else "ok", det,
                       f"{base}/prospect", "Baixar da Receita"))
    ordem = {"falta": 0, "atencao": 1, "ok": 2}
    itens.sort(key=lambda i: ordem[i["estado"]])
    return {"itens": itens, "prontos": sum(i["estado"] == "ok" for i in itens), "total": len(itens)}


# ------------------------------------------------------------------ ligar tudo (ação do dono, na tela)
from pydantic import BaseModel  # noqa: E402

from bx.auth.core import audit  # noqa: E402
from bx.db.models import KillSwitchRow  # noqa: E402


def _requisitos(s) -> dict:
    """integração -> o que precisa estar no cofre (None = não precisa de chave)."""
    from bx import email_zoho
    from bx.prospect import agente_plat
    tem = lambda n: bool(cofre.get(n))   # noqa: E731
    plat = bool(s.binary_plat_key or tem("binary_plat_key"))
    return {
        "executor": (plat, "falta a chave da Binary plat"),
        "verticais": (plat, "falta a chave da Binary plat"),
        "chatwoot": (tem("chatwoot_token"), "falta o token do Chatwoot"),
        "scanner": (tem("chatwoot_token"), "falta o token do Chatwoot"),
        "meta_whatsapp": (tem("meta_token"), "falta o token da Meta"),
        "instagram": (tem("meta_token") or tem("meta_ads_token"), "falta o token da Meta"),
        "social": (tem("meta_token") or tem("meta_ads_token"), "falta o token da Meta"),
        "email": (email_zoho.configurado(), "faltam as chaves da API do Zoho"),
        "prospect": (True, ""),
        "radar_ai": (plat or tem("anthropic_key"), "falta uma IA (plat ou Anthropic)"),
        "anthropic": (tem("anthropic_key"), "falta a chave da Anthropic"),
        "elevenlabs": (tem("elevenlabs_key"), "falta a chave da ElevenLabs"),
        "polimata": (tem("polimata_token"), "falta o token do Polímata"),
        "twenty": (tem("twenty_key"), "falta a chave do Twenty"),
    }


class LigarIn(BaseModel):
    confirmo: bool


@router.post("/w/{ws_slug}/inicio/ligar-tudo")
def ligar_tudo(body: LigarIn, sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    """O dono liga de uma vez as integrações que já têm chave. Não solta kill switch e não aprova nada:
    cada mensagem, e-mail, post ou ligação continua esperando o Aprovar na fila."""
    from fastapi import HTTPException
    if not body.confirmo:
        raise HTTPException(422, "confirme para ligar")
    if sc.ws.is_demo:
        raise HTTPException(409, "workspace demo não liga integrações")
    req = _requisitos(get_settings())
    ligadas, faltam, ja = [], [], []
    for r in sc.db.scalars(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id)):
        ok, falta = req.get(r.integration, (False, "integração sem requisito conhecido: ligue na tela de Integrações"))
        if r.mode == "on":
            ja.append(r.integration)
        elif ok:
            antes, r.mode = r.mode, "on"
            audit(sc.db, sc.user.email, "integration.mode", workspace_id=sc.ws.id, target=r.integration,
                  detail={"before": antes, "after": "on", "reason": "Ligar tudo (Começar o dia), confirmado pelo dono"})
            ligadas.append(r.integration)
        else:
            faltam.append({"integracao": r.integration, "motivo": falta})
    travas = [f"{k.scope}: {k.value}" for k in sc.db.scalars(select(KillSwitchRow).where(
        KillSwitchRow.workspace_id == sc.ws.id, KillSwitchRow.released_at.is_(None)))]
    sc.db.commit()
    return {"ligadas": ligadas, "ja_ligadas": ja, "faltam": faltam, "kill_switches_ativos": travas}


# ------------------------------------------------------------------ conferência (o que de fato está no servidor)

# campos que o arquivo de chaves do dono preenche (só nomes; os valores nunca saem do cofre)
CHAVES_ESPERADAS = ["anthropic_key", "apollo_key", "aprovacao_whatsapp", "binary_plat_key", "binary_plat_url", "chatwoot_conta",
                    "chatwoot_token", "companies_house_key", "elevenlabs_key", "email_from", "meta_app_secret", "meta_phone_id",
                    "meta_token", "meta_waba_id", "polimata_token", "twenty_key", "twenty_url", "zoho_client_id",
                    "zoho_client_secret", "zoho_dc", "zoho_refresh_token"]


@router.get("/w/{ws_slug}/inicio/conferencia")
def conferencia(sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    """Contagens do que foi importado: chaves (só nomes), histórico e aprendizados por vertical, rotinas, IAs,
    scanner, executor e prospecção. Nenhum conteúdo nem dado de contato."""
    from sqlalchemy import func
    from bx.db.models import (AIAgentVersion, CatalogItemRow, Conversation, ExecutorBeat, Goal, ImportBatch, Instruction,
                              Learning, MessageVersion, Person, ProspectLead, ScanSnapshot, Suppression, VConversation, Vertical,
                              VerticalRoutine)
    db, ws = sc.db, sc.ws

    def n(model, *cond):
        return db.scalar(select(func.count()).select_from(model).where(model.workspace_id == ws.id, *cond)) or 0

    estado = {i["nome"]: i for i in cofre.estado()}
    chaves = [{"nome": k, "rotulo": estado.get(k, {}).get("rotulo", k), "guardada": bool(estado.get(k, {}).get("definido")),
               "testada": estado.get(k, {}).get("testado")} for k in CHAVES_ESPERADAS]
    extras = [{"nome": k, "rotulo": v["rotulo"]} for k, v in estado.items() if v["definido"] and k not in CHAVES_ESPERADAS]
    aprend = dict(db.execute(select(Learning.atuacao, func.count()).where(Learning.workspace_id == ws.id, Learning.status == "ativo")
                             .group_by(Learning.atuacao)).all())
    verticais = []
    for v in db.scalars(select(Vertical).where(Vertical.workspace_id == ws.id).order_by(Vertical.ordem)):
        ult = db.scalar(select(func.max(ImportBatch.created_at)).where(ImportBatch.workspace_id == ws.id, ImportBatch.vertical == v.code))
        verticais.append({
            "code": v.code, "nome": v.nome,
            "conversas_importadas": n(VConversation, VConversation.vertical == v.code),
            "importacoes": n(ImportBatch, ImportBatch.vertical == v.code), "ultima_importacao": ult.isoformat()[:10] if ult else None,
            "rotina_versoes": n(VerticalRoutine, VerticalRoutine.vertical == v.code),
            "ias": n(AIAgentVersion, AIAgentVersion.vertical == v.code),
            "versoes_mensagem": n(MessageVersion, MessageVersion.vertical == v.code) if hasattr(MessageVersion, "vertical") else None,
            "aprendizados": sum(c for a, c in aprend.items() if a in (v.atuacoes or []) or a == f"vertical:{v.code}"),
            "atuacoes": v.atuacoes or [], "leads": n(ProspectLead, ProspectLead.vertical == v.code),
            "instrucoes": n(Instruction, Instruction.vertical == v.code)})
    snap = db.scalar(select(func.max(ScanSnapshot.generated_at)).where(ScanSnapshot.workspace_id == ws.id))
    convs = db.scalar(select(ScanSnapshot.conversations).where(ScanSnapshot.workspace_id == ws.id)
                      .order_by(ScanSnapshot.generated_at.desc()).limit(1))
    beat = db.scalar(select(func.max(ExecutorBeat.ultimo)))
    return {
        "chaves": chaves, "chaves_guardadas": sum(c["guardada"] for c in chaves), "chaves_esperadas": len(chaves), "outras_chaves": extras,
        "verticais": verticais,
        "aprendizados_por_atuacao": dict(sorted(aprend.items())), "aprendizados_total": sum(aprend.values()),
        "catalogo_rotinas": n(CatalogItemRow), "metas": n(Goal),
        "scanner": {"fotos": n(ScanSnapshot), "ultima": snap.isoformat()[:16] if snap else None, "conversas": len(convs or [])},
        "bloqueios": n(Suppression),
        "crm": {"pessoas": n(Person), "conversas": n(Conversation)},
        "executor_ultimo_batimento": beat.isoformat()[:16] if beat else None,
    }
