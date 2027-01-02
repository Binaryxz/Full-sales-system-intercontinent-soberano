"""Classificação de mensagens recebidas: robô, opt-out, reclamação, positivo, negativo, pergunta, humano."""
from __future__ import annotations

import re
import unicodedata

_AUTO = [
    r"agradece(mos)? (o |pelo |seu |sua |por )", r"agradecemos (o |seu |sua |pelo |por )",
    r"obrigad[oa] (pelo|por) (seu |o )?contato", r"nao (estamos|estou) disponive",
    r"(fora do|nosso|de) horario de (atendimento|expediente)", r"horario de atendimento",
    r"(digite|selecione|escolha|informe|indique)( abaixo)? (o |a |uma |um )?(numero|opcao|opcoes|departamento|setor|area)",
    r"opcao (invalida|valida)", r"(falta|ausencia) de (interacao|atividade)", r"nao houve interacao",
    r"avali(a|e|ar) (seu|o|nosso) atendimento", r"tempo de resposta expirou",
    r"encerr(o|ar|amos|ando) (este|o|esse|seu) atendimento", r"foi um prazer atender", r"sua mensagem chegou",
    r"recebi sua mensagem", r"resposta automatica", r"grande volume de mensage",
    r"(estou|estamos) (aqui para|lhe|te) (ajudar|auxiliar|encaminhando)", r"encaminhando para", r"atenderemos",
    r"(digite|informe)( abaixo)? (o )?seu (nome|cpf|cnpj|e-?mail)", r"seu nome completo", r"em que (podemos|posso) (te |lhe )?ajud",
    r"(atendimento|chamado) (foi )?(finalizado|encerrado|concluido|iniciado)", r"protocolo", r"pesquisa de satisfacao",
    r"assistente virtual", r"atendente virtual", r"seja (muito )?bem[- ]?vind",
    r"em breve (iremos|retornaremos|responderemos|entraremos|um de nossos|voce sera|lhe )",
    r"(retornaremos|retornarei|responderemos|responderei|entraremos em contato) (assim que|o mais breve|em breve)",
    r"aguarde (um momento|que|,)", r"em instantes", r"(este|esse) numero (esta|foi) desativado",
    r"nossos canais de atendimento", r"nosso novo numero", r"fora do escritorio", r"expediente",
    r"como (podemos|posso) (te |lhe )?ajud", r"fila de atendimento", r"(selecionar|escolher) um setor",
    r"recebemos sua (solicitacao|mensagem)", r"durante o horario comercial", r"this message is unavailable",
    r"posso (te|lhe) ajudar\W*$", r"assistente d[oa] ", r"como posso te ajudar hoje",
    r"thank you for (contacting|your message)", r"out of (the )?office", r"we will (get back|reply)",
    r"automatic reply|auto-?reply|abwesenheit", r"business hours",
    # padrões vistos na operação da Core (dez/2026)
    r"(digite|responda|tecle|aperte) \W?\d", r"digite sair|responda pular", r"breve relato do seu caso", r"em poucas palavras",
    r"nao consegui abrir esse tipo de conte", r"nao (uso|utilizo) mais esse numero", r"nao realizamos atendimentos? via whats",
    r"(em|de) recesso", r"recesso forense", r"estou de ferias", r"vou encerrar nossa conversa", r"aqui e a nossa recep",
    r"somente enviar audio", r"deixe (seu recado|sua mensagem)", r"bacana receber seu contato", r"prazer (em )?receber seu contato",
    r"aguarde (alguns|um pou)", r"para adiantarmos", r"para direcionar", r"explicando sua situa", r"retornaremos",
    r"fora do (horario|expediente)", r"mensagem automatica", r"^\W*conectad[oa] com sucesso\W*$",
]
_AUTO_RE = re.compile("|".join(f"(?:{p})" for p in _AUTO))
_MENU = re.compile(r"(?:^|\s)\[?\s?\d\s?\]?\s?[-–).]")
OPTOUT = re.compile(r"(^|:\*?\s*)\s*(sair|sai|pare|parar|stop|unsubscribe|abmelden|remover|nao quero)\b|^.{0,12}\bsair\b|"
                    r"descadastr|nao (me )?(mande|envie)|exclu(a|ir|am)\b.{0,25}(lista|numero|contato|telefone)|"
                    r"remov(a|er|am)\b.{0,25}(lista|numero|contato)|numero nao (pertence|e mais)|"
                    r"nao autorizo|nao (use|usar|usem) (os )?meus dados|nao entr(ar|e|em) (mais )?em contato|delet(a|ar|e|em) (o |os )?meu|"
                    r"parem de|me esquec|me (remov|exclu|retir)|sem o meu consentimento|procon|"
                    r"tira(r)? (meu|o meu) (numero|contato)|bloquear (esse|este|o) numero|remove me|opt.?out")
RECLAMACAO = re.compile(r"\bcu\b|porra|caralho|denunci|golpe|spam|scam|vou (te )?bloquear|onde (vc|voce) viu|"
                        r"nao (mostrei|demonstrei|manifestei|tenho) interesse em nada|nao (fiz|pedi|iniciei) (contato|atendimento)|"
                        r"pessoa errada|numero errado|como (conseguiu|foi q|obteve)|quem (te )?(deu|passou)")
POSITIVO = re.compile(r"^(sim|s|ss|yes|yep|claro|pode|pode sim|manda|envia|quero|tenho interesse|ok|bora|vamos|interessad)\b|"
                      r"\b(tenho interesse|quero saber|me (manda|envia)|pode (mandar|enviar)|gostaria de (saber|entender|conhecer)|"
                      r"qual (o )?(valor|preco)|quanto custa|como funciona|vamos agendar|pode ser|interested|tell me more|send (it|me))\b")
NEGATIVO = re.compile(r"^(nao|no|n)\b|\b(sem interesse|nao tenho interesse|nao preciso|agora nao|ano que vem|not interested|no thanks)\b")
PERGUNTA = re.compile(r"\?|^(quem|qual|como|onde|quando|porque|por que|o que|do que|who|what|how)\b")


def norm(t: str | None) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower().replace("*", "").replace("_", ""))
    return "".join(c for c in t if not unicodedata.combining(c)).strip()


def automatica(t: str) -> bool:
    n = norm(t)
    if not n:
        return False
    if _AUTO_RE.search(n):
        return True
    itens = _MENU.split(n)[1:]
    return len(itens) >= 3 and sum(len(i) for i in itens) / len(itens) < 50


def classificar(t: str | None) -> str:
    """robo | optout | reclamacao | positivo | negativo | pergunta | humano | vazio"""
    n = norm(t)
    if not n:
        return "vazio"
    if RECLAMACAO.search(n):
        return "reclamacao"
    if OPTOUT.search(n):
        return "optout"
    if automatica(t or ""):
        return "robo"
    if NEGATIVO.search(n):
        return "negativo"
    if POSITIVO.search(n):
        return "positivo"
    if PERGUNTA.search(n):
        return "pergunta"
    return "humano"


def abertura(t: str | None) -> str:
    """Impressão digital de uma mensagem de saída: começo normalizado, sem nomes/números variáveis."""
    n = norm(t)
    n = re.sub(r"https?://\S+", "<link>", n)
    n = re.sub(r"\d+", "#", n)
    n = re.sub(r"\s+", " ", n)
    # tira o nome do destinatário no cumprimento ("ola, fulano!" → "ola, <nome>!")
    n = re.sub(r"^(ola|oi|bom dia|boa tarde|boa noite|hello|hi|dear)[ ,]+[^,!\n]{1,40}([,!])", r"\1 <nome>\2", n)
    return n[:90]
