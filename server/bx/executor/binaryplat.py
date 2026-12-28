"""Cliente da Binary plat (Binary AI OS): chat, RAG e prompts.

Não usa `/v1/agente`: ele liga carteira, navegador e conectores por padrão (`usar_carteira=true`), e nenhuma ação
de risco pode depender de IA. A chave fica no cofre (`BX_BINARY_PLAT_KEY`), com política só de chat/RAG.
Tudo que sai daqui passa por `mascarar` (telefone, e-mail, documento) antes de ir para o modelo.
"""
from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass

import httpx

from bx.settings import get_settings

_TEL = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def mascarar(texto: str) -> str:
    """Tira contato e documento do texto antes de mandar para qualquer modelo."""
    return _TEL.sub("<telefone>", _EMAIL.sub("<email>", texto or ""))


class BinaryPlatErro(RuntimeError):
    pass


@dataclass
class BinaryPlat:
    base_url: str
    key: str
    model: str
    http: httpx.Client

    @classmethod
    def do_ambiente(cls, http: httpx.Client | None = None) -> "BinaryPlat | None":
        from bx import cofre
        s = get_settings()
        key = s.binary_plat_key.get_secret_value() if s.binary_plat_key else cofre.get("binary_plat_key")
        if not key:
            return None
        url = cofre.get("binary_plat_url") or s.binary_plat_url
        return cls(url.rstrip("/"), key, s.binary_plat_model,
                   http or httpx.Client(timeout=300, verify=os.environ.get("SSL_CERT_FILE") or True))

    def _req(self, method: str, path: str, **kw) -> dict:
        r = self.http.request(method, f"{self.base_url}{path}", headers={"Authorization": f"Bearer {self.key}", "x-api-key": self.key}, **kw)
        if r.status_code >= 400:
            # nunca repassa o corpo inteiro (pode ecoar dados); só status e um trecho curto
            raise BinaryPlatErro(f"{method} {path}: HTTP {r.status_code} {r.text[:160]}")
        return r.json() if r.content else {}

    def chat(self, system: str, user: str, max_tokens: int = 900, model: str | None = None) -> str:
        d = self._req("POST", "/chat/completions", json={
            "model": model or self.model, "max_tokens": max_tokens, "include_reasoning": False, "stream": False,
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
