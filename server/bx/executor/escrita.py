"""O que vai para a IA que escreve mensagens, e as travas do que ela devolve.

A rotina completa continua na tela e manda no sistema; aqui sai dela só o que serve para ESCREVER (roteiro, preço, tom,
objeções). Comando de script, lista em arquivo e teto de disparo não ajudam a escrever e deixavam cada rascunho com
minutos de espera. As travas são fixas: não dependem de a IA obedecer."""
from __future__ import annotations

import re
import unicodedata

LIMITE_ROTINA, LIMITE_REGRAS = 2600, 1100
_TEC = re.compile(r"\.(py|sh|txt|jsonl?|csv|env|md|html)\b|PASTA|SCRIPTS|Cron|TETO|LOTE|pgrep|Graph API|health_status|/<id>|set -a|"
                  r"notifica[cç][aã]o push|nota privada|NOTA PRIVADA|webhook|HTTP \d|success:|env_|broadcasts?|rodada das|listar ao|"
                  r"list[aá]?r? ao Gabriel|avisar o Gabriel|Fireflies|\b1310\d\d|\bdisparos?\b|medir_|sincronizar_|gerar_|verificar_|fila_|"
                  r"enriquecer|atualizar_|rascunhar_|contacts/|conv_origem|suggest_time|placar|relat[oó]rio|nome de exibi|OK do Gabriel|lead MQL|"
                  r"limbo|hor[aá]rio ocupado|a nota leva|PDF da conversa|caixas? \d+|Nome:|sugest[aã]o", re.I)
_UTIL = re.compile(r"\bE[1-6]\b|roteiro|pre[cç]o|R\$|€|golpe|\bbets?\b|recusa|sem interesse|recupera|proposta|hor[aá]rio|reuni[aã]o|ingl[eê]s|"
                   r"\btom\b|assina|modelos|negativo|interesse|valor|obje[cç]|pergunta|etapa|nunca|n[aã]o (repet|confirm|recome)|responda|"
                   r"parcel|escopo|mensagem personalizada|continuar onde", re.I)


def _n(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t)


# o roteiro de etapas costuma vir no meio de uma frase cheia de comando: sai daqui antes do filtro
_ETAPAS = re.compile(r"E1\b[^\n]{10,900}?E5\b[^\n(→;.]{0,60}")
# a agenda antiga oferecia dois horários reais; aqui não há agenda, e pedir isso faz a IA inventar
_AGENDA_ANTIGA = re.compile(r"(\+ ?)?(E5 )?(com )?(dois hor[aá]rios|DUAS DATAS)( concretas)?( do suggest_time)?", re.I)


def _sem_agenda(t: str) -> str:
    return _AGENDA_ANTIGA.sub(lambda m: (m[1] or "") + (m[2] or "") + "convite para a reunião de 20 min, perguntando o melhor período"
                              if m[2] else "perguntando o melhor período", t)


def _frases(texto: str):
    texto = re.sub(r"\(([^()]*)\)", lambda m: "" if _TEC.search(m[1]) else m[0], texto)
    texto = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    for linha in texto.splitlines():
        if "· dias " in linha:       # linha de agenda do plano; a regra de cada caixa já vai no pedido dela
            continue
        linha = linha.strip(" -*>#\t")
        for f in re.split(r"(?<=[.;!?])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕ0-9\"])", linha):
            if f.strip():
                yield f.strip()


def rotina_curta(texto: str, limite: int = LIMITE_ROTINA) -> str:
    """Rotina curta (escrita pelo dono na tela) vai inteira; a longa vira só as frases que orientam a escrita."""
    texto = (texto or "").strip()
    if len(texto) <= limite:
        return texto
    out, vistos, n = [], set(), 0
    m = _ETAPAS.search(texto)
    if m:
        out.append("- ETAPAS, nesta ordem, uma por mensagem: " + _sem_agenda(m[0]).strip())
        n = len(out[0])
    for f in _frases(_sem_agenda(texto)):
        k = _n(f)[:80]
        if k in vistos or len(f) < 12 or _TEC.search(f) or not _UTIL.search(f):
            continue
        if n + len(f) + 3 > limite:
            continue
        vistos.add(k)
        out.append("- " + f)
        n += len(f) + 3
    return "\n".join(out) if n >= 200 else texto[:limite]


def regras_curtas(aprendizados, limite: int = LIMITE_REGRAS) -> str:
    """Aprendizados que orientam resposta. Aberturas de disparo e travas de envio ficam no sistema, não no pedido."""
    ordem = {"regra_dono": 0, "instrucao": 0, "falhou": 1, "funcionou": 2}
    out, n = [], 0
    for a in sorted((x for x in aprendizados if not x.tipo.startswith("mensagem_") and x.tipo != "trava"), key=lambda x: ordem.get(x.tipo, 1)):
        t = _sem_agenda(a.texto.strip())
        if _TEC.search(t) or re.search(r"\d ?%|\benvios\b|medir", t) or n + len(t) + 4 > limite:   # número de campanha não ensina a responder
            continue
        out.append(f"- {'NÃO FUNCIONOU: ' if a.tipo == 'falhou' else ''}{t}")
        n += len(t) + 4
    return "\n".join(out)


FIM = ("LIMITES, valem acima de tudo: você NÃO tem acesso a agenda, banco, contrato nem sistema. Não cite dia nem hora de reunião: "
       "pergunte o melhor período e diga que envia as opções. Não confirme pagamento, contrato, liberação nem prazo. Só cite preço que "
       "esteja no roteiro. Se não souber, diga que vai verificar. Responda só com a mensagem, sem explicação.")

# dinheiro, contrato e jurídico: quem confere é gente; a IA não redige
_HUMANO = re.compile(r"\b(pagamento|paguei|pago|pix|comprovante|boleto|nota fiscal|estorno|reembolso|devolucao|contrato|assinatura|"
                     r"assinei|advogad\w+|procon|juridic\w+|processo judicial|refund|invoice|paid|payment (sent|made|done)|contract|lawyer)\b")
_VENDA = re.compile(r"\b(gateway|solucao|plataforma|sistema|meio|meios|link|maquininha|maquina|app|quanto custa|quero (criar|montar|lancar|abrir))\b")
_INGLES = re.compile(r"\b(the|you|your|please|payment|thanks|hello|contract|we|is|have)\b")


def assunto_humano(ultima: str) -> bool:
    t = _n(ultima)
    m = _HUMANO.search(t)
    if not m:
        return False
    # "quero um gateway de pagamento" é venda; "fiz o pagamento" não é
    return not (m[1] in ("pagamento", "pix", "boleto") and _VENDA.search(t))


def resposta_neutra(ultima: str) -> str:
    if len(_INGLES.findall(_n(ultima))) >= 2:
        return "Thanks for letting me know! I'll check this with the person in charge and get back to you here."
    return "Obrigada pelo aviso! Vou verificar com o responsável e te retorno por aqui."


_HORA = re.compile(r"\b(\d{1,2}) ?(?:h|hs|hrs|horas)\b|\b(\d{1,2}):\d{2}\b|\b(\d{1,2}) ?(?:am|pm)\b|\bas (\d{1,2})\b")
_DIA = re.compile(r"\b(amanha|depois de amanha|hoje|segunda|terca|quarta|quinta|sexta|sabado|domingo|tomorrow|today|monday|tuesday|"
                  r"wednesday|thursday|friday)\b")
_AGENDA = re.compile(r"\b(reuniao|agend\w+|horario|disponib\w+|disponivel|conversa|call|meeting|schedule|available|slot|marcar|especialista)\b")
_CONFIRMA = re.compile(r"\b(pagamento|pix|transferencia|baixa|contrato|deposito|payment|contract)\b[^.!?]{0,50}\b(confirmad|recebid|identificad|"
                       r"aprovad|liberad|compensad|confirmed|received|approved)|\bconfirmado aqui\b|\b(reuniao|call|meeting)\b[^.!?]{0,30}\b(confirmad|"
                       r"agendad|marcad|confirmed|booked|scheduled)|\b(liberar|liberacao)\b[^.!?]{0,40}\b(servico|acesso|conta)\b")
_MARCA = re.compile(r"\b(confirm\w*|marcad[oa]|marcar\w*|agendad[oa]|agendar\w*|schedul\w*|combinad[oa]|fechad[oa]|te espero|nos vemos|ate (amanha|la)|"
                    r"confirmed|booked|see you)\b")
_DATA = re.compile(r"\b\d{1,2}/\d{1,2}\b")
_URL = re.compile(r"(?:https?://|www\.)[^\s)>\]]+", re.I)
_PAGAR = re.compile(r"\bchave pix\b|\bpix (para|e|eh|:)|\bpara (pagamento|assinatura)\b|\bdados bancarios\b|\bagencia\b.{0,20}\bconta\b|"
                    r"\b(iban|bank details|for signature)\b")
_VALOR = re.compile(r"(?:r\$|€|us\$|\$)\s*([\d.,]+)")


AGENDA = "marca ou oferece dia ou hora de reunião, e isso quem confirma é o time"


def resposta_agenda(ultima: str) -> str:
    """Quando a IA insiste em marcar: a resposta segura, igual para todos, e o time confirma o horário."""
    if len(_INGLES.findall(_n(ultima))) >= 2:
        return "Great, thank you! I'll check the calendar and get back to you here with the confirmation."
    return "Perfeito, obrigada! Vou verificar a agenda e já te retorno por aqui com a confirmação."


def limpar(texto: str) -> str:
    """Negrito do WhatsApp é um asterisco só; título e aspas em volta saem."""
    t = re.sub(r"\*\*(.+?)\*\*", r"*\1*", (texto or "").strip())
    t = re.sub(r"^#+\s*", "", t, flags=re.M)
    return t[1:-1].strip() if len(t) > 2 and t[0] == t[-1] == '"' else t


def problema(texto: str, conversa: str, fontes: str) -> str | None:
    """Por que este rascunho não pode ir para a fila (None = pode). `conversa` e `fontes` são o que a IA recebeu."""
    t, h = _n(texto), _n(conversa)
    if _CONFIRMA.search(t):
        return "confirma pagamento, contrato, liberação ou reunião"
    if _PAGAR.search(t):
        return "passa dado de pagamento ou assinatura"
    if any(u.rstrip(".,;") not in fontes for u in _URL.findall(texto)):       # só link que está no roteiro
        return "manda um link que não está no roteiro"
    if _MARCA.search(t) and (_HORA.search(t) or _DIA.search(t) or _DATA.search(t)):
        return AGENDA
    horas = {next(x for x in m.groups() if x) for m in _HORA.finditer(t)}
    horas_ok = {next(x for x in m.groups() if x) for m in _HORA.finditer(h)}
    if _AGENDA.search(t) and (horas - horas_ok or {m[1] for m in _DIA.finditer(t)} - {m[1] for m in _DIA.finditer(h)}):
        return AGENDA
    base = {re.sub(r"\D", "", v) for v in _VALOR.findall(_n(fontes) + " " + h)}
    base |= {re.sub(r"\D", "", v) for v in _VALOR.findall((fontes + conversa).lower())}
    if any(re.sub(r"\D", "", v) not in base for v in _VALOR.findall(texto.lower()) if re.sub(r"\D", "", v)):
        return "cita um valor que não está no roteiro"
    return None
