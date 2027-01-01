"""Cliente da Binary plat (Binary AI OS): chat, RAG e prompts.

Não usa `/v1/agente`: ele liga carteira, navegador e conectores por padrão (`usar_carteira=true`), e nenhuma ação
de risco pode depender de IA. A chave fica no cofre (`BX_BINARY_PLAT_KEY`), com política só de chat/RAG.
Tudo que sai daqui passa por `mascarar` (telefone, e-mail, documento) antes de ir para o modelo.
"""
from __future__ import annotations

import base64
import os
import re
import time
from dataclasses import dataclass

import httpx

from bx.settings import get_settings

_TEL = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def mascarar(texto: str) -> str:
    """Tira contato e documento do texto antes de mandar para qualquer modelo."""
    return _TEL.sub("<telefone>", _EMAIL.sub("<email>", texto or ""))


MODELOS_PLAT = ("qwen3.6-binary-35b-a3b", "qwen3-coder-binary-30b-a3b", "qwen3.8-binary-27b")   # preferência; o 27B é o mais lento
MUDOS: dict[str, float] = {}    # modelo -> até quando evitar (travou ou está baixando)
APOSENTADOS = ("binary-abliterated-flash",)   # IAs já gravadas com este nome passam para o modelo padrão
PRAZO = 300            # segundos, no total, para uma resposta da plat
_opus_factory = None   # testes


class BinaryPlatErro(RuntimeError):
    pass


ULTIMA = {"em": 0.0, "ok": True, "erro": ""}    # último pedido de texto à plat, para a tela inicial dizer a verdade


def governar(plat, ws):
    """Dados de workspace fora de BX_IA_GERAL_BINARY_WORKSPACES (o Core) não vão à Binary plat: o pedido segue só no Opus."""
    from bx.settings import get_settings
    if isinstance(plat, BinaryPlat) and ws.slug not in {x.strip() for x in get_settings().ia_geral_binary_workspaces.split(",")}:
        plat.vetada = True
    return plat


@dataclass
class BinaryPlat:
    base_url: str
    key: str
    model: str
    http: httpx.Client
    vetada: bool = False   # ver governar()

    @classmethod
    def do_ambiente(cls, http: httpx.Client | None = None) -> "BinaryPlat | None":
        from bx import cofre
        s = get_settings()
        key = s.binary_plat_key.get_secret_value() if s.binary_plat_key else cofre.get("binary_plat_key")
        if not key and not cofre.get("anthropic_key"):
            return None
        url = cofre.get("binary_plat_url") or s.binary_plat_url
        return cls(url.rstrip("/"), key or "", s.binary_plat_model,
                   http or httpx.Client(timeout=300, verify=os.environ.get("SSL_CERT_FILE") or True))

    def _req(self, method: str, path: str, **kw) -> dict:
        if path != "/chat/completions" or self.vetada:
            return self._req1(method, path, **kw)
        try:
            r = self._req2(method, path, **kw)
        except (BinaryPlatErro, httpx.TransportError) as e:
            ULTIMA.update(em=time.monotonic(), ok=False, erro="baixando" if "model_loading" in str(e) else "parada")
            raise
        ULTIMA.update(em=time.monotonic(), ok=True, erro="")
        return r

    def _req2(self, method: str, path: str, **kw) -> dict:
        """Tenta o modelo pedido; se ele está baixando ou mudo, segue para outro da plat e evita o ruim por um tempo."""
        corpo = kw.get("json") or {}
        pedido, agora = corpo.get("model"), time.monotonic()
        if pedido not in MODELOS_PLAT:
            return self._req1(method, path, **kw)
        fila = [pedido] + [m for m in MODELOS_PLAT if m != pedido]
        bons = [m for m in fila if agora >= MUDOS.get(m, 0.0)]
        erro: Exception | None = None
        for m in bons or fila[:1]:
            try:
                r = self._req1(method, path, **{**kw, "json": {**corpo, "model": m}})
            except (BinaryPlatErro, httpx.TimeoutException) as e:
                baixando, mudo = "model_loading" in str(e), "HTTP 504" in str(e) or isinstance(e, httpx.TimeoutException)
                if not (baixando or mudo):
                    raise
                MUDOS[m] = time.monotonic() + (120 if baixando else 1800)
                erro = erro if erro is not None and not baixando else e
                continue
            MUDOS.pop(m, None)
            self.model = m
            return r
        raise erro

    def _req1(self, method: str, path: str, **kw) -> dict:
        if self.vetada:
            raise BinaryPlatErro("os dados deste workspace não vão para a Binary plat (regra do dono); a IA dele é o Opus e falta "
                                 "chave ou crédito da Anthropic")
        if not self.key:
            raise BinaryPlatErro(f"{method} {path}: HTTP 401 sem chave da Binary plat no cofre")
        # a plat manda "keepalive" enquanto pensa, e isso zera o timeout do httpx: o prazo total é contado aqui
        fim = time.monotonic() + PRAZO
        with self.http.stream(method, f"{self.base_url}{path}", headers={"Authorization": f"Bearer {self.key}", "x-api-key": self.key}, **kw) as r:
            partes = []
            for p in r.iter_bytes():
                partes.append(p)
                if time.monotonic() > fim:
                    raise BinaryPlatErro(f"{method} {path}: HTTP 504 sem resposta em {PRAZO} s")
        r = httpx.Response(r.status_code, content=b"".join(partes))
        if r.status_code >= 400:
            # nunca repassa o corpo inteiro (pode ecoar dados); só status e um trecho curto
            raise BinaryPlatErro(f"{method} {path}: HTTP {r.status_code} {r.text[:160]}")
        return r.json() if r.content else {}

    def chat(self, system: str, user: str, max_tokens: int = 900, model: str | None = None) -> str:
        try:
            return self._chat(system, user, max_tokens, model)
        except (BinaryPlatErro, httpx.TransportError) as e:
            texto = self._reserva(system, user, max_tokens, e)
            if texto is None:
                raise e if isinstance(e, BinaryPlatErro) else BinaryPlatErro(f"a Binary plat não respondeu ({type(e).__name__})") from None
            return texto

    def _reserva(self, system: str, user: str, max_tokens: int, erro: Exception) -> str | None:
        """A plat recusou ou caiu: com chave da Anthropic no cofre, o mesmo pedido (já mascarado) segue no Opus."""
        from bx import cofre
        chave = cofre.get("anthropic_key")
        if not chave:
            return None
        import anthropic
        from bx.ia_geral import MODELO
        try:
            r = (_opus_factory or (lambda k: anthropic.Anthropic(api_key=k, max_retries=2, timeout=120)))(chave).beta.messages.create(
                model=MODELO, max_tokens=max_tokens + 4000, system=system, output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", messages=[{"role": "user", "content": mascarar(user)}])
        except anthropic.APIError as e:
            from bx.ia_saude import motivo_opus
            if self.vetada:
                raise BinaryPlatErro(f"IA parada: os dados deste workspace não vão para a Binary plat (regra do dono) e {motivo_opus(e)}") from None
            m = "recusou a chave" if "HTTP 401" in str(erro) or "HTTP 403" in str(erro) else "não atendeu"
            raise BinaryPlatErro(f"IA parada: a Binary plat {m} e {motivo_opus(e)}") from None
        texto = "".join(b.text for b in r.content if b.type == "text").strip()
        if r.stop_reason != "end_turn" or not texto:       # recusa ou texto cortado não vira rascunho
            raise BinaryPlatErro(f"a Binary plat falhou e o Opus parou em {r.stop_reason}")
        self.model = MODELO
        return texto

    def _chat(self, system: str, user: str, max_tokens: int, model: str | None) -> str:
        d = self._req("POST", "/chat/completions", json={
            "model": self.model if model in (None, "", *APOSENTADOS) else model, "max_tokens": max_tokens, "include_reasoning": False, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": mascarar(user)}]})
        return (d["choices"][0]["message"]["content"] or "").strip()

    def colecao(self, nome: str, descricao: str = "") -> str:
        """Id da coleção RAG com esse nome (cria se não existir)."""
        lst = self._req("GET", "/rag/collections")
        for c in lst.get("collections", lst.get("data", lst if isinstance(lst, list) else [])):
            if c.get("name") == nome:
                return str(c["id"])
        return str(self._req("POST", "/rag/collections", json={"name": nome, "description": descricao[:500]})["id"])

    def subir_texto(self, colecao_id: str, arquivo: str, texto: str) -> dict:
        return self._req("POST", f"/rag/collections/{colecao_id}/files",
                         json={"filename": arquivo, "content_base64": base64.b64encode(texto.encode()).decode()})

    def buscar(self, colecao_id: str, consulta: str, top_k: int = 5) -> list[str]:
        d = self._req("POST", "/rag/search", json={"query": mascarar(consulta)[:4000], "collection_ids": [colecao_id], "top_k": top_k})
        itens = d.get("results", d.get("data", []))
        return [str(i.get("text") or i.get("content") or "") for i in itens][:top_k]

    def salvar_prompt(self, nome: str, conteudo: str, descricao: str = "", colecoes: list[str] | None = None,
                      pid: str | None = None) -> str:
        """Publica (ou atualiza) o prompt de uma IA na Binary plat; devolve o id remoto."""
        corpo = {"name": nome[:120], "content": conteudo[:50000], "description": descricao[:500],
                 "collection_ids": (colecoes or [])[:20]}
        if pid:
            self._req("PATCH", f"/prompts/{pid}", json=corpo)
            return pid
        d = self._req("POST", "/prompts", json=corpo)
        return str(d.get("id") or d.get("prompt", {}).get("id") or "")
