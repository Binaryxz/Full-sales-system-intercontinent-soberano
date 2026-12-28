"""Leitura do histórico que o dono importa por vertical.

Aceita: exportação de conversa do WhatsApp (.txt), planilha (.csv/.xlsx) de mensagens ou de totais por dia,
JSON (conversas do Chatwoot, snapshot do scanner, totais por dia ou placar A/B de variantes), diário de
experimentos em Markdown (.md, um dia por arquivo) e .zip com qualquer mistura disso.
Devolve conversas normalizadas e totais diários; não grava nada. Telefone/e-mail são mascarados no texto.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from bx.executor.binaryplat import mascarar

MAX_ARQUIVOS_ZIP = 5000
MAX_MSGS_CONVERSA = 400

OPTOUT = re.compile(r"\b(sair|parar|pare|stop|unsubscribe|remover|remova|descadastr|nao (tenho|quero) interesse|"
                    r"nao me (mande|envie)|nao quero|not interested|remove me|bloque)", re.I)
POSITIVO = re.compile(r"\b(sim|quero|tenho interesse|pode (ser|mandar|enviar)|vamos|bora|agendar|agenda|marcar|reuniao|horario|"
                      r"me (liga|ligue|chama)|manda|envia|como funciona|quanto custa|valor|preco|proposta|yes|sure|interested|"
                      r"let'?s|book|call me|tell me more)\b", re.I)
CONVERSAO = re.compile(r"(reuniao (marcada|agendada|confirmada)|agendad[oa]|confirmad[oa] (para|pra)|meet\.google|zoom\.us|calendly|"
                       r"cal\.com|teams\.microsoft|contrato (assinado|enviado)|assinatura|pagamento (feito|realizado)|comprovante|"
                       r"fechad[oa]|proposta aceita|meeting (booked|confirmed)|signed)", re.I)

_WA = re.compile(r"^\[?(\d{1,4})[/.-](\d{1,2})[/.-](\d{2,4}),?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp]\.?\s?[Mm]\.?)?\]?\s*(?:-\s*)?"
                 r"([^:]{1,80}?):\s(.*)$")
_WA_SIS = re.compile(r"^\[?\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4},?\s+\d{1,2}:\d{2}")

TEXTO = {"texto", "mensagem", "message", "content", "conteudo", "body", "msg", "text"}
DATA = {"data", "date", "dia", "created_at", "timestamp", "datetime", "data_hora", "enviado_em", "sent_at", "hora", "quando"}
CONV = {"conversa", "conversation_id", "conversa_id", "chat", "chat_id", "contato", "contact", "telefone", "phone", "numero",
        "wa_id", "lead", "email", "contact_id", "conversation"}
DIR = {"direcao", "direction", "tipo", "message_type", "de", "from", "remetente", "sender", "autor", "author", "origem", "sender_type"}
NOME = {"nome", "name", "contato_nome", "contact_name", "lead_nome"}
ENTRADA = {"in", "incoming", "inbound", "recebida", "recebido", "0", "contato", "contact", "lead", "cliente", "customer"}
SAIDA = {"out", "outgoing", "outbound", "enviada", "enviado", "1", "nos", "nós", "agent", "agente", "user", "template", "bot",
         "agentbot", "atendente", "sdr", "empresa"}
SINONIMOS = {"disparos": {"disparos", "enviadas", "enviados", "envios", "sent", "mensagens_enviadas"},
             "respostas": {"respostas", "replies", "respondidas", "responderam"},
             "reunioes": {"reunioes", "reuniao", "meetings", "agendamentos", "agendadas", "calls_booked"},
             "conversoes": {"conversoes", "vendas", "deals", "fechamentos", "contratos", "clientes"},
             "ligacoes": {"ligacoes", "calls", "chamadas"}, "optout": {"optout", "optouts", "opt_out", "opt_outs", "sair", "descadastros"},
             "leads": {"leads", "novos_leads", "contatos_novos"}, "followups": {"followups", "follow_ups", "fups"},
             "falhas": {"falhas", "failed", "erros"}, "optins": {"optins", "opt_ins", "opt_in"},
             "minutas": {"minutas", "cnpjs", "cnpj_recebidos"}}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", norm(s)).strip("_")[:60]


def chave_versao(texto: str, contato: str | None = None) -> str:
    """Mesma mensagem com nome/número/link diferentes vira a mesma versão."""
    t = norm(texto)
    for parte in norm(contato or "").split():
        if len(parte) > 2:
            t = re.sub(rf"\b{re.escape(parte)}\b", "", t)
    t = re.sub(r"https?://\S+|\S+@\S+|\d+", "", t)
    t = re.sub(r"[^a-z ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()[:220]
    return hashlib.sha256(t.encode()).hexdigest()


@dataclass
class Msg:
    t: datetime
    de: str          # nos | contato
    texto: str
    autor: str | None = None


@dataclass
class Conversa:
    chave: str
    canal: str
    contato: str | None
    msgs: list[Msg] = field(default_factory=list)


@dataclass
class Lote:
    conversas: list[Conversa] = field(default_factory=list)
    totais: dict[str, dict[str, float]] = field(default_factory=dict)   # dia -> metrica -> valor
    avisos: list[str] = field(default_factory=list)
    arquivos: int = 0
    # placar A/B já agregado: {etapa, chave, texto, enviadas, positivas, respostas, ativo}
    placar: list[dict] = field(default_factory=list)


# ------------------------------------------------------------------ datas
def _data(v, formato: str = "dmy") -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, (int, float)):
        x = float(v)
        if x > 1e11:
            x /= 1000
        if x > 1e8:
            return datetime.fromtimestamp(x, timezone.utc)
        if 20000 < x < 80000:  # número de série do Excel
            return datetime(1899, 12, 30, tzinfo=timezone.utc) + timedelta(days=x)
        return None
    s = str(v).strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    m = re.match(r"(\d{1,4})[/.-](\d{1,2})[/.-](\d{2,4})(?:[ ,T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if not m:
        return None
    a, b, c = int(m[1]), int(m[2]), int(m[3])
    if a > 31:
        y, mo, d = a, b, c
    else:
        y = c + 2000 if c < 100 else c
        d, mo = (a, b) if formato == "dmy" or a > 12 else (b, a)
        if mo > 12:
            d, mo = mo, d
    try:
        return datetime(y, mo, d, int(m[4] or 0), int(m[5] or 0), int(m[6] or 0), tzinfo=timezone.utc)
    except ValueError:
        return None


# ------------------------------------------------------------------ WhatsApp .txt
def _contato_do_arquivo(nome: str) -> str | None:
    base = re.sub(r"\.txt$", "", nome.rsplit("/", 1)[-1], flags=re.I)
    m = re.search(r"(?:conversa do whatsapp com|whatsapp chat with|whatsapp chat -|chat de whatsapp con|whatsapp-chat mit)\s+(.+)$", base, re.I)
    return (m[1] if m else base).strip() or None


def whatsapp_txt(nome: str, texto: str, meus: set[str], formato: str = "dmy") -> Conversa | None:
    contato = _contato_do_arquivo(nome)
    msgs: list[Msg] = []
    for linha in texto.replace("\u200e", "").replace("\u202f", " ").splitlines():
        m = _WA.match(linha)
        if m:
            a, b, c = m[1], m[2], m[3]
            hora = int(m[4])
            if m[7] and m[7][0].lower() == "p" and hora < 12:
                hora += 12
            if m[7] and m[7][0].lower() == "a" and hora == 12:
                hora = 0
            t = _data(f"{a}/{b}/{c} {hora}:{m[5]}:{m[6] or 0}", formato)
            if t is None:
                continue
            msgs.append(Msg(t, "", m[9].strip(), m[8].strip()))
        elif msgs and not _WA_SIS.match(linha):
            msgs[-1].texto += "\n" + linha
    msgs = [x for x in msgs if x.texto and not re.match(r"^<(m[ií]dia oculta|media omitted)>$", x.texto, re.I)]
    if not msgs:
        return None
    autores = {x.autor for x in msgs}
    meus_n = {norm(n) for n in meus}
    for x in msgs:
        if meus_n:
            x.de = "nos" if norm(x.autor or "") in meus_n else "contato"
        elif contato and len(autores) > 1:
            x.de = "contato" if norm(x.autor or "") == norm(contato) else "nos"
        else:
            x.de = "nos" if x.autor == msgs[0].autor else "contato"
    if contato is None or norm(contato) in meus_n:
        contato = next((x.autor for x in msgs if x.de == "contato"), contato)
    return Conversa(_hash("wa", contato or nome, msgs[0].t.isoformat()), "whatsapp", contato, msgs[:MAX_MSGS_CONVERSA])


def _hash(*p: str) -> str:
    return hashlib.sha256("|".join(p).encode()).hexdigest()


# ------------------------------------------------------------------ planilhas
def _linhas_csv(b: bytes) -> list[dict]:
    t = b.decode("utf-8-sig", errors="replace")
    try:
        dial = csv.Sniffer().sniff(t[:5000], delimiters=",;\t|")
    except csv.Error:
        dial = csv.excel
    return list(csv.DictReader(io.StringIO(t), dialect=dial))


def _linhas_xlsx(b: bytes) -> list[dict]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    out: list[dict] = []
    for ws in wb.worksheets:
        it = ws.iter_rows(values_only=True)
        cab = next(it, None)
        if not cab:
            continue
        cab = [str(c or f"col{i}") for i, c in enumerate(cab)]
        for r in it:
            if any(v not in (None, "") for v in r):
                out.append(dict(zip(cab, r)))
    return out


def _col(cols: dict[str, str], nomes: set[str]) -> str | None:
    return next((orig for s, orig in cols.items() if s in nomes), None)


def _num(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("%", "")
    s = s.replace(".", "").replace(",", ".") if re.match(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$", s) else s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def tabela(linhas: list[dict], lote: Lote, meus: set[str], fonte: str, formato: str = "dmy") -> None:
    if not linhas:
        return
    cols = {_slug(k): k for k in linhas[0].keys()}
    ctexto, cdata, cconv, cdir, cnome = (_col(cols, TEXTO), _col(cols, DATA), _col(cols, CONV), _col(cols, DIR), _col(cols, NOME))
    if ctexto and cdata:
        meus_n = {norm(n) for n in meus}
        convs: dict[str, Conversa] = {}
        for r in linhas:
            t = _data(r.get(cdata), formato)
            txt = str(r.get(ctexto) or "").strip()
            if t is None or not txt:
                continue
            ref = str(r.get(cconv) or "sem-id") if cconv else "planilha"
            d = norm(str(r.get(cdir) or "")) if cdir else ""
            de = "contato" if d in ENTRADA else "nos" if d in SAIDA else ("nos" if meus_n and d in meus_n else "contato" if meus_n else "nos")
            c = convs.setdefault(ref, Conversa(_hash(fonte, ref), "whatsapp", str(r.get(cnome) or "") or None))
            c.msgs.append(Msg(t, de, txt, str(r.get(cdir)) if cdir else None))
        for c in convs.values():
            c.msgs.sort(key=lambda m: m.t)
            c.msgs = c.msgs[:MAX_MSGS_CONVERSA]
            lote.conversas.append(c)
        return
    if cdata:
        mapa = {}
        for s, orig in cols.items():
            if orig == cdata:
                continue
            mapa[orig] = next((m for m, sin in SINONIMOS.items() if s in sin), s)
        n = 0
        for r in linhas:
            t = _data(r.get(cdata), formato)
            if t is None:
                continue
            dia = t.strftime("%Y-%m-%d")
            for orig, met in mapa.items():
                v = _num(r.get(orig))
                if v is not None:
                    lote.totais.setdefault(dia, {})
                    lote.totais[dia][met] = lote.totais[dia].get(met, 0) + v
                    n += 1
        if not n:
            lote.avisos.append(f"{fonte}: nenhuma coluna numérica por dia")
        return
    lote.avisos.append(f"{fonte}: não achei coluna de data (data/date/dia/created_at)")


# ------------------------------------------------------------------ diário em Markdown
_DIA_MD = re.compile(r"(\d{4}-\d{2}-\d{2})")
_IND_MD = re.compile(r"^\s*[-*]\s*([A-Za-zÀ-ú_ ]{2,40}?)\s*:\s*([\d.,]+)\s*$")


def diario_md(nome: str, texto: str, lote: Lote) -> None:
    """Diário de experimentos (um dia): '- enviados: 75', '- respostas: 2'... vira totais do dia. Tabelas são ignoradas."""
    cab = next((l for l in texto.splitlines() if l.strip()), "")
    m = _DIA_MD.search(cab) or re.search(r"^\s*[-*]\s*data\s*:\s*(\d{4}-\d{2}-\d{2})", texto, re.M | re.I) or _DIA_MD.search(nome)
    if not m:
        lote.avisos.append(f"{nome}: diário sem data (AAAA-MM-DD no título ou no nome)")
        return
    dia, n = m.group(1), 0
    for linha in texto.splitlines():
        mm = _IND_MD.match(linha)
        if not mm:
            continue
        chave = _slug(mm.group(1))
        if chave in ("data", "dia"):
            continue
        v = _num(mm.group(2))
        if v is None:
            continue
        met = next((k for k, sin in SINONIMOS.items() if chave in sin), chave)
        lote.totais.setdefault(dia, {})
        lote.totais[dia][met] = lote.totais[dia].get(met, 0) + v
        n += 1
    if not n:
        lote.avisos.append(f"{nome}: nenhum indicador '- nome: número' no diário")


# ------------------------------------------------------------------ placar A/B (variantes já contadas)
def _placar(nome: str, d: dict, lote: Lote) -> bool:
    """{'adv': [{'id','env','pos','neg','txt','ativo'}], 'cont': [...]} → uma etapa por segmento."""
    achou = False
    for seg, itens in d.items():
        if seg.startswith("_") or not isinstance(itens, list):
            continue
        for x in itens:
            if not (isinstance(x, dict) and x.get("id") and ("env" in x or "enviadas" in x) and (x.get("txt") or x.get("texto"))):
                continue
            env = int(_num(x.get("env", x.get("enviadas"))) or 0)
            pos = int(_num(x.get("pos", x.get("positivas"))) or 0)
            neg = int(_num(x.get("neg", x.get("negativas"))) or 0)
            lote.placar.append({"etapa": f"abertura_{_slug(seg)}"[:30], "chave": f"ab:{_slug(str(x['id']))}", "id": str(x["id"])[:60],
                                "texto": mascarar(str(x.get("txt") or x.get("texto")))[:4000], "enviadas": env, "positivas": pos,
                                "respostas": pos + neg, "ativo": x.get("ativo", True) is not False})
            achou = True
    return achou


# ------------------------------------------------------------------ JSON
def _json(nome: str, d, lote: Lote, meus: set[str], formato: str) -> None:
    if isinstance(d, dict) and _placar(nome, d, lote):
        return
    if isinstance(d, dict) and "accounts" in d and "conversations" in d:   # snapshot do scanner
        for c in d["conversations"]:
            msgs = [Msg(_data(m.get("t") or m.get("em")) or datetime.now(timezone.utc), "nos" if m.get("de") == "nos" else "contato",
                        str(m.get("texto") or "")) for m in c.get("historico") or [] if m.get("texto")]
            if msgs:
                lote.conversas.append(Conversa(_hash("cw", str(c.get("account_id")), str(c.get("id"))), "whatsapp", c.get("contato"), msgs))
        return
    itens = d.get("conversations") or d.get("data") or d.get("payload") if isinstance(d, dict) else d
    if not isinstance(itens, list):
        lote.avisos.append(f"{nome}: JSON sem lista de conversas ou de dias")
        return
    if itens and isinstance(itens[0], dict) and "messages" in itens[0]:   # Chatwoot
        for c in itens:
            msgs = []
            for m in c.get("messages") or []:
                if m.get("message_type") not in (0, 1, "incoming", "outgoing") or not m.get("content") or m.get("private"):
                    continue
                t = _data(m.get("created_at"))
                if t:
                    msgs.append(Msg(t, "contato" if m.get("message_type") in (0, "incoming") else "nos", str(m["content"])))
            msgs.sort(key=lambda x: x.t)
            if msgs:
                snd = ((c.get("meta") or {}).get("sender") or {})
                lote.conversas.append(Conversa(_hash("cw", str(c.get("account_id", "")), str(c.get("id"))),
                                               str(c.get("channel") or "whatsapp").lower()[:30], snd.get("name"), msgs[:MAX_MSGS_CONVERSA]))
        return
    tabela([x for x in itens if isinstance(x, dict)], lote, meus, nome, formato)


# ------------------------------------------------------------------ entrada
def ler(nome: str, dados: bytes, meus: set[str] | None = None, formato: str = "dmy", lote: Lote | None = None) -> Lote:
    lote = lote or Lote()
    meus = meus or set()
    n = nome.lower()
    lote.arquivos += 1
    try:
        if n.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(dados)) as z:
                membros = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
                for i in membros[:MAX_ARQUIVOS_ZIP]:
                    if i.file_size > 50 * 1024 * 1024 or not re.search(r"\.(txt|csv|xlsx|json|md)$", i.filename, re.I):
                        continue
                    ler(i.filename if not i.filename.lower().endswith("_chat.txt") else nome[:-4] + ".txt", z.read(i), meus, formato, lote)
                if len(membros) > MAX_ARQUIVOS_ZIP:
                    lote.avisos.append(f"{nome}: só os primeiros {MAX_ARQUIVOS_ZIP} arquivos")
        elif n.endswith(".txt"):
            c = whatsapp_txt(nome, dados.decode("utf-8", errors="replace"), meus, formato)
            if c:
                lote.conversas.append(c)
            else:
                lote.avisos.append(f"{nome}: não parece exportação de conversa do WhatsApp")
        elif n.endswith(".md"):
            diario_md(nome, dados.decode("utf-8", errors="replace"), lote)
        elif n.endswith(".csv"):
            tabela(_linhas_csv(dados), lote, meus, nome, formato)
        elif n.endswith((".xlsx", ".xlsm")):
            tabela(_linhas_xlsx(dados), lote, meus, nome, formato)
        elif n.endswith(".json"):
            _json(nome, json.loads(dados.decode("utf-8-sig")), lote, meus, formato)
        else:
            lote.avisos.append(f"{nome}: formato não suportado (use .txt, .md, .csv, .xlsx, .json ou .zip)")
    except Exception as e:  # arquivo ruim não derruba o lote
        lote.avisos.append(f"{nome}: erro ao ler ({type(e).__name__})")
    return lote


# ------------------------------------------------------------------ análise de uma conversa
@dataclass
class Analise:
    iniciada_por: str
    abertura: str | None
    followup: str | None
    primeira_resposta: str | None
    respondeu: bool
    positivo: bool
    converteu: bool
    optout: bool
    dia: str
    hora: int


def analisar(c: Conversa) -> Analise:
    ms = sorted(c.msgs, key=lambda m: m.t)
    ini = ms[0].de
    p_nos = next((i for i, m in enumerate(ms) if m.de == "nos"), None)
    abertura = ms[p_nos].texto if (ini == "nos" and p_nos is not None) else None
    followup = None
    if ini == "nos" and p_nos is not None:
        prox = next((m for m in ms[p_nos + 1:] if m.de == "contato" or m.t - ms[p_nos].t > timedelta(hours=12)), None)
        if prox is not None and prox.de == "nos":
            followup = prox.texto
    primeira_resposta = ms[p_nos].texto if (ini == "contato" and p_nos is not None) else None
    depois = ms[p_nos + 1:] if (ini == "nos" and p_nos is not None) else ms
    do_contato = [m for m in depois if m.de == "contato"]
    txt_contato = norm(" ".join(m.texto for m in do_contato))
    optout = bool(OPTOUT.search(txt_contato))
    tudo = norm(" ".join(m.texto for m in ms))
    base = ms[p_nos] if p_nos is not None else ms[0]
    return Analise(ini, abertura, followup, primeira_resposta, bool(do_contato) if ini == "nos" else True,
                   bool(POSITIVO.search(txt_contato)) and not optout, bool(CONVERSAO.search(tudo)) and not optout, optout,
                   base.t.strftime("%Y-%m-%d"), base.t.hour)


def mascarar_msgs(c: Conversa) -> list[dict]:
    return [{"t": m.t.isoformat(), "de": m.de, "texto": mascarar(m.texto)[:4000]} for m in sorted(c.msgs, key=lambda m: m.t)]
