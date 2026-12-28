"""Cliente do Binary AI OS · Polímata (MCP JSON-RPC sobre HTTP).

A plataforma é a dona da governança; o Polímata é o executor (pipelines de IA e a Forja de treino).
Leituras passam direto. Ações passam por `guard()` antes de sair daqui:
  modo da integração (off nega; dry_run/shadow simula) → kill switch da integração → papel → isolamento Core.
Nenhum erro do Polímata libera nada: exceção vira negação.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

READ_TOOLS = frozenset({"status", "listar_ias", "ver_pipeline", "forja_status", "listar_modelos"})
# ação -> (permissão, risco)
ACTION_TOOLS: dict[str, tuple[str, str]] = {
    "criar_ia": ("ai.act", "R2"),
    "rodar": ("ai.act", "R2"),
    "conversar": ("ai.act", "R1"),
    "aprovar": ("ai.act", "R3"),
    "rejeitar": ("ai.act", "R1"),
    "matar": ("ai.act", "R0"),          # parar é sempre permitido a quem age, mesmo com kill switch
    "treinar_na_forja": ("ai.train", "R3"),
}


class PolimataError(RuntimeError):
    pass


Transport = Callable[[dict], dict]


def http_transport(url: str, token: str | None, timeout: float = 60.0) -> Transport:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
        headers["x-api-key"] = token   # o MCP do Binary OS lê a chave de operador daqui

    def send(payload: dict) -> dict:
        r = httpx.post(url, json=payload, headers=headers, timeout=timeout)
        if r.status_code >= 400:
            # não ecoa corpo nem cabeçalhos: podem conter dados sensíveis
            raise PolimataError(f"Polímata respondeu HTTP {r.status_code}")
        body = r.text
        if body.lstrip().startswith("event:") or "\ndata:" in body:
            body = next(l[5:] for l in body.splitlines() if l.startswith("data:"))
        return json.loads(body)
    return send


@dataclass
class Polimata:
    transport: Transport
    _ids: Any = field(default_factory=lambda: itertools.count(1))

    def _rpc(self, method: str, params: dict) -> dict:
        resp = self.transport({"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params})
        if "error" in resp:
            raise PolimataError(f"erro MCP: {resp['error'].get('message', 'desconhecido')}")
        return resp.get("result") or {}

    def tools(self) -> list[dict]:
        return self._rpc("tools/list", {}).get("tools", [])

    def call(self, tool: str, args: dict | None = None) -> str:
        res = self._rpc("tools/call", {"name": tool, "arguments": args or {}})
        text = "\n".join(c.get("text", "") for c in res.get("content", []) if c.get("type", "text") == "text")
        if res.get("isError"):
            raise PolimataError(text or "ferramenta falhou")
        return text


@dataclass(frozen=True)
class Guard:
    allowed: bool
    simulate: bool
    reason: str


def guard(tool: str, *, mode: str, role: str | None, killed: bool, workspace_slug: str,
          core_training_authorized: bool, can: Callable[[str | None, str], bool]) -> Guard:
    try:
        if tool in READ_TOOLS:
            return Guard(True, False, "leitura")
        if tool not in ACTION_TOOLS:
            return Guard(False, False, "ferramenta desconhecida")
        perm, _risk = ACTION_TOOLS[tool]
        if not can(role, perm):
            return Guard(False, False, f"papel sem permissão {perm}")
        if tool == "matar":
            return Guard(True, mode in ("dry_run", "shadow"), "parar é sempre permitido")
        if mode == "off":
            return Guard(False, False, "integração polimata está off")
        if killed:
            return Guard(False, False, "kill switch ativo na integração polimata")
        if workspace_slug == "core" and tool == "treinar_na_forja" and not core_training_authorized:
            return Guard(False, False, "dados da Core não treinam modelos sem autorização registrada")
        return Guard(True, mode in ("dry_run", "shadow"), f"modo {mode}")
    except Exception as e:  # falha fechado
        return Guard(False, False, f"erro na política: {type(e).__name__}")
