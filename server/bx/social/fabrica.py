"""Leitura e decisões sobre o estado da fábrica de conteúdo (SQLite `FABRICA_DATA/fabrica.sqlite`).

A fábrica roda como serviço próprio (voz, render, publicação, métricas). O painel unificado:
- lê marcas, fila, posts publicados, métricas e eventos em modo somente leitura;
- grava apenas a decisão humana (aprovar/rejeitar), com o mesmo formato que a CLI e o painel da fábrica usam,
  numa transação curta e só se o vídeo ainda estiver aguardando aprovação.
Tokens e segredos da fábrica nunca são lidos (ficam em FABRICA_SECRETS, fora do banco).
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

ETAPAS = ["pauta", "roteiro", "factcheck", "narracao", "render", "aguardando_aprovacao", "aprovado", "publicado"]
TERMINAIS = ["publicado", "bloqueado", "falhou", "rejeitado"]
FILA = ["pauta", "roteiro", "factcheck", "narracao", "render"]


class FabricaIndisponivel(RuntimeError):
    pass


class Conflito(RuntimeError):
    pass


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tema(doc: dict) -> str | None:
    p, r = doc.get("pauta") or {}, doc.get("roteiro") or {}
    return r.get("titulo") or p.get("tema") or p.get("titulo") or r.get("gancho")


def _plataforma(empresa: str) -> str:
    return "youtube" if empresa.endswith(("-yt", "-yts")) else "instagram"


@dataclass(frozen=True)
class Fabrica:
    data_dir: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fabrica.sqlite"

    def disponivel(self) -> bool:
        return self.db_path.is_file()

    def _ro(self) -> sqlite3.Connection:
        if not self.disponivel():
            raise FabricaIndisponivel(f"banco da fábrica não encontrado em {self.db_path}")
        c = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    # ------------------------------------------------------------------ leitura

    def marcas(self) -> list[dict]:
        with self._ro() as c:
            rows = c.execute("SELECT slug, data FROM empresas ORDER BY slug").fetchall()
            contas = {r["empresa"] for r in c.execute("SELECT empresa FROM contas")}
        out = []
        for r in rows:
            d = json.loads(r["data"])
            out.append({"slug": r["slug"], "nome": d.get("nome", r["slug"]), "idioma": d.get("idioma"),
                        "autonomia": d.get("autonomia"), "posts_por_dia": d.get("posts_por_dia"),
                        "plataforma": _plataforma(r["slug"]), "conta_conectada": r["slug"] in contas})
        return out

    def kill_switch(self) -> bool:
        with self._ro() as c:
            r = c.execute("SELECT valor FROM config WHERE chave='kill_switch'").fetchone()
        return bool(r and r["valor"] == "1")

    def _resumo(self, r: sqlite3.Row, metricas: dict | None = None) -> dict:
        doc = json.loads(r["data"])
        pub = doc.get("publicacao") or {}
        apr = doc.get("aprovacao") or {}
        art = doc.get("artefato") or {}
        rot = doc.get("roteiro") or {}
        return {"id": r["id"], "marca": r["empresa"], "status": r["status"], "plataforma": _plataforma(r["empresa"]),
                "tema": _tema(doc), "criado": r["criado"], "atualizado": r["atualizado"], "publicado_em": r["publicado_em"],
                "permalink": pub.get("permalink"), "media_id": pub.get("media_id"),
                "agendado_para": pub.get("agendado_para") or pub.get("publish_at"),
                "aprovacao": {k: apr.get(k) for k in ("por", "em", "rejeitado", "prazo") if apr.get(k)},
                "factcheck_aprovado": (doc.get("factcheck") or {}).get("aprovado"),
                "duracao_s": art.get("duracao_s"), "tem_video": bool(art.get("mp4")), "tem_capa": bool(art.get("capa")),
                "legenda": rot.get("legenda"), "hashtags": rot.get("hashtags") or [],
                "issues": doc.get("issues") or [], "metricas": metricas}

    def posts(self, marcas: list[str], status: list[str] | None = None, limite: int = 100) -> list[dict]:
        if not marcas:
            return []
        q = f"SELECT * FROM videos WHERE empresa IN ({','.join('?' * len(marcas))})"
        args: list = list(marcas)
        if status:
            q += f" AND status IN ({','.join('?' * len(status))})"
            args += status
        q += " ORDER BY COALESCE(publicado_em, atualizado) DESC LIMIT ?"
        args.append(limite)
        with self._ro() as c:
            rows = c.execute(q, args).fetchall()
            ult = {}
            ids = [r["id"] for r in rows]
            if ids:
                for m in c.execute(f"SELECT video_id, t_horas, data FROM metricas WHERE video_id IN ({','.join('?' * len(ids))})"
                                   " ORDER BY t_horas", ids):
                    ult[m["video_id"]] = dict(json.loads(m["data"]), t_horas=m["t_horas"])
        return [self._resumo(r, ult.get(r["id"])) for r in rows]

    def post(self, vid: str) -> dict | None:
        with self._ro() as c:
            r = c.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
            if r is None:
                return None
            mets = {m["t_horas"]: json.loads(m["data"]) for m in c.execute(
                "SELECT t_horas, data FROM metricas WHERE video_id=? ORDER BY t_horas", (vid,))}
            evs = [dict(e) for e in c.execute(
                "SELECT ts, nivel, msg FROM eventos WHERE video_id=? ORDER BY id DESC LIMIT 50", (vid,))]
        out = self._resumo(r, mets.get(max(mets)) if mets else None)
        doc = json.loads(r["data"])
        rot = doc.get("roteiro") or {}
        out.update(metricas_serie=[dict(v, t_horas=k) for k, v in sorted(mets.items())], eventos=evs,
                   roteiro={k: rot.get(k) for k in ("titulo", "gancho", "cenas", "fontes", "cta") if rot.get(k) is not None},
                   factcheck={k: (doc.get("factcheck") or {}).get(k) for k in ("aprovado", "problemas", "fontes")
                              if (doc.get("factcheck") or {}).get(k) is not None})
        return out

    def arquivo(self, vid: str, tipo: str) -> Path | None:
        """Caminho do mp4/capa do post, só se estiver dentro de FABRICA_DATA (nada de caminho arbitrário)."""
        with self._ro() as c:
            r = c.execute("SELECT data FROM videos WHERE id=?", (vid,)).fetchone()
        if r is None:
            return None
        p = (json.loads(r["data"]).get("artefato") or {}).get(tipo)
        if not p:
            return None
        path = Path(p)
        if not path.is_absolute():
            path = self.data_dir / path
        try:
            path = path.resolve(strict=True)
            path.relative_to(self.data_dir.resolve())
        except (OSError, ValueError):
            return None
        return path if path.is_file() else None

    def contagem(self, marcas: list[str], dias: int = 7) -> dict:
        if not marcas:
            return {}
        desde = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds")
        ph = ",".join("?" * len(marcas))
        with self._ro() as c:
            por_status = c.execute(f"SELECT empresa, status, COUNT(*) n FROM videos WHERE empresa IN ({ph}) "
                                   "GROUP BY empresa, status", marcas).fetchall()
            pub = c.execute(f"SELECT empresa, COUNT(*) n FROM videos WHERE empresa IN ({ph}) AND status='publicado' "
                            "AND publicado_em >= ? GROUP BY empresa", [*marcas, desde]).fetchall()
        out: dict = {m: {"status": {}, f"publicados_{dias}d": 0} for m in marcas}
        for r in por_status:
            out[r["empresa"]]["status"][r["status"]] = r["n"]
        for r in pub:
            out[r["empresa"]][f"publicados_{dias}d"] = r["n"]
        return out

    # ------------------------------------------------------------------ decisão humana

    def decidir(self, vid: str, quem: str, aprovar: bool, motivo: str | None = None) -> dict:
        """Mesmo efeito de `Fabrica.aprovar/rejeitar` da fábrica: muda o status e registra o evento.
        Só age em vídeo aguardando aprovação (UPDATE condicional: duas decisões simultâneas não passam)."""
        if not self.disponivel():
            raise FabricaIndisponivel(f"banco da fábrica não encontrado em {self.db_path}")
        c = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("BEGIN IMMEDIATE")
            r = c.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
            if r is None:
                c.execute("ROLLBACK")
                raise KeyError(vid)
            if r["status"] != "aguardando_aprovacao":
                c.execute("ROLLBACK")
                raise Conflito(f"post está em '{r['status']}', não aguardando aprovação")
            doc = json.loads(r["data"])
            ts = agora()
            if aprovar:
                doc["aprovacao"] = {"por": quem, "em": ts}
                novo, msg, nivel = "aprovado", f"aprovado por {quem}", "info"
            else:
                doc["aprovacao"] = {"por": quem, "em": ts, "rejeitado": motivo}
                doc["issues"] = (doc.get("issues") or []) + [motivo]
                novo, msg, nivel = "rejeitado", f"rejeitado por {quem}: {motivo}", "aviso"
            c.execute("UPDATE videos SET status=?, data=?, atualizado=? WHERE id=? AND status='aguardando_aprovacao'",
                      (novo, json.dumps(doc, default=str), ts, vid))
            c.execute("INSERT INTO eventos (ts, empresa, video_id, nivel, msg) VALUES (?,?,?,?,?)",
                      (ts, r["empresa"], vid, nivel, msg))
            c.execute("COMMIT")
            return {"id": vid, "marca": r["empresa"], "status": novo}
        finally:
            c.close()
