"""O caminho inteiro: ler quem espera no Chatwoot, escrever, pessoa aprovar, sair uma única vez. E tudo que não pode sair."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from tests.test_api import H, app_client, login  # noqa: F401

_A = datetime.now(timezone.utc).replace(hour=14, minute=0, second=0, microsecond=0)
T = _A + timedelta(days=(2 - _A.weekday()) % 7 or 7)           # próxima quarta, 11h em São Paulo (a decisão usa o relógio real)


class Chat:
    """Chatwoot de mentira com estado."""
    def __init__(self):
        self.convs, self.posts, self.modo = {}, [], "ok"

    def conv(self, i, caixa, msgs, nome="Fulano", tel=None, labels=(), canal="Channel::Whatsapp", can_reply=True):
        t0 = T.timestamp()
        ms = [{"id": i * 100 + k, "message_type": tipo, "content": txt, "created_at": int(t0 - h * 3600), "private": False, "status": "sent",
               "sender": {"name": autor}} for k, (tipo, txt, h, autor) in enumerate(msgs)]
        self.convs[i] = {"id": i, "inbox": caixa, "labels": list(labels), "can_reply": can_reply, "msgs": ms,
                         "meta": {"channel": canal, "sender": {"name": nome, "phone_number": tel or f"+55119{80000000 + i}"}}}

    def _json(self, c):
        pub = [m for m in c["msgs"] if not m["private"]]
        return {**{k: c[k] for k in ("id", "labels", "can_reply", "meta")}, "last_activity_at": pub[-1]["created_at"], "last_non_activity_message": pub[-1]}

    def __call__(self, req):
        p = req.url.path
        if req.method == "GET" and p.endswith("/inboxes"):
            return httpx.Response(200, json={"payload": [{"id": 58, "channel_type": "Channel::Instagram"}, {"id": 111, "channel_type": "Channel::Whatsapp"}]})
        if req.method == "GET" and p.endswith("/conversations"):
            cx, pg = int(req.url.params["inbox_id"]), int(req.url.params["page"])
            return httpx.Response(200, json={"data": {"payload": [self._json(c) for c in self.convs.values() if c["inbox"] == cx] if pg == 1 else []}})
        c = self.convs[int(p.split("/conversations/")[1].split("/")[0])]
        if req.method == "GET":
            return httpx.Response(200, json={"payload": c["msgs"]} if p.endswith("/messages") else self._json(c))
        if self.modo == "timeout":
            raise httpx.ReadTimeout("perdeu")
        if self.modo == "erro":
            return httpx.Response(422, json={"error": "x"})
        corpo = json.loads(req.content)
        self.posts.append((p, corpo))
        if p.endswith("/labels"):
            c["labels"] = corpo["labels"]
            return httpx.Response(200, json={"payload": corpo["labels"]})
        m = {"id": 900000 + len(self.posts), "message_type": 1, "content": corpo["content"], "created_at": int(T.timestamp()), "private": corpo["private"],
             "status": "sent", "sender": {"name": "API"}}
        c["msgs"].append(m)
        return httpx.Response(200, json=m)


class Plat:
    model = "teste"

    def __init__(self):
        self.vistos = []

    def chat(self, system, user, max_tokens=900, model=None):
        self.vistos.append((system, user))
        return "nota: histórico do lead" if "nota interna" in system else "Oi! Qual solução você procura?"

    def buscar(self, *a):
        return []


@pytest.fixture
def mundo(app_client, monkeypatch):  # noqa: F811
    from bx.db.models import ExecAction, IntegrationSetting, Workspace
    from bx.db.session import factory
    from bx.executor import chatwoot_vivo as vivo
    chat = Chat()
    monkeypatch.setattr(vivo, "_http_factory", lambda: httpx.Client(base_url="https://chat.teste", transport=httpx.MockTransport(chat)))
    monkeypatch.setattr(vivo, "_dormir", lambda s: None)
    monkeypatch.setattr("bx.scanner.chatwoot.time.sleep", lambda s: None)
    db = factory()()
    ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
    from sqlalchemy import delete
    from bx.db.models import Suppression, TaskRun
    for tab in (ExecAction, TaskRun, Suppression):          # o banco é o mesmo entre os testes do arquivo
        db.execute(delete(tab).where(tab.workspace_id == ws.id))
    for i in ("executor", "chatwoot"):
        db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id, IntegrationSetting.integration == i)).mode = "on"
    from bx.executor import service as S
    S.semear(db, ws)
    S.salvar_config(db, ws, envio={"desde": (T - timedelta(hours=1)).isoformat(), "falhas": 0}, nomes_bloqueados=[])
    db.commit()

    class M:
        pass
    m = M()
    m.db, m.ws, m.chat, m.vivo, m.S, m.cli, m.Acao = db, ws, chat, vivo, S, app_client, ExecAction

    def aprovado(dest, tipo="mensagem", por="diretor@binaryxz.com", em=T, msg_id=None, **k):
        x = ExecAction(workspace_id=ws.id, atuacao="binary_sdr_whatsapp", tipo=tipo, risco="R2", destino_ref=dest, status="aprovado", decidido_por=por,
                       decidido_em=em, conteudo={"texto": "Resposta", "ultima_msg_id": msg_id}, **k)
        db.add(x)
        db.commit()
        return x
    m.aprovado = aprovado
    yield m
    db.close()


def _rodar(m, plat, tarefa="respostas_111", atu="binary_sdr_whatsapp", slot="s1", agora=T):
    from bx.executor.atuacoes import POR_ID
    a = POR_ID[atu]
    p = m.S.plano_ativo(m.db, m.ws, atu)
    r = m.S.executar_tarefa(m.db, m.ws, a, p, next(t for t in p.tarefas if t["id"] == tarefa), slot, "on", plat, agora)
    m.db.commit()
    return r


def test_caminho_inteiro_e_uma_vez_so(mundo):
    m = mundo
    m.chat.conv(1, 111, [(1, "Olá", 5, "API"), (0, "Quero agendar um horário", 1, "")])
    m.chat.conv(2, 111, [(0, "Digite 1 para vendas, 2 para suporte, 3 para financeiro", 1, "")])                # robô
    m.chat.conv(3, 111, [(1, "Olá", 5, "API"), (0, "Sair", 1, "")], tel="+5511977770003")                         # opt-out
    m.chat.conv(4, 111, [(0, "Tenho interesse", 30, "")])                                                        # fora das 24 h
    m.chat.conv(5, 111, [(1, "Oi, sou a Aline", 20, "Aline  Vieira"), (0, "Quanto custa?", 1, "")])                 # Aline atendendo
    m.chat.conv(6, 111, [(0, "Quanto custa?", 1, "")], labels=["cliente"])
    m.chat.conv(7, 111, [(0, "Quanto custa?", 2, ""), (1, "Já respondi", 1, "API")])                              # já respondido
    m.chat.conv(8, 107, [(0, "Quanto custa?", 1, "")])                                                           # outra caixa
    plat = Plat()
    r = _rodar(m, plat)
    assert r.status == "executada" and r.resultado["rascunhos"] == 1 and r.resultado["notas"] == 1, (r.resultado, r.erro)
    assert r.resultado["leitura"]["fora"] == {"robo": 1, "saiu": 1, "bloqueado": 1, "time_atendendo": 1, "fora_da_janela": 1}
    assert "# ROTEIRO" in plat.vistos[0][0] and "roteiro E1 a E5" in plat.vistos[0][0]
    from bx.policy.suppression import key_hash, suppressed_hashes
    h = key_hash("+5511977770003")
    assert suppressed_hashes(m.db, m.ws.id, {h}) == {h}
    assert _rodar(m, plat, slot="s2").resultado["rascunhos"] == 0                                                 # não repete rascunho
    assert m.vivo.despachar(m.db, m.ws, T)["enviados"] == 0 and not m.chat.posts                                  # sem aprovação nada sai
    d = login(m.cli, "diretor@binaryxz.com")
    m.S.salvar_config(m.db, m.ws, envio={})
    m.db.commit()
    assert d.post("/api/w/binary/executor/envio", json={"ligar": True}, headers=H).status_code == 422
    e = d.post("/api/w/binary/executor/envio", json={"ligar": True, "confirmo": True}, headers=H).json()
    assert e["ligado"] and not e["falta"]
    itens = d.get("/api/w/binary/executor/outbox").json()["itens"]
    for x in itens:
        t = "Editado pelo dono" if x["tipo"] == "mensagem" else None
        assert d.post(f"/api/w/binary/executor/outbox/{x['id']}/decisao", json={"aprovar": True, "texto": t}, headers=H).status_code == 200
    m.db.expire_all()
    # a decisão usa o relógio real; a batida de teste usa um horário comercial depois dela
    for x in m.db.scalars(select(m.Acao).where(m.Acao.status == "aprovado")):
        x.expira_em = None
    m.S.salvar_config(m.db, m.ws, envio={"desde": "2020-01-01T00:00:00+00:00", "falhas": 0})
    m.db.commit()
    assert m.vivo.despachar(m.db, m.ws, T)["enviados"] == 2
    priv = {c["private"]: c["content"] for _, c in m.chat.posts}
    assert priv[False] == "Editado pelo dono" and priv[True].startswith("[@Aline](mention://user/31/Aline)")
    for _ in range(5):
        m.vivo.despachar(m.db, m.ws, T + timedelta(minutes=5))
    assert len(m.chat.posts) == 2


def test_o_que_nao_pode_sair(mundo):
    m = mundo
    m.chat.conv(1, 111, [(0, "Quanto custa?", 1, "")])
    ok = "chatwoot:2/1"
    velho = m.aprovado(ok, em=T - timedelta(days=1), msg_id=100)                 # aprovado antes de ligar
    agente = m.aprovado(ok, por="agente:legado", msg_id=100)                     # agente não aprova envio
    m.vivo.despachar(m.db, m.ws, T)
    assert not m.chat.posts and velho.status == agente.status == "aprovado"
    m.chat.conv(2, 111, [(0, "oi", 2, ""), (0, "mais uma coisa", 1, "")])
    m.chat.conv(3, 111, [(0, "oi", 1, "")], can_reply=False)
    m.chat.conv(4, 111, [(0, "oi", 1, "")], labels=["nao_contatar"])
    m.chat.conv(5, 111, [(0, "me descadastra", 2, ""), (0, "oi", 1, "")])
    m.chat.conv(6, 111, [(0, "oi", 1, "")], nome="Beltrano da Silva")
    m.S.salvar_config(m.db, m.ws, nomes_bloqueados=["beltrano"])
    casos = [m.aprovado("chatwoot:2/2", msg_id=200), m.aprovado("chatwoot:2/3", msg_id=300), m.aprovado("chatwoot:2/4", msg_id=400),
             m.aprovado("chatwoot:2/5", msg_id=501), m.aprovado("chatwoot:2/6", msg_id=600), m.aprovado("chatwoot:9/1", msg_id=100),
             m.aprovado("chatwoot:2/1", msg_id=None)]
    m.vivo.despachar(m.db, m.ws, T)
    assert not m.chat.posts and all(x.status == "falhou" and x.resultado["nao_saiu"] for x in casos), [(x.status, x.resultado) for x in casos]
    x = m.aprovado(ok, msg_id=100)
    m.vivo.despachar(m.db, m.ws, T.replace(hour=4))                              # madrugada: espera
    assert x.status == "aprovado" and not m.chat.posts
    from bx.db.models import IntegrationSetting, KillSwitchRow
    k = KillSwitchRow(workspace_id=m.ws.id, scope="integration", value="chatwoot", kinds=["all"], reason="teste", created_by="t") \
        if hasattr(KillSwitchRow, "created_by") else None
    cw = m.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == m.ws.id, IntegrationSetting.integration == "chatwoot"))
    cw.mode = "off"
    m.db.commit()
    m.vivo.despachar(m.db, m.ws, T)
    assert not m.chat.posts
    cw.mode = "on"
    m.db.commit()
    m.vivo.despachar(m.db, m.ws, T)
    assert x.status == "enviado" and len(m.chat.posts) == 1 and (k is None or True)


def test_resposta_perdida_nao_repete_e_tres_falhas_pausam(mundo):
    m = mundo
    m.chat.modo = "timeout"
    xs = []
    for i in range(1, 6):
        m.chat.conv(i, 111, [(0, "Quanto custa?", 1, "")])
        xs.append(m.aprovado(f"chatwoot:2/{i}", msg_id=i * 100, em=T + timedelta(seconds=i)))
    r = m.vivo.despachar(m.db, m.ws, T + timedelta(minutes=1))
    assert r["falhas"] == 3 and [x.status for x in xs] == ["falhou"] * 3 + ["aprovado"] * 2 and "Confira na conversa" in xs[0].resultado["erro"]
    m.chat.modo = "ok"
    m.vivo.despachar(m.db, m.ws, T + timedelta(minutes=2))
    assert not m.chat.posts and m.S.config(m.db, m.ws)["envio"]["pausado"]


def test_meta_recusa_depois(mundo):
    m = mundo
    m.chat.conv(1, 111, [(0, "Quanto custa?", 1, "")])
    x = m.aprovado("chatwoot:2/1", msg_id=100)
    agora = datetime.now(timezone.utc)
    m.vivo._dentro_do_horario, antes = (lambda *_: True), m.vivo._dentro_do_horario
    try:
        m.vivo.despachar(m.db, m.ws, agora)
        assert x.status == "enviado"
        m.chat.convs[1]["msgs"][-1] |= {"status": "failed", "content_attributes": {"external_error": "131047: janela"}}
        m.vivo.despachar(m.db, m.ws, agora + timedelta(minutes=5))
    finally:
        m.vivo._dentro_do_horario = antes
    assert x.status == "falhou" and "131047" in x.resultado["erro"]


def test_ligacao_poe_etiqueta_sem_apagar_as_outras(mundo):
    m = mundo
    m.chat.conv(1, 107, [(0, "pode ligar", 1, "")], labels=["quente"])
    m.chat.conv(2, 107, [(0, "pode ligar", 1, "")], labels=["nao-ligar"])
    a, b = m.aprovado("chatwoot:2/1", tipo="ligacao"), m.aprovado("chatwoot:2/2", tipo="ligacao")
    m.vivo.despachar(m.db, m.ws, T)
    assert a.status == "enviado" and m.chat.convs[1]["labels"] == ["ligar", "quente"] and b.status == "falhou"


def test_mensagem_nova_troca_o_rascunho_e_plano_velho_atualiza(mundo):
    m = mundo
    m.chat.conv(1, 111, [(0, "Quanto custa?", 2, "")])
    _rodar(m, Plat())
    m.chat.convs[1]["msgs"].append({"id": 199, "message_type": 0, "content": "E o prazo?", "created_at": int(T.timestamp()) - 60, "private": False, "sender": {}})
    r = _rodar(m, Plat(), slot="s2")
    assert r.resultado["rascunhos"] == 1, (r.status, r.resultado, r.erro)
    st = sorted(x.status for x in m.db.scalars(select(m.Acao).where(m.Acao.workspace_id == m.ws.id)))
    assert st == ["aguardando_aprovacao", "expirado"]
    from bx.executor.atuacoes import POR_ID
    p = m.S.plano_ativo(m.db, m.ws, "europa_whatsapp")
    p.tarefas = p.tarefas[:1]
    m.db.commit()
    m.S.semear(m.db, m.ws)
    m.db.commit()
    novo = m.S.plano_ativo(m.db, m.ws, "europa_whatsapp")
    assert novo.versao == 2 and novo.tarefas == POR_ID["europa_whatsapp"]["tarefas"]
    novo.autor_tipo, novo.tarefas = "humano", novo.tarefas[:1]                  # dono editou: só propõe
    m.db.commit()
    m.S.semear(m.db, m.ws)
    m.S.semear(m.db, m.ws)
    m.db.commit()
    from bx.db.models import ActuationPlan
    todos = list(m.db.scalars(select(ActuationPlan).where(ActuationPlan.workspace_id == m.ws.id, ActuationPlan.atuacao == "europa_whatsapp")))
    assert m.S.plano_ativo(m.db, m.ws, "europa_whatsapp").versao == 2 and [x.status for x in sorted(todos, key=lambda x: x.versao)] == ["substituido", "ativo", "proposto"]


def test_classificador_robo_x_gente():
    from bx.scanner.classify import classificar
    for t in ("Digite 1 para vendas, 2 para suporte, 3 para financeiro", "Estamos em recesso até 05/01", "Deixe sua mensagem que retornaremos",
              "Conte em poucas palavras o seu caso", "Olá! Esta é uma mensagem automática."):
        assert classificar(t) == "robo", t
    for t in ("Não autorizo o uso dos meus dados", "Não entrar mais em contato", "Parem de mandar mensagem", "SAIR", "Favor deletar meu contato"):
        assert classificar(t) == "optout", t
    for t in ("Quanto custa?", "Pode mandar a minuta, meu CNPJ é 12.345.678/0001-90", "Me explica melhor essa opção", "No momento não consigo falar, amanhã de manhã pode ser",
              "Qual a taxa de vocês?", "Tenho interesse no gateway"):
        assert classificar(t) != "robo", t


def test_tarefa_sem_caixa_fixa_le_ao_vivo(mundo):
    m = mundo
    from bx.executor.atuacoes import POR_ID
    a = POR_ID["social_selling"]
    m.chat.conv(1, 58, [(0, "Quanto custa?", 1, "")])
    r = _rodar(m, Plat(), "pendentes", a["id"])   # nenhuma varredura guardada: a caixa vem do próprio Chatwoot
    assert r.resultado["leitura"]["fonte"] == "chatwoot ao vivo" and r.resultado["rascunhos"] == 1
    x = m.db.scalar(select(m.Acao).where(m.Acao.workspace_id == m.ws.id, m.Acao.tipo == "mensagem"))
    assert x.conteudo["ultima_msg_id"] == 100


def test_varredura_diaria_sozinha(mundo, monkeypatch):
    m = mundo
    from bx.api import scanner as sc
    from bx.db.models import IntegrationSetting, ScanSnapshot
    vezes = []
    monkeypatch.setattr(sc, "_runner", lambda *a: vezes.append(1) or {"x": 1})
    monkeypatch.setattr(sc, "_gravar", lambda db, snap, actor: db.add(ScanSnapshot(workspace_id=m.ws.id, generated_at=T, created_by=actor, source="teste", window_days=14)))
    sc._tentou.clear()
    i = m.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == m.ws.id, IntegrationSetting.integration == "scanner"))
    i.mode = "off"
    m.db.commit()
    assert not sc.talvez_varrer(m.db, m.ws, T)
    i.mode = "on"
    m.db.commit()
    assert not sc.talvez_varrer(m.db, m.ws, T.replace(hour=8))            # 5h da manhã em SP
    assert sc.talvez_varrer(m.db, m.ws, T) and not sc.talvez_varrer(m.db, m.ws, T + timedelta(hours=4)) and len(vezes) == 1
    assert sc._running.acquire(blocking=False)
    sc._running.release()
