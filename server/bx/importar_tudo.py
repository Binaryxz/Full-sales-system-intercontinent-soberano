"""Importação única da operação: um .zip do dono com chaves, conhecimento, rotinas, placares, foto do Chatwoot, quem já
foi chamado e quem não pode ser chamado. Nada disso vive no repositório.

Membros do zip (todos opcionais):
- chaves*.env            -> cofre (não troca chave que já passou no teste)
- conhecimento/*.json    -> pacotes de verticais.handoffs, com "workspace" dizendo onde aplicar
- operacao.json          -> {"<workspace>": {"chamados": [[hash, "AAAA-MM-DD"|null, onde]], "bloqueios": [[hash, dica, motivo]]}}
                            só hash de telefone/e-mail, nunca o valor
- chatwoot.json          -> foto do scanner (cada workspace recebe só as contas dele)
Reaplicar o mesmo zip não duplica nada. Cada parte grava sozinha: uma falha não derruba as outras."""
from __future__ import annotations

import io
import json
import threading
import zipfile
from datetime import datetime, timezone

from sqlalchemy import select

from bx.auth.core import audit
from bx.db.models import ImportBatch, ProspectLead, ScanSnapshot, Suppression, Workspace

MAX_MEMBRO = 120 * 1024 * 1024
_trava = threading.Lock()
_estado: dict = {"rodando": False, "partes": []}


def estado() -> dict:
    return dict(_estado)


def caminho_operacao(slug: str):
    from bx.prospect import receita
    return receita.pasta() / f"operacao_{slug}.json"


def abrir(dados: bytes) -> dict[str, bytes]:
    """Valida o zip e devolve só os membros conhecidos."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        for i in z.infolist():
            n = i.filename
            if (n.endswith(".env") and n.startswith("chaves")) or n in ("operacao.json", "chatwoot.json") or \
                    (n.startswith("conhecimento/") and n.endswith(".json")):
                if i.file_size > MAX_MEMBRO:
                    raise ValueError(f"{n} grande demais")
                out[n] = z.read(i)
    if not out:
        raise ValueError("o zip não tem nada que o sistema conheça")
    return out


def _chaves(db, arqs, ator, slugs) -> dict:
    from bx.api.cofre import guardar
    r = guardar(db, ator, "chaves.env", b"\n".join(arqs[n] for n in sorted(arqs) if n.endswith(".env")), manter_testadas=True)
    return {"guardadas": sum(1 for x in r.values() if x["guardado"]),
            "recusadas_pelo_servico": [k for k, x in r.items() if not x["guardado"]]}


def _conhecimento(db, arqs, ator, slugs) -> dict:
    from bx.verticais import handoffs
    from bx.verticais import service as vs
    tot: dict = {}
    for n in sorted(k for k in arqs if k.startswith("conhecimento/")):
        p = json.loads(arqs[n])
        ws = db.scalar(select(Workspace).where(Workspace.slug == p.get("workspace"))) if p.get("workspace") in slugs else None
        if ws is None:
            continue
        vs.semear(db, ws)
        r = handoffs.aplicar(db, ws, p, ator)
        for code in p.get("verticais", {}):
            if code not in r["ignoradas"]:
                arq = f"pacote {p.get('versao')}"[:300]
                if not db.scalar(select(ImportBatch.id).where(ImportBatch.workspace_id == ws.id, ImportBatch.vertical == code,
                                                              ImportBatch.arquivo == arq)):
                    db.add(ImportBatch(workspace_id=ws.id, vertical=code, arquivo=arq, tipo="pacote", por=ator,
                                       resumo={k: v for k, v in r.items() if k != "ignoradas"}))
        for k, v in r.items():
            if isinstance(v, int):
                tot[k] = tot.get(k, 0) + v
    return tot


def _operacao(db, arqs, ator, slugs) -> dict:
    from bx.prospect import contatos, receita
    from bx.prospect import service as S
    tot = {"ja_chamados": 0, "bloqueios_novos": 0, "leads_conferidos": 0}
    for slug, op in json.loads(arqs["operacao.json"]).items():
        ws = db.scalar(select(Workspace).where(Workspace.slug == slug)) if slug in slugs else None
        if ws is None:
            continue
        cham = [[str(h), q, str(o)[:80]] for h, q, o in op.get("chamados") or [] if len(str(h)) == 64]
        p = caminho_operacao(slug)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cham))
        tmp.replace(p)
        tot["ja_chamados"] += len(cham)
        tem = set(db.scalars(select(Suppression.key_hash).where(Suppression.workspace_id == ws.id, Suppression.channel == "*")))
        for h, dica, motivo in op.get("bloqueios") or []:
            if len(str(h)) == 64 and h not in tem:
                tem.add(h)
                db.add(Suppression(workspace_id=ws.id, channel="*", key_hash=h, key_hint=str(dica)[:12], reason=str(motivo)[:60],
                                   source="importação da operação"))
                tot["bloqueios_novos"] += 1
        db.flush()
        leads = list(db.scalars(select(ProspectLead).where(ProspectLead.workspace_id == ws.id)))
        S._supressao(db, ws, leads)
        contatos.marcar(db, ws, leads, apollo_path=receita.apollo_path())
        tot["leads_conferidos"] += len(leads)
    return tot


def _chatwoot(db, arqs, ator, slugs) -> dict:
    from bx.api.scanner import _gravar
    snap = json.loads(arqs["chatwoot.json"])
    gerada = datetime.fromisoformat(str(snap["generated_at"]).replace("Z", "+00:00"))
    out = {"conversas": 0, "ja_tinha_mais_nova": []}
    for slug in slugs:
        ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
        # a varredura diária é mais nova porém curta: ela não substitui o histórico longo do pacote
        if db.scalar(select(ScanSnapshot.id).where(ScanSnapshot.workspace_id == ws.id, ScanSnapshot.generated_at >= gerada,
                                                   ScanSnapshot.window_days >= int(snap.get("window_days") or 0)).limit(1)):
            out["ja_tinha_mais_nova"].append(slug)
            continue
        if _gravar(db, snap, ator, so_ws=ws):
            db.flush()
            s = db.scalar(select(ScanSnapshot).where(ScanSnapshot.workspace_id == ws.id).order_by(ScanSnapshot.id.desc()).limit(1))
            out["conversas"] += len(s.conversations or [])
    return out


PARTES = [("Chaves", _chaves, lambda n: n.endswith(".env")),
          ("Conversas do Chatwoot", _chatwoot, lambda n: n == "chatwoot.json"),
          ("Rotinas, aprendizados e placares", _conhecimento, lambda n: n.startswith("conhecimento/")),
          ("Já chamados e bloqueios", _operacao, lambda n: n == "operacao.json")]


def iniciar(arqs: dict[str, bytes], ator: str, slugs: list[str], sincrono: bool = False) -> bool:
    if not _trava.acquire(blocking=False):
        return False
    fila = [(rot, f) for rot, f, tem in PARTES if any(tem(n) for n in arqs)]
    _estado.clear()
    _estado.update(rodando=True, inicio=datetime.now(timezone.utc).isoformat()[:19],
                   partes=[{"nome": rot, "status": "aguardando"} for rot, _ in fila])

    def job():
        from bx.db.session import factory
        try:
            for i, (rot, f) in enumerate(fila):
                p = _estado["partes"][i]
                p["status"] = "rodando"
                try:
                    with factory()() as db:
                        r = f(db, arqs, ator, slugs)
                        audit(db, ator, "importar_tudo", target=rot, detail=r)
                        db.commit()
                    p.update(status="ok", resultado=r)
                except Exception as e:   # sem a mensagem: ela poderia carregar conteúdo do arquivo
                    p.update(status="erro", erro=type(e).__name__)
        finally:
            _estado["rodando"] = False
            _trava.release()
    if sincrono:
        job()
    else:
        threading.Thread(target=job, daemon=True).start()
    return True
