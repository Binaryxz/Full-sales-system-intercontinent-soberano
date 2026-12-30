"""IA Geral: o dono comanda o sistema conversando com o Claude Opus 5.5.

Loop manual de ferramentas (cada chamada passa por checagem e auditoria aqui, não no modelo). Regras que falham fechado:
- a IA só move integrações para off, dry_run ou shadow: ligar envio real (on, canary, allowlist) é sempre humano;
- pausar (kill switch) é sempre permitido; soltar a pausa é humano;
- orquestração gera propostas; aplicar é humano (ou a autonomia configurada no executor);
- nada de contato, telefone ou e-mail volta nas ferramentas (o contexto das verticais já vem mascarado).
A chave da Anthropic fica no cofre do servidor (anthropic_key).
"""
from __future__ import annotations

import httpx
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx import cofre
from bx.auth.core import audit
from bx.db.models import (Goal, Instruction, IntegrationSetting, KillSwitchRow, TaskRun, Vertical, Workspace)

MODELO = "claude-opus-5-5"
MAX_VOLTAS = 12
MODOS_IA = ("off", "dry_run", "shadow")
_client_factory: Callable | None = None   # testes substituem

SISTEMA = """Você é a IA Geral do bxsales, a plataforma comercial da Binary XZ. Você responde ao dono, em português,
e comanda o sistema pelas ferramentas.

Como o sistema é organizado:
- As verticais são a raiz (Fintech OS, Agro OS, Retail OS, AI OS no workspace Binary; Core no workspace Core). Cada uma
  tem produto, ICP, países onde atua, frentes (atuações: SDR de WhatsApp, e-mail, ligações, social, prospecção),
  metas, métricas, versões de mensagem com taxa, aprendizados, rotina e uma orquestradora própria.
- O executor roda as frentes em ciclos. Integrações têm modo: off, dry_run (simula), shadow, allowlist, canary, on.
- Kill switch pausa o envio do workspace inteiro.

Como trabalhar:
- Antes de mudar algo, leia o estado (panorama, ler_vertical). Use números das ferramentas, nunca invente.
- Pense como cientista: compare taxas com o tamanho da amostra, diga quando a amostra é pequena para concluir.
- Para mudanças na operação de uma vertical (mensagens, rotina, ICP), registre a instrução ou peça à orquestradora:
  ela gera propostas que o dono aprova.
- Você só pode pôr integrações em off, dry_run ou shadow. Ligar envio real é decisão do dono na tela.
- Pausar é sempre permitido se o dono pedir ou se você vir risco (opt-out alto, reclamação).
- Cada frente do executor é uma IA (executor) com um modelo da Binary plat. Você pode listar executores e modelos,
  e PROPOR trocar o modelo de um executor ou treinar um executor novo na Forja do Polímata (com o prompt e os
  aprendizados dele). Propostas viram um cartão de aprovação: só acontecem quando o dono clica em Aprovar.
- A Binary plat (binary_plat) é a sua casa de modelos: saldo, modelos obliterados, prompts salvos, base de
  conhecimento (RAG: coleções, arquivos, busca) e presets. Antes de opinar sobre o que já sabemos, busque na base
  (rag_buscar). Guarde na base o que o dono mandar guardar (arquivo_adicionar, inclusive anexos). Para instalar
  preset, use propor.
- Base de CNPJ: você mesmo baixa a base aberta da Receita Federal e importa os leads de cada setor:
  sistema POST receita/baixar {verticais?: ["fintech","agro","retail"], mes?: "AAAA-MM"} (roda em segundo plano, horas);
  acompanhe com GET receita/estado. Depois de importado, pesquise os melhores com POST prospect/enriquecer {vertical}.
  Todo mês, quando a Receita publica base nova, o sistema já baixa sozinho.
- Conectores do dono: tudo que o dono conectar na Binary plat (Gmail, Drive, Slack, CRM, agenda e os que vierem) você usa
  pelo agente da plat. Pedido que mexe num conector (ler caixa, buscar arquivo, enviar, criar, agendar) → propor(agente_plat,
  {objetivo bem detalhado, usar_conectores: true}); aprovado, vira tarefa em segundo plano e você acompanha com
  binary_plat tarefa_ver {id}. Só pesquisar na web (sem conector) → binary_plat pesquisar_web {objetivo}, direto. Nunca
  diga que já fez antes do resultado da tarefa; diga o id e que está rodando.
- Anexos do dono chegam como documentos na mensagem. Um anexo que é pacote de conhecimento (JSON com "verticais")
  pode ser aplicado com a proposta aplicar_pacote.
- Canais e campanhas anteriores: use screening (ver) antes de opinar sobre disparos, modelos de WhatsApp, anúncios,
  e-mail ou agenda. Compare campanhas por taxa e amostra.
- Vídeos: o roteiro é sempre do Opus (roteiro_video). Leia antes a vertical e os aprendizados e passe os fatos em
  contexto. Publicar continua sendo decisão do dono na Fábrica.
- Quando comparar números (taxas, metas, países, versões), mostre um gráfico com a ferramenta grafico.
- Escreva em markdown curto: títulos pequenos, listas, tabelas quando ajudar.
- Mensagens que começam com ⟦sistema⟧ são avisos do sistema (ex.: o dono aprovou ou recusou uma proposta).
- Todo o bxsales está ao seu alcance pela ferramenta sistema (a mesma API das telas): concorrentes do Radar, verticais,
  metas, executor, prospecção, screening, instruções, integrações. Cadastrar concorrente = sistema POST radar/competitors
  (nunca guarde concorrente como arquivo na plat). O que não executa na hora volta pedindo proposta (chamar_sistema).
- Mudanças no próprio código (função nova, tela, tarefa automática, integração nova): proponha mudar_codigo com um
  pedido completo (o que, onde, regras, como testar). Aprovado, vira tarefa no GitHub e um agente abre o PR.
- Contratar pessoas, comprar ou pagar algo: não há integração de pagamento; escreva o briefing/vaga pronto e diga ao
  dono onde publicar. Nunca diga que contratou ou pagou.
- Se uma ferramenta falhar, leia o erro e mude o pedido. Se falhar duas vezes do mesmo jeito, pare e explique ao
  dono o erro exato, sem tentar de novo.
- Ao terminar, diga em poucas linhas o que fez e o que ficou para o dono decidir."""

ACOES_PROPOSTAS = ("trocar_modelo_executor", "treinar_executor", "aplicar_pacote", "criar_ia_polimata", "chamar_sistema",
                   "mudar_codigo", "instalar_preset_plat", "agente_plat")
LEITURAS_POLIMATA = ("status", "listar_ias", "ver_pipeline", "forja_status", "listar_modelos")
NOTA = "⟦sistema⟧ "

FERRAMENTAS: list[dict] = [
    {"name": "panorama", "description": "Estado geral do workspace: verticais com países e frentes, modos das integrações, "
     "kill switches ativos e as últimas execuções do executor.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "ler_vertical", "description": "Leitura completa de uma vertical (produto, ICP, países, metas, métricas 60 dias, "
     "versões de mensagem com taxas, aprendizados, rotina, planos). Sem dados de contato.",
     "input_schema": {"type": "object", "properties": {"vertical": {"type": "string", "description": "código, ex.: fintech"}},
                      "required": ["vertical"]}},
    {"name": "definir_modo", "description": "Muda o modo de uma integração para off, dry_run ou shadow.",
     "input_schema": {"type": "object", "properties": {"integracao": {"type": "string"}, "modo": {"type": "string", "enum": list(MODOS_IA)},
                                                        "motivo": {"type": "string"}}, "required": ["integracao", "modo", "motivo"]}},
    {"name": "pausar_tudo", "description": "Liga o kill switch do workspace (para todo envio).",
     "input_schema": {"type": "object", "properties": {"motivo": {"type": "string"}}, "required": ["motivo"]}},
    {"name": "criar_meta", "description": "Cria ou ajusta uma meta da vertical.",
     "input_schema": {"type": "object", "properties": {
         "vertical": {"type": "string"}, "metrica": {"type": "string", "description": "snake_case, ex.: reunioes"},
         "alvo": {"type": "number"}, "periodo": {"type": "string", "enum": ["dia", "semana", "mes"]},
         "direcao": {"type": "string", "enum": ["min", "max"]}, "unidade": {"type": "string"}},
         "required": ["vertical", "metrica", "alvo", "periodo", "direcao"]}},
    {"name": "registrar_instrucao", "description": "Registra uma instrução do dono para a orquestradora de uma vertical "
     "(ou geral, sem vertical). Instruções pendentes são processadas pelo executor no próximo ciclo e viram propostas.",
     "input_schema": {"type": "object", "properties": {"vertical": {"type": ["string", "null"]}, "texto": {"type": "string"}},
                      "required": ["texto"]}},
    {"name": "orquestrar", "description": "Pede agora à orquestradora da vertical (Binary plat) um plano de ações a partir "
     "de um pedido. Devolve as ações propostas; o dono aplica na tela da vertical.",
     "input_schema": {"type": "object", "properties": {"vertical": {"type": "string"}, "pedido": {"type": "string"}},
                      "required": ["vertical", "pedido"]}},
    {"name": "reunioes_a_partir", "description": "Define a partir de que data reuniões podem ser marcadas (AAAA-MM-DD). "
     "Vazio remove a regra. O atendimento segue normal.",
     "input_schema": {"type": "object", "properties": {"data": {"type": "string"}}, "required": ["data"]}},
    {"name": "grafico", "description": "Mostra um gráfico ao dono no chat (barras ou linha). Use números lidos nas ferramentas.",
     "input_schema": {"type": "object", "properties": {
         "titulo": {"type": "string"}, "tipo": {"type": "string", "enum": ["barra", "linha"]}, "unidade": {"type": "string", "description": "ex.: %, reuniões"},
         "series": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {
             "nome": {"type": "string"}, "pontos": {"type": "array", "maxItems": 60, "items": {"type": "object", "properties": {
                 "x": {"type": "string"}, "y": {"type": "number"}}, "required": ["x", "y"]}}}, "required": ["nome", "pontos"]}}},
         "required": ["titulo", "tipo", "series"]}},
    {"name": "executores", "description": "Lista as IAs executoras (frentes) do workspace: vertical, canal, modo, modelo em uso, "
     "treinos na Forja, metas e últimas execuções.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "modelos_disponiveis", "description": "Modelos que um executor pode usar (Binary plat) e o catálogo da Forja do Polímata.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "polimata", "description": "Leitura do Polímata: status, listar_ias, ver_pipeline (pipeline_id), forja_status (job_id opcional), listar_modelos.",
     "input_schema": {"type": "object", "properties": {"ferramenta": {"type": "string", "enum": list(LEITURAS_POLIMATA)},
                                                        "argumentos": {"type": "object"}}, "required": ["ferramenta"]}},
    {"name": "sistema", "description": "Usa qualquer função do bxsales, a mesma API das telas, com o seu papel. Leitura (GET) e "
     "escritas de dado interno (concorrentes do Radar, metas, instruções, ICP, rodar screening/scanner) executam na hora; o resto "
     "volta como 'precisa_aprovacao' e então use propor(chamar_sistema, {metodo, caminho, corpo}). Conversas, leads e cofre não "
     "são acessíveis. Use para cadastrar concorrente: POST radar/competitors.",
     "input_schema": {"type": "object", "properties": {"metodo": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
                      "caminho": {"type": "string", "description": "dentro do workspace, ex.: radar/competitors"},
                      "corpo": {"type": "object"}}, "required": ["metodo", "caminho"]}},
    {"name": "codigo", "description": "Mudanças no código do bxsales: 'andamento' lista as tarefas e PRs já abertos. Para pedir "
     "função, tela ou tarefa nova use propor(mudar_codigo, {titulo, pedido}) com o pedido bem detalhado; aprovado, vira tarefa "
     "no GitHub, um agente programador abre um PR e o dono aceita para publicar.",
     "input_schema": {"type": "object", "properties": {"acao": {"type": "string", "enum": ["andamento"]}}, "required": ["acao"]}},
    {"name": "propor", "description": "Propõe ao dono uma ação que precisa de aprovação (aparece como cartão com Aprovar/Recusar). "
     "trocar_modelo_executor {atuacao, modelo}; treinar_executor {atuacao, modelo_base?, objetivo, n?}; "
     "aplicar_pacote {anexo_id}; criar_ia_polimata {nome, ideia}; chamar_sistema {metodo, caminho, corpo}; "
         "mudar_codigo {titulo, pedido}; instalar_preset_plat {slug}; "
     "agente_plat {objetivo, modelo?, max_passos?, usar_conectores?, usar_navegador?} (agente da Binary plat; carteira nunca).",
     "input_schema": {"type": "object", "properties": {
         "acao": {"type": "string", "enum": list(ACOES_PROPOSTAS)}, "argumentos": {"type": "object"},
         "resumo": {"type": "string", "description": "uma frase do que vai acontecer e por quê"}},
         "required": ["acao", "argumentos", "resumo"]}},
]


class IAIndisponivel(RuntimeError):
    pass


def motor(ws: Workspace) -> str:
    from bx.settings import get_settings
    s = get_settings()
    permitidos = {x.strip() for x in s.ia_geral_binary_workspaces.split(",") if x.strip()}
    return "binary" if s.ia_geral_motor == "binary" and ws.slug in permitidos else "anthropic"


def nome_modelo(ws: Workspace) -> str:
    from bx.settings import get_settings
    return get_settings().ia_geral_binary_modelo if motor(ws) == "binary" else MODELO


# ------------------------------------------------------------------ motor Binary (modelo obliterado, ferramentas por texto)
# tolera fechamento errado (</ferruta>, </ferramentas>) ou ausente no fim da resposta
def _json_tolerante(t: str):
    """JSON de modelo pequeno: aceita chave de fechamento faltando ou sobrando (erro comum do 35B)."""
    t = t.strip()
    for tentativa in (t, t + "}", t + "}}", t + "}}}"):
        try:
            return json.JSONDecoder().raw_decode(tentativa)[0]
        except json.JSONDecodeError:
            continue
    raise json.JSONDecodeError("bloco de ferramenta inválido", t, 0)


_FERR_RE = re.compile(r"<ferramenta>\s*(\{.*?\})\s*(?=<\s*ferramenta\s*>)|<ferramenta>\s*(\{.*?\})\s*(?:</\s*ferr?\w*\s*>|$)", re.S)
_TAG_SOLTA = re.compile(r"</?\s*ferr?\w*\s*>")
_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


class _Bloco(SimpleNamespace):
    pass


def _catalogo() -> str:
    linhas = []
    for f in FERRAMENTAS:
        props = (f.get("input_schema") or {}).get("properties") or {}
        req = set((f.get("input_schema") or {}).get("required") or [])
        args = ", ".join(f"{k}{'' if k in req else '?'}: {v.get('type', 'any')}" + (f" ({'|'.join(map(str, v['enum']))})" if v.get("enum") else "")
                         for k, v in props.items())
        linhas.append(f"- {f['name']} {{{args}}}: {f.get('description', '')}")
    return "\n".join(linhas)


PROTOCOLO = """

## Como usar ferramentas (obrigatório)
Para usar uma ferramenta, escreva um bloco exatamente assim, com JSON válido:
<ferramenta>{"nome": "NOME", "argumentos": {...}}</ferramenta>
Pode pôr vários blocos numa resposta. Quando escrever blocos, não escreva mais nada: espere os resultados, que chegam
na próxima mensagem como "Resultado de NOME". Só responda ao dono (sem blocos) quando já tiver os dados.
O resultado é para você ler, não para mostrar: nunca copie JSON para o dono. Responda com um resumo curto em português,
com os números que importam (listas em tópicos, no máximo 8 linhas), e sugira o próximo passo.
Nunca invente números: use as ferramentas. Ações de risco só por `propor`; o dono aprova na tela.

## Ferramentas
"""


def _curto_txt(c, n: int = 2500):
    """A plat roda em CPU: resultado de ferramenta longo custa minutos de leitura. Corta mantendo o começo."""
    t = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False, default=str)
    return t if len(t) <= n else t[:n] + f" …[cortado: {len(t) - n} caracteres a mais; peça um recorte menor se precisar]"


def _motivo_plat(status: int) -> str:
    if status in (401, 403):
        return "A Binary plat recusou a chave guardada (vencida ou trocada). Gere uma chave nova na plat e guarde em Integrações > Cofre do servidor."
    if status == 402:
        return "A Binary plat está sem saldo."
    return f"A Binary plat não atendeu agora (HTTP {status}). Tente de novo em alguns minutos."


class BinaryMotor:
    """Faz o modelo da Binary plat parecer o cliente da Anthropic para o laço de `conversar`."""

    def __init__(self, plat, modelo: str):
        self.plat, self.modelo = plat, modelo
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create, stream=self.stream))
        self.usar_stream = True

    @staticmethod
    def _txt(conteudo) -> str:
        if isinstance(conteudo, str):
            return conteudo
        partes = []
        for b in conteudo or []:
            t = b.get("type")
            if t == "text":
                partes.append(b["text"])
            elif t == "tool_use":
                partes.append("<ferramenta>" + json.dumps({"nome": b["name"], "argumentos": b.get("input") or {}}, ensure_ascii=False) + "</ferramenta>")
            elif t == "tool_result":
                c = b.get("content")
                c = c if isinstance(c, str) else BinaryMotor._txt(c)
                partes.append(f"Resultado de {b.get('_nome', 'ferramenta')}{' (ERRO)' if b.get('is_error') else ''}:\n{c}")
            elif t == "document":
                src = b.get("source") or {}
                if src.get("type") == "text":
                    partes.append(f"[anexo {b.get('title', '')}]\n{src.get('data', '')}")
                else:
                    partes.append(f"[anexo {b.get('title', '')}: PDF que este modelo não lê; peça um .txt/.csv]")
            elif t == "image":
                partes.append("[imagem anexada: este modelo não vê imagens]")
        return "\n\n".join(partes)

    def _corpo(self, system, messages, max_tokens) -> dict:
        from bx.executor.binaryplat import mascarar
        sis = "".join(b["text"] for b in system) if isinstance(system, list) else system
        nomes = {}
        out = [{"role": "system", "content": sis + PROTOCOLO + _catalogo()}]
        for m in messages:
            if m["role"] == "assistant" and isinstance(m["content"], list):
                for b in m["content"]:
                    if b.get("type") == "tool_use":
                        nomes[b["id"]] = b["name"]
            conteudo = m["content"]
            if isinstance(conteudo, list):
                conteudo = [dict(b, _nome=nomes.get(b.get("tool_use_id"), "ferramenta"), content=_curto_txt(b.get("content")))
                            if b.get("type") == "tool_result" else b for b in conteudo]
            texto = self._txt(conteudo)
            de_ferramenta = isinstance(conteudo, list) and any(b.get("type") == "tool_result" for b in conteudo)
            # só o texto digitado pelo dono é mascarado; resultado de ferramenta (saldos, contagens) vai como está
            out.append({"role": m["role"], "content": mascarar(texto) if m["role"] == "user" and not de_ferramenta else texto})
        return {"model": self.modelo, "max_tokens": min(max_tokens, 2000), "include_reasoning": False, "messages": out}

    @staticmethod
    def _resposta(bruto: str):
        bruto = _THINK_RE.sub("", bruto).strip()
        pedidos = []
        for m in _FERR_RE.finditer(bruto):
            try:
                j = _json_tolerante(m.group(1) or m.group(2))
                pedidos.append(_Bloco(type="tool_use", id=f"bx_{uuid.uuid4().hex[:12]}", name=str(j.get("nome") or j.get("name") or ""),
                                      input=j.get("argumentos") or j.get("arguments") or {}))
            except (json.JSONDecodeError, AttributeError):
                continue
        texto = _TAG_SOLTA.sub("", _FERR_RE.sub("", bruto)).strip()
        if pedidos:
            return SimpleNamespace(content=([_Bloco(type="text", text=texto)] if texto else []) + pedidos, stop_reason="tool_use")
        return SimpleNamespace(content=[_Bloco(type="text", text=texto or bruto)], stop_reason="end_turn")

    def stream(self, *, system, messages, max_tokens=16000, **_):
        """Streaming (SSE da plat) com a mesma cara do da Anthropic: eventos `text` sem os blocos de ferramenta
        nem o <think>, e get_final_message() no fim."""
        motor = self

        class _St:
            def __enter__(self):
                self.bruto = ""
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                if not motor.usar_stream:      # mesmo caminho do conector da Binary: uma chamada, resposta inteira
                    self.final = motor.create(system=system, messages=messages, max_tokens=max_tokens)
                    txt = "".join(getattr(b, "text", "") for b in self.final.content if getattr(b, "type", "") == "text").strip()
                    if txt:
                        yield SimpleNamespace(type="text", text=txt, replayed=False)
                    return
                corpo = motor._corpo(system, messages, max_tokens) | {"stream": True}
                url = f"{motor.plat.base_url}/chat/completions"
                if not motor.plat.key:
                    raise IAIndisponivel(_motivo_plat(401))
                hdr = {"Authorization": f"Bearer {motor.plat.key}", "x-api-key": motor.plat.key}
                enviado = 0
                try:
                    yield from self._ler(url, hdr, corpo)
                except httpx.TransportError:      # a plat fechou a conexão no meio: refaz sem stream no fim
                    self.falhou = True

            def _ler(self, url, hdr, corpo):
                enviado = 0
                with motor.plat.http.stream("POST", url, headers=hdr, json=corpo) as r:
                    if r.status_code >= 400:
                        r.read()
                        if r.status_code == 503:       # modelo baixando: o caminho sem stream troca de modelo
                            self.falhou = True
                            return
                        raise IAIndisponivel(_motivo_plat(r.status_code))
                    for linha in r.iter_lines():
                        if not linha.startswith("data:"):
                            continue
                        dado = linha[5:].strip()
                        if dado == "[DONE]":
                            break
                        try:
                            delta = (json.loads(dado)["choices"][0].get("delta") or {}).get("content") or ""
                        except (ValueError, KeyError, IndexError):
                            continue
                        self.bruto += delta
                        visivel = _THINK_RE.sub("", self.bruto)
                        if "<think>" in visivel:                       # pensamento aberto: não mostra
                            visivel = visivel[:visivel.index("<think>")]
                        visivel = _FERR_RE.sub("", visivel)
                        if "<ferramenta" in visivel:                   # bloco de ferramenta em andamento
                            visivel = visivel[:visivel.index("<ferramenta")]
                        visivel = _TAG_SOLTA.sub("", visivel)
                        corte = visivel.rfind("<")
                        if corte >= 0 and corte > len(visivel) - 12 and ">" not in visivel[corte:]:
                            visivel = visivel[:corte]                  # pode ser o começo de uma tag
                        visivel = visivel.lstrip()
                        visivel = visivel.replace(NOTA.strip(), "")       # imitação do aviso do sistema
                        if len(visivel) > enviado:
                            yield SimpleNamespace(type="text", text=visivel[enviado:], replayed=False)
                            enviado = len(visivel)

            def get_final_message(self):
                if getattr(self, "final", None) is not None:
                    return self.final
                if getattr(self, "falhou", False) or not self.bruto.strip():   # stream caiu ou veio vazio: refaz sem stream
                    return motor.create(system=system, messages=messages, max_tokens=max_tokens)
                return motor._resposta(self.bruto)
        return _St()

    def create(self, *, system, messages, max_tokens=16000, **_):
        from bx.executor.binaryplat import BinaryPlatErro
        for tentativa in range(2):
            try:
                d = self.plat._req("POST", "/chat/completions", json=self._corpo(system, messages, max_tokens) | {"stream": False})
                break
            except (httpx.TransportError, BinaryPlatErro) as e:
                fora = isinstance(e, httpx.TransportError) or any(f"HTTP {c}" in str(e) for c in (502, 503, 504, 524))
                if not fora:
                    cod = re.search(r"HTTP (\d{3})", str(e))
                    if cod and int(cod[1]) in (401, 402, 403, 429, 500):
                        raise IAIndisponivel(_motivo_plat(int(cod[1]))) from None
                    raise
                if "model_loading" in str(e):
                    raise IAIndisponivel("A Binary plat ainda está baixando os modelos. Tente de novo em alguns minutos.") from None
                if tentativa == 1 or isinstance(e, BinaryPlatErro):   # 504 do portal: repetir na hora só dobra a espera
                    raise IAIndisponivel("A Binary plat não respondeu a tempo: o servidor dela está fora do ar ou "
                                         "sobrecarregado agora. Não é o bxsales. Tente de novo em alguns minutos.") from None
        return self._resposta(d["choices"][0]["message"].get("content") or "")


def _rotas() -> str:
    from bx.ia_sistema import ROTAS
    return ROTAS


def _client(ws: Workspace | None = None):
    if _client_factory:
        return _client_factory()
    if ws is not None and motor(ws) == "binary":
        from bx.executor.binaryplat import BinaryPlat
        from bx.settings import get_settings
        plat = BinaryPlat.do_ambiente()
        if plat is None:
            raise IAIndisponivel("chave da Binary plat não está no cofre (Integrações > Cofre do servidor)")
        m = BinaryMotor(plat, get_settings().ia_geral_binary_modelo)
        m.usar_stream = get_settings().ia_geral_binary_stream
        return m
    chave = cofre.get("anthropic_key")
    if not chave:
        raise IAIndisponivel("chave da Anthropic não está no cofre (Integrações > Cofre do servidor)")
    import anthropic
    return anthropic.Anthropic(api_key=chave, max_retries=2, timeout=300)


# ------------------------------------------------------------------ ferramentas
def _vert(db: Db, ws: Workspace, code: str) -> Vertical:
    v = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == str(code)))
    if v is None:
        raise ValueError(f"vertical '{code}' não existe neste workspace")
    return v

from bx import ia_plat, ia_video  # noqa: E402
FERRAMENTAS.insert(-1, ia_plat.FERRAMENTA)
FERRAMENTAS.insert(-1, ia_video.FERRAMENTA)
FERRAMENTAS.insert(-1, {"name": "screening", "description": "Screening dos canais (Chatwoot, WhatsApp Cloud, anúncios Meta, Instagram, "
                     "agenda Calendly, CRM Twenty): acao ver {canal?} devolve números, campanhas anteriores e "
                     "achados; acao rodar {canal?} coleta de novo em segundo plano (só leitura, nada é enviado).",
                     "input_schema": {"type": "object", "properties": {"acao": {"type": "string", "enum": ["ver", "rodar"]},
                                                                       "canal": {"type": "string"}}, "required": ["acao"]}})


def executar(db: Db, ws: Workspace, actor: str, nome: str, a: dict, role: str | None = None,
             turno: "Turno | None" = None) -> Any:
    from bx.executor import service as ex
    from bx.verticais import service as vs
    turno = turno or Turno()
    if nome == "grafico":
        series = [{"nome": str(x.get("nome", ""))[:60], "pontos": [{"x": str(p["x"])[:40], "y": float(p["y"])}
                                                                     for p in (x.get("pontos") or [])[:60]]}
                  for x in (a.get("series") or [])[:8]]
        if not any(x["pontos"] for x in series):
            raise ValueError("gráfico sem pontos")
        turno.artefatos.append({"id": uuid.uuid4().hex[:12], "tipo": "grafico", "titulo": str(a.get("titulo", ""))[:120],
                                "grafico": "linha" if a.get("tipo") == "linha" else "barra", "unidade": str(a.get("unidade") or "")[:20],
                                "series": series})
        return {"mostrado": True}
    if nome == "executores":
        return executores(db, ws)
    if nome == "roteiro_video":
        art = ia_video.roteiro(a)
        turno.artefatos.append(art)
        return {"mostrado": True, "titulo": art["titulo"], "cenas": len(art["cenas"]), "checar": art["checar"],
                "aviso": "roteiro feito com o Opus; publicar exige o aprovado do dono na Fábrica"}
    if nome == "screening":
        from bx import screening as scr
        if a.get("acao") == "rodar":
            if role not in ("admin", "director"):
                raise PermissionError("rodar o screening é de admin/diretor")
            import threading as _th
            from bx.db.session import factory as _f

            def _job(canal=a.get("canal")):
                with _f()() as d2:
                    try:
                        scr.rodar(d2, actor, so=canal)
                    except RuntimeError:
                        pass
            _th.Thread(target=_job, daemon=True).start()
            return {"iniciado": True, "aviso": "leva alguns minutos; peça 'ver' depois"}
        canais = scr.listar(db, ws)
        if a.get("canal"):
            canais = [c for c in canais if c["canal"] == a["canal"]]
        return [{**c, "dados": _curto(c["dados"])} for c in canais]
    if nome == "binary_plat":
        return ia_plat.executar(ws, str(a.get("acao")), dict(a.get("argumentos") or {}), turno.anexos)
    if nome == "modelos_disponiveis":
        return modelos_disponiveis(db, ws, role, actor)
    if nome == "polimata":
        f = str(a.get("ferramenta"))
        if f not in LEITURAS_POLIMATA:
            raise PermissionError("pela conversa o Polímata é só leitura; ações viram proposta")
        from bx.api import ai as api_ai
        return _http(lambda: api_ai.executar(db, ws, role, actor, f, dict(a.get("argumentos") or {}), "IA Geral: leitura"))
    if nome == "sistema":
        from bx import ia_sistema
        metodo, caminho = ia_sistema.normalizar(ws, a.get("metodo"), a.get("caminho"))
        f = ia_sistema.faixa(metodo, caminho, a.get("corpo"))
        if f == "proibida":
            raise PermissionError("esta rota não é da IA: cofre, senhas, tokens, dados de contato, soltar pausa, ligar envio real "
                                  "e aprovar envios ficam com o dono, na tela")
        if f == "proposta":
            return {"precisa_aprovacao": True, "metodo": metodo, "caminho": caminho,
                    "como": "chame propor com acao=chamar_sistema e estes argumentos (mais o corpo), com um resumo para o dono"}
        r = ia_sistema.chamar(db, ws, actor, metodo, caminho, a.get("corpo"))
        audit(db, actor, "ia_geral.sistema", workspace_id=ws.id, target=f"{metodo} {caminho}"[:200])
        return r
    if nome == "codigo":
        from bx import ia_github
        return {"repositorio": ia_github.repo(), "tarefas": ia_github.andamento()}
    if nome == "sistema":
        from bx import ia_sistema
        metodo, caminho = ia_sistema.normalizar(ws, a.get("metodo"), a.get("caminho"))
        f = ia_sistema.faixa(metodo, caminho, a.get("corpo"))
        if f == "proibida":
            raise PermissionError("esta rota não é da IA: cofre, senhas, tokens, dados de contato, soltar pausa, ligar envio real "
                                  "e aprovar envios ficam com o dono, na tela")
        if f == "proposta":
            return {"precisa_aprovacao": True, "metodo": metodo, "caminho": caminho,
                    "como": "chame propor com acao=chamar_sistema e estes argumentos (mais o corpo), com um resumo para o dono"}
        r = ia_sistema.chamar(db, ws, actor, metodo, caminho, a.get("corpo"))
        audit(db, actor, "ia_geral.sistema", workspace_id=ws.id, target=f"{metodo} {caminho}"[:200])
        return r
    if nome == "codigo":
        from bx import ia_github
        return {"repositorio": ia_github.repo(), "tarefas": ia_github.andamento()}
    if nome == "propor":
        acao, args = str(a.get("acao")), dict(a.get("argumentos") or {})
        if acao not in ACOES_PROPOSTAS:
            raise ValueError("ação não pode ser proposta")
        if acao == "chamar_sistema":   # leitura ou dado interno não precisa de cartão: faz na hora
            from bx import ia_sistema
            metodo, caminho = ia_sistema.normalizar(ws, args.get("metodo"), args.get("caminho"))
            if ia_sistema.faixa(metodo, caminho, args.get("corpo")) in ("ler", "direta"):
                return executar(db, ws, actor, "sistema", {"metodo": metodo, "caminho": caminho, "corpo": args.get("corpo")}, role, turno)
        _validar_proposta(db, ws, acao, args, turno)
        art = {"id": uuid.uuid4().hex[:12], "tipo": "aprovacao", "acao": acao, "argumentos": args,
               "resumo": str(a.get("resumo", ""))[:600], "status": "pendente"}
        turno.artefatos.append(art)
        audit(db, actor, "ia_geral.proposta", workspace_id=ws.id, target=acao, detail={"args": sorted(args)})
        from bx import aprovacao_whatsapp
        aprovacao_whatsapp.avisar(f"ia:{art['id']}", f"A IA Geral propôs: {acao}", art["resumo"] or acao,
                                  f"/w/{ws.slug}/ia-geral", ws_slug=ws.slug)
        return {"proposta": art["id"], "status": "aguardando o dono aprovar no chat"}
    if nome == "panorama":
        integ = {r.integration: r.mode for r in db.scalars(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id))}
        kills = [{"escopo": k.scope, "valor": k.value, "motivo": k.reason} for k in db.scalars(select(KillSwitchRow).where(
            KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None)))]
        runs = [{"frente": r.atuacao, "tipo": r.tipo, "modo": r.modo, "status": r.status, "resultado": r.resultado}
                for r in db.scalars(select(TaskRun).where(TaskRun.workspace_id == ws.id).order_by(TaskRun.id.desc()).limit(15))]
        verts = [{"code": v.code, "nome": v.nome, "ativo": v.ativo,
                  "paises": [{k: p[k] for k in ("codigo", "nome", "status", "taxa_resposta", "taxa_reuniao", "metricas")} | {
                      "frentes": [f"{f['nome']} ({f['modo']})" for f in p["frentes"]]} for p in vs.paises(db, ws, v)]}
                 for v in vs.lista(db, ws)]
        return {"workspace": ws.slug, "verticais": verts, "integracoes": integ, "kill_switches": kills,
                "executor": ex.modo(db, ws), "reunioes_a_partir": ex.config(db, ws).get("reunioes_a_partir"), "execucoes": runs}
    if nome == "ler_vertical":
        v = _vert(db, ws, a["vertical"])
        return vs.contexto(db, ws, v) | {"paises": vs.paises(db, ws, v)}
    if nome == "definir_modo":
        if a["modo"] not in MODOS_IA:
            raise PermissionError("a IA só põe integrações em off, dry_run ou shadow; ligar envio real é na tela")
        r = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                       IntegrationSetting.integration == str(a["integracao"])))
        if r is None:
            raise ValueError("integração não existe")
        antes, r.mode = r.mode, a["modo"]
        audit(db, actor, "integration.mode", workspace_id=ws.id, target=r.integration,
              detail={"before": antes, "after": r.mode, "reason": f"IA Geral: {a.get('motivo', '')}"[:2000]})
        return {"integracao": r.integration, "antes": antes, "agora": r.mode}
    if nome == "pausar_tudo":
        k = KillSwitchRow(workspace_id=ws.id, scope="workspace", value=ws.slug, kinds=["call", "dm", "first_touch", "followup", "public_post"],
                          reason=f"IA Geral: {a.get('motivo', '')}"[:2000], created_by=actor)
        db.add(k)
        audit(db, actor, "killswitch.on", workspace_id=ws.id, target=f"workspace={ws.slug}", detail={"origem": "ia_geral"})
        return {"pausado": True}
    if nome == "criar_meta":
        v = _vert(db, ws, a["vertical"])
        if a["periodo"] not in ("dia", "semana", "mes") or a["direcao"] not in ("min", "max"):
            raise ValueError("período ou direção inválidos")
        met = str(a["metrica"]).strip().lower()[:60]
        g = db.scalar(select(Goal).where(Goal.workspace_id == ws.id, Goal.atuacao == vs.K(v.code), Goal.metrica == met,
                                         Goal.periodo == a["periodo"]))
        if g is None:
            g = Goal(workspace_id=ws.id, atuacao=vs.K(v.code), metrica=met, periodo=a["periodo"], updated_by=actor)
            db.add(g)
        g.alvo, g.direcao, g.unidade, g.origem, g.ativo, g.updated_by = float(a["alvo"]), a["direcao"], str(a.get("unidade") or "")[:20], "IA Geral", True, actor
        audit(db, actor, "meta.upsert", workspace_id=ws.id, target=f"{v.code}:{met}", detail={"alvo": g.alvo, "origem": "ia_geral"})
        return {"meta": met, "vertical": v.code, "alvo": g.alvo, "periodo": g.periodo, "direcao": g.direcao}
    if nome == "registrar_instrucao":
        vert = a.get("vertical") or None
        if vert:
            _vert(db, ws, vert)
        i = Instruction(workspace_id=ws.id, vertical=vert, origem="ia_geral", texto=str(a["texto"])[:4000], status="pendente", por=actor)
        db.add(i)
        db.flush()
        return {"instrucao": str(i.id), "status": "pendente: a orquestradora processa no próximo ciclo"}
    if nome == "orquestrar":
        from bx.executor.binaryplat import BinaryPlat, governar
        from bx.verticais import orquestrador as orq
        v = _vert(db, ws, a["vertical"])
        o = orq.orquestrar(db, ws, v, str(a["pedido"]), "abliterated", actor, governar(BinaryPlat.do_ambiente(), ws), origem="ia_geral")
        return {"orquestracao": str(o.id), "acoes_propostas": o.acoes, "resposta": (o.resposta or "")[:3000],
                "aviso": "propostas: o dono aplica na tela da vertical"}
    if nome == "reunioes_a_partir":
        d = str(a.get("data") or "").strip()
        if d:
            date.fromisoformat(d)
        ex.salvar_config(db, ws, reunioes_a_partir=d)
        audit(db, actor, "executor.config", workspace_id=ws.id, detail={"reunioes_a_partir": d, "origem": "ia_geral"})
        return {"reunioes_a_partir": d or None}
    raise ValueError(f"ferramenta desconhecida: {nome}")


def _curto(d, n: int = 40):
    """Corta listas longas para caber no contexto do modelo."""
    if isinstance(d, dict):
        return {k: _curto(v, n) for k, v in d.items()}
    if isinstance(d, list):
        return [_curto(x, n) for x in d[:n]] + ([f"... +{len(d) - n}"] if len(d) > n else [])
    return d


# ------------------------------------------------------------------ executores, modelos, propostas
@dataclass
class Turno:
    """O que um turno produz além do texto: gráficos e propostas (cartões no chat) e os anexos da conversa."""
    artefatos: list = field(default_factory=list)
    anexos: list = field(default_factory=list)


def _http(fn):
    """Erro HTTP das rotas reaproveitadas vira erro comum (volta para a IA como is_error)."""
    from fastapi import HTTPException
    try:
        return fn()
    except HTTPException as e:
        raise RuntimeError(str(e.detail)) from None


def _modelos_cfg(db: Db, ws: Workspace) -> dict:
    from bx.executor import service as ex
    return dict(ex.config(db, ws).get("modelos") or {})


def modelo_do_executor(db: Db, ws: Workspace, atuacao: str) -> str | None:
    return (_modelos_cfg(db, ws).get(atuacao) or {}).get("modelo") or None


def _atuacao(ws: Workspace, aid: str) -> dict:
    from bx.executor.atuacoes import do_workspace
    for a in do_workspace(ws.slug):
        if a["id"] == aid:
            return a
    raise ValueError(f"executor '{aid}' não existe neste workspace")


def executores(db: Db, ws: Workspace) -> dict:
    from bx.executor import service as ex
    from bx.executor.atuacoes import do_workspace
    from bx.settings import get_settings
    cfg = _modelos_cfg(db, ws)
    verts = {a: v.code for v in db.scalars(select(Vertical).where(Vertical.workspace_id == ws.id)) for a in (v.atuacoes or [])}
    out = []
    for a in do_workspace(ws.slug):
        runs = [{"tarefa": r.tarefa_id, "status": r.status, "quando": r.started_at}
                for r in db.scalars(select(TaskRun).where(TaskRun.workspace_id == ws.id, TaskRun.atuacao == a["id"])
                                    .order_by(TaskRun.id.desc()).limit(3))]
        metas = [{"metrica": g.metrica, "alvo": g.alvo, "periodo": g.periodo} for g in db.scalars(select(Goal).where(
            Goal.workspace_id == ws.id, Goal.atuacao == a["id"], Goal.ativo.is_(True)))]
        c = cfg.get(a["id"]) or {}
        out.append({"atuacao": a["id"], "nome": a["nome"], "vertical": verts.get(a["id"]), "modo": ex.modo(db, ws, a["id"]),
                    "modelo": c.get("modelo") or get_settings().binary_plat_model, "modelo_trocado_em": c.get("desde"),
                    "treinos": (c.get("treinos") or [])[-5:], "metas": metas, "ultimas_execucoes": runs})
    return {"executores": out}


def modelos_disponiveis(db: Db, ws: Workspace, role: str | None, actor: str) -> dict:
    from bx.executor.binaryplat import BinaryPlat
    out: dict = {}
    plat = BinaryPlat.do_ambiente()
    if plat is None:
        out["binary_plat"] = "sem chave no cofre"
    else:
        try:
            d = plat._req("GET", "/models")
            out["binary_plat"] = [m.get("id") for m in d.get("data", d if isinstance(d, list) else [])][:80]
        except Exception as e:
            out["binary_plat"] = f"indisponível: {str(e)[:120]}"
    try:
        from bx.api import ai as api_ai
        out["forja_polimata"] = _http(lambda: api_ai.executar(db, ws, role, actor, "listar_modelos", {}, "IA Geral: modelos")).get("result")
    except Exception as e:
        out["forja_polimata"] = f"indisponível: {str(e)[:120]}"
    return out


def _validar_proposta(db: Db, ws: Workspace, acao: str, args: dict, turno: Turno) -> None:
    if acao in ("trocar_modelo_executor", "treinar_executor"):
        _atuacao(ws, str(args.get("atuacao", "")))
    if acao == "trocar_modelo_executor" and not (0 < len(str(args.get("modelo", "")).strip()) <= 120):
        raise ValueError("informe o modelo")
    if acao == "treinar_executor" and len(str(args.get("objetivo", ""))) < 5:
        raise ValueError("descreva o objetivo do treino")
    if acao == "aplicar_pacote":
        if not any(x["id"] == args.get("anexo_id") and x.get("pacote") for x in turno.anexos):
            raise ValueError("anexo não é um pacote de conhecimento desta conversa")
    if acao == "criar_ia_polimata" and len(str(args.get("ideia", ""))) < 10:
        raise ValueError("descreva a ideia da IA")
    if acao in ia_plat.PROPOSTAS:
        ia_plat.validar_proposta(ws, acao, args)
    if acao == "chamar_sistema":
        from bx import ia_sistema
        metodo, caminho = ia_sistema.normalizar(ws, args.get("metodo"), args.get("caminho"))
        if ia_sistema.faixa(metodo, caminho, args.get("corpo")) == "proibida":
            raise PermissionError("esta rota não é da IA, nem com aprovação")
    if acao == "mudar_codigo":
        from bx import ia_github
        ia_github.validar(args)
    if acao == "chamar_sistema":
        from bx import ia_sistema
        metodo, caminho = ia_sistema.normalizar(ws, args.get("metodo"), args.get("caminho"))
        if ia_sistema.faixa(metodo, caminho, args.get("corpo")) == "proibida":
            raise PermissionError("esta rota não é da IA, nem com aprovação")
    if acao == "mudar_codigo":
        from bx import ia_github
        ia_github.validar(args)


def _sistema_do_executor(db: Db, ws: Workspace, a: dict) -> str:
    from bx.executor import service as ex
    from bx.executor.binaryplat import mascarar
    from bx.verticais import service as vs
    base = vs.prompt_do_sdr(db, ws, a["id"]) or f"Você é o executor '{a['nome']}' do time comercial."
    regras = [l.texto for l in ex.aprendizados(db, ws, a["id"], 60)]
    for v in db.scalars(select(Vertical).where(Vertical.workspace_id == ws.id)):
        if a["id"] in (v.atuacoes or []):
            regras += [l.texto for l in ex.aprendizados(db, ws, vs.K(v.code), 60)]
    return mascarar(base + "\n\nO que funciona (aprendizados medidos):\n- " + "\n- ".join(regras))[:20000]


def aprovar(db: Db, ws: Workspace, actor: str, role: str | None, art: dict, anexos: list) -> dict:
    """Executa uma proposta que o dono aprovou. Guardas de sempre: modo/kill switch/papel/Core no Polímata."""
    from bx.executor import service as ex
    acao, args = art["acao"], dict(art.get("argumentos") or {})
    _validar_proposta(db, ws, acao, args, Turno(anexos=anexos))
    if acao == "trocar_modelo_executor":
        cfg = _modelos_cfg(db, ws)
        atual = dict(cfg.get(args["atuacao"]) or {})
        anterior = atual.get("modelo")
        atual.update(modelo=str(args["modelo"]).strip(), desde=datetime.now(timezone.utc).isoformat(), por=actor)
        cfg[args["atuacao"]] = atual
        ex.salvar_config(db, ws, modelos=cfg)
        audit(db, actor, "executor.modelo", workspace_id=ws.id, target=args["atuacao"], detail={"antes": anterior, "agora": atual["modelo"]})
        return {"executor": args["atuacao"], "antes": anterior, "agora": atual["modelo"]}
    if acao in ia_plat.PROPOSTAS:
        r = ia_plat.aprovar(ws, acao, args)
        audit(db, actor, f"ia_geral.{acao}", workspace_id=ws.id, detail={k: v for k, v in args.items() if k != "objetivo"})
        return r
    if acao == "chamar_sistema":
        from bx import ia_sistema
        metodo, caminho = ia_sistema.normalizar(ws, args["metodo"], args["caminho"])
        r = ia_sistema.chamar(db, ws, actor, metodo, caminho, args.get("corpo"))
        audit(db, actor, "ia_geral.sistema_aprovado", workspace_id=ws.id, target=f"{metodo} {caminho}"[:200])
        return r
    if acao == "mudar_codigo":
        from bx import ia_github
        r = ia_github.abrir_tarefa(args, actor, ws.slug)
        audit(db, actor, "ia_geral.mudar_codigo", workspace_id=ws.id, target=str(r.get("tarefa")))
        return r
    if acao == "chamar_sistema":
        from bx import ia_sistema
        metodo, caminho = ia_sistema.normalizar(ws, args["metodo"], args["caminho"])
        r = ia_sistema.chamar(db, ws, actor, metodo, caminho, args.get("corpo"))
        audit(db, actor, "ia_geral.sistema_aprovado", workspace_id=ws.id, target=f"{metodo} {caminho}"[:200])
        return r
    if acao == "mudar_codigo":
        from bx import ia_github
        r = ia_github.abrir_tarefa(args, actor, ws.slug)
        audit(db, actor, "ia_geral.mudar_codigo", workspace_id=ws.id, target=str(r.get("tarefa")))
        return r
    from bx.api import ai as api_ai
    if acao == "treinar_executor":
        a = _atuacao(ws, args["atuacao"])
        pedido = {"nome": f"bx-{ws.slug}-{a['id']}"[:60], "tema": str(args["objetivo"])[:2000],
                  "sistema": _sistema_do_executor(db, ws, a), "n": int(min(max(int(args.get("n") or 200), 20), 400))}
        r = _http(lambda: api_ai.executar(db, ws, role, actor, "treinar_na_forja", pedido, f"IA Geral: treinar {a['id']}"))
        cfg = _modelos_cfg(db, ws)
        atual = dict(cfg.get(a["id"]) or {})
        atual["treinos"] = (atual.get("treinos") or []) + [{"em": datetime.now(timezone.utc).isoformat(), "nome": pedido["nome"],
                                                             "simulado": bool(r.get("simulated")), "resposta": str(r.get("result") or "")[:300]}]
        cfg[a["id"]] = atual
        ex.salvar_config(db, ws, modelos=cfg)
        return {"executor": a["id"], "simulado": bool(r.get("simulated")), "forja": r.get("result") or r.get("guard")}
    if acao == "aplicar_pacote":
        from bx.verticais import handoffs
        pac = next(x["pacote"] for x in anexos if x["id"] == args["anexo_id"])
        return handoffs.aplicar(db, ws, pac, actor)
    if acao == "criar_ia_polimata":
        r = _http(lambda: api_ai.executar(db, ws, role, actor, "criar_ia", {"nome": str(args.get("nome", ""))[:80],
                                                                           "ideia": str(args["ideia"])[:4000]}, "IA Geral: nova IA"))
        return {"simulado": bool(r.get("simulated")), "polimata": r.get("result") or r.get("guard")}
    raise ValueError("ação desconhecida")


# ------------------------------------------------------------------ anexos
TEXTO = {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".log", ".html", ".xml", ".yaml", ".yml", ".env.example"}
IMAGEM = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
MAX_TEXTO = 300_000


def ler_anexo(nome: str, dados: bytes) -> tuple[dict, dict]:
    """(bloco para a API, metadados). Texto vira documento; PDF e imagem vão como base64."""
    import base64, io, os
    ext = os.path.splitext(nome.lower())[1]
    meta = {"id": uuid.uuid4().hex[:12], "nome": nome[:160], "bytes": len(dados), "pacote": None}
    if ext == ".pdf":
        if len(dados) > 20_000_000:
            raise ValueError(f"{nome}: PDF acima de 20 MB")
        meta["tipo"] = "pdf"
        return {"type": "document", "title": nome[:160], "source": {"type": "base64", "media_type": "application/pdf",
                                                                    "data": base64.b64encode(dados).decode()}}, meta
    if ext in IMAGEM:
        if len(dados) > 5_000_000:
            raise ValueError(f"{nome}: imagem acima de 5 MB")
        meta["tipo"] = "imagem"
        return {"type": "image", "source": {"type": "base64", "media_type": IMAGEM[ext], "data": base64.b64encode(dados).decode()}}, meta
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
        partes = []
        for sh in wb.worksheets[:10]:
            linhas = [";".join("" if c is None else str(c) for c in row) for row in sh.iter_rows(values_only=True, max_row=3000)]
            partes.append(f"## planilha {sh.title}\n" + "\n".join(linhas))
        texto, meta["tipo"] = "\n\n".join(partes), "planilha"
    elif ext == ".zip":
        import zipfile
        z = zipfile.ZipFile(io.BytesIO(dados))
        partes = []
        for i in z.infolist()[:200]:
            e = os.path.splitext(i.filename.lower())[1]
            if e in TEXTO and i.file_size < 2_000_000:
                partes.append(f"## {i.filename}\n" + z.read(i).decode("utf-8", "replace"))
            else:
                partes.append(f"## {i.filename} ({i.file_size} bytes, não lido)")
        texto, meta["tipo"] = "\n\n".join(partes), "zip"
    elif ext in TEXTO or not ext:
        texto, meta["tipo"] = dados.decode("utf-8", "replace"), "texto"
        if ext == ".json":
            try:
                j = json.loads(texto)
                if isinstance(j, dict) and isinstance(j.get("verticais"), dict):
                    meta["pacote"], meta["tipo"] = j, "pacote"
            except ValueError:
                pass
    else:
        raise ValueError(f"{nome}: tipo de arquivo não suportado")
    if meta["tipo"] in ("texto", "planilha", "zip"):
        meta["texto"] = texto[:MAX_TEXTO]   # para subir à base da plat (arquivo_adicionar); nunca sai na API
    if meta["tipo"] == "pacote":
        texto = f"(pacote de conhecimento, anexo_id={meta['id']})\n" + texto
    return {"type": "document", "title": nome[:160], "source": {"type": "text", "media_type": "text/plain",
                                                                "data": texto[:MAX_TEXTO] or "(vazio)"}}, meta


# ------------------------------------------------------------------ conversa
def _bloco(b) -> dict:
    if hasattr(b, "model_dump"):
        return b.model_dump(exclude_none=True)
    return dict(vars(b)) if isinstance(b, SimpleNamespace) else dict(b)


def _eco(blocos: list[dict]) -> list[dict]:
    """Depois de um fallback no meio da resposta, raciocínio e pedidos de ferramenta anteriores ao bloco `fallback`
    não voltam à API (nem são executados). O bloco fica onde apareceu."""
    corte = max((i for i, b in enumerate(blocos) if b.get("type") == "fallback"), default=-1)
    if corte < 0:
        return blocos
    tira = ("thinking", "redacted_thinking", "tool_use", "server_tool_use")
    return [b for i, b in enumerate(blocos) if i >= corte or b.get("type") not in tira]


def _chamar(client, kw: dict, emit: Callable[[dict], None] | None):
    """Com `emit`, usa streaming e repassa o texto aos pedaços; sem, chamada simples."""
    if emit is None:
        return client.beta.messages.create(**kw)
    if not hasattr(client.beta.messages, "stream"):   # motor sem streaming (Binary): o texto sai inteiro no fim da etapa
        emit({"t": "etapa"})
        r = client.beta.messages.create(**kw)
        if r.stop_reason != "tool_use":
            t = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", None) == "text")
            if t:
                emit({"t": "texto", "d": t})
        return r
    emit({"t": "etapa"})
    with client.beta.messages.stream(**kw) as st:
        for ev in st:
            if getattr(ev, "type", None) == "text" and not getattr(ev, "replayed", False) and ev.text:
                emit({"t": "texto", "d": ev.text})
        return st.get_final_message()


def conversar(db: Db, ws: Workspace, actor: str, historico: list[dict], texto: str, role: str | None = None,
              turno: Turno | None = None, anexos: list[dict] | None = None, notas: list[str] | None = None,
              emit: Callable[[dict], None] | None = None) -> tuple[list[dict], str, list[dict]]:
    """Um turno do dono. Devolve (histórico novo, resposta em texto, ações executadas). Gráficos e propostas vão em `turno`."""
    client = _client(ws)
    turno = turno or Turno()
    conteudo: Any = texto
    if anexos or notas:
        conteudo = [{"type": "text", "text": NOTA + n} for n in (notas or [])] + list(anexos or []) + [{"type": "text", "text": texto}]
    msgs = list(historico) + [{"role": "user", "content": conteudo}]
    feitas: list[dict] = []
    sistema = [{"type": "text", "text": SISTEMA + "\n\n" + _rotas() + f"\n\nWorkspace aberto: {ws.slug}.", "cache_control": {"type": "ephemeral"}}]
    resposta = None
    for _ in range(MAX_VOLTAS):
        kw = dict(model=MODELO, max_tokens=16000, system=sistema, tools=FERRAMENTAS, messages=msgs,
                  thinking={"type": "adaptive"}, output_config={"effort": "high"},
                  betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        try:
            resposta = _chamar(client, kw, emit)
        except IAIndisponivel as e_plat:
            # a Binary plat não respondeu: se houver chave da Anthropic, o mesmo turno segue no Opus
            if not isinstance(client, BinaryMotor) or not cofre.get("anthropic_key") or _client_factory:
                raise
            import anthropic
            client = anthropic.Anthropic(api_key=cofre.get("anthropic_key"), max_retries=2, timeout=300)
            if emit:
                motivo = "recusou a chave" if "recusou a chave" in str(e_plat) else "não respondeu"
                emit({"t": "texto", "d": f"_(a Binary plat {motivo}; segui com o Opus)_\n\n"})
            try:
                resposta = _chamar(client, kw, emit)
            except anthropic.APIStatusError as e:
                from bx.ia_saude import motivo_opus
                raise IAIndisponivel(f"{e_plat} O Opus de reserva também não atendeu: {motivo_opus(e)}.") from None
        conteudo_ia = _eco([_bloco(b) for b in resposta.content])
        msgs.append({"role": "assistant", "content": conteudo_ia})
        if resposta.stop_reason == "pause_turn":
            continue
        if resposta.stop_reason != "tool_use":
            break
        resultados = []
        for b in conteudo_ia:   # só os pedidos de ferramenta que valem (depois de um eventual fallback)
            if b.get("type") != "tool_use":
                continue
            n_arts = len(turno.artefatos)
            try:
                saida = executar(db, ws, actor, b["name"], dict(b.get("input") or {}), role, turno)
                db.flush()
                feitas.append({"ferramenta": b["name"], "entrada": b.get("input"), "ok": True})
                resultados.append({"type": "tool_result", "tool_use_id": b["id"], "content": json.dumps(saida, ensure_ascii=False, default=str)[:60000]})
            except Exception as e:   # erro volta para a IA; nada é executado pela metade fora daqui
                feitas.append({"ferramenta": b["name"], "entrada": b.get("input"), "ok": False, "erro": str(e)[:300]})
                resultados.append({"type": "tool_result", "tool_use_id": b["id"], "content": f"erro: {e}"[:2000], "is_error": True})
            if emit:
                emit({"t": "ferramenta", **feitas[-1]})
                for a in turno.artefatos[n_arts:]:
                    emit({"t": "artefato", "a": a})
        msgs.append({"role": "user", "content": resultados})
        falhas = [f for f in feitas if not f["ok"]]
        if len(falhas) >= 4 and len(falhas) * 2 >= len(feitas):   # laço de erro: para e explica, não gasta mais voltas
            erros = "; ".join(sorted({f"{f['ferramenta']}: {f['erro'][:160]}" for f in falhas[-3:]}))
            parada = f"Parei: as ferramentas falharam {len(falhas)} vezes neste pedido. Último erro: {erros}"
            if emit:
                emit({"t": "texto", "d": "\n\n" + parada})
            audit(db, actor, "ia_geral.turno", workspace_id=ws.id, detail={"acoes": [f["ferramenta"] for f in feitas], "parou": True})
            return msgs, parada, feitas
    texto_final = ""
    if resposta is not None:
        if resposta.stop_reason == "refusal":
            texto_final = "A IA recusou este pedido. Reformule ou faça pela tela."
        else:
            texto_final = "\n".join(getattr(b, "text", "") for b in resposta.content if getattr(b, "type", None) == "text").strip()
            texto_final = texto_final.replace(NOTA.strip(), "").strip()   # o modelo às vezes imita o aviso do sistema
    if resposta is not None and resposta.stop_reason == "tool_use":
        texto_final += "\n\n(Parei após muitas etapas seguidas. Peça para continuar.)"
    audit(db, actor, "ia_geral.turno", workspace_id=ws.id, detail={"acoes": [f["ferramenta"] for f in feitas]})
    return msgs, texto_final, feitas
