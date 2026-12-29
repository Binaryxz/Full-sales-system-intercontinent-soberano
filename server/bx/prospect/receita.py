"""Base aberta de CNPJ direto da Receita Federal: o próprio sistema baixa, filtra os setores e importa os leads.

Fonte: compartilhamento público da Receita (Nextcloud), o mesmo do script base_baixar.sh da operação.
São ~5 GB zipados por mês (Estabelecimentos 10×~340 MB, Empresas 10×~90 MB, Sócios 10×~49 MB), então:
- um arquivo por vez, com retomada (HTTP Range) e marcação do que já foi feito: se o container reiniciar, continua;
- os candidatos vão para disco (CSV por setor); na memória ficam só os CNPJs;
- Fintech, Agro e Retail saem da MESMA passada (cada setor com os CNAEs, palavras e regras de perfis.py);
- cada zip de Estabelecimentos/Sócios é apagado depois de lido; os de Empresas, no fim.
Ordem: Empresas (palavra-chave na razão social) → Estabelecimentos (CNAE/nome fantasia/UF) → Empresas (razão e
capital dos candidatos) → Sócios (decisor) → importação dos melhores de cada setor.
Só lê dado público e grava lead interno: nada é enviado a ninguém."""
from __future__ import annotations

import csv
import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import httpx

from bx.prospect import cnpj as C
from bx.prospect import perfis as P

BASE = "https://arquivos.receitafederal.gov.br/public.php/webdav/Dados/Cadastros/CNPJ"
COMPARTILHAMENTO = "gn672Ad4CF8N6TK"      # token do link público da Receita (não é segredo)
LIMITE_POR_SETOR = 3000
PARTES = range(10)
_lock = threading.Lock()
_thread: threading.Thread | None = None


def _http_factory() -> httpx.Client:
    return httpx.Client(auth=(COMPARTILHAMENTO, ""), follow_redirects=True,
                        timeout=httpx.Timeout(60, read=300), headers={"User-Agent": "bxsales-prospeccao"})


def pasta() -> Path:
    p = os.environ.get("BX_RECEITA_DIR")
    if not p:
        p = "/app/bxdata/receita" if Path("/app/bxdata").is_dir() else str(Path(os.environ.get("TMPDIR", "/tmp")) / "bx_receita")
    d = Path(p)
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ estado (arquivo, sobrevive a reinício)

def estado() -> dict:
    f = pasta() / "estado.json"
    try:
        e = json.loads(f.read_text())
    except (OSError, ValueError):
        e = {}
    e["rodando"] = bool(_thread and _thread.is_alive())
    if e.get("fase") not in (None, "concluido", "erro") and not e["rodando"]:
        e["interrompido"] = True          # o container reiniciou no meio: Baixar de novo retoma de onde parou
    return e


def _salvar(e: dict) -> None:
    e = {k: v for k, v in e.items() if k not in ("rodando", "interrompido")}
    tmp = pasta() / "estado.json.tmp"
    tmp.write_text(json.dumps(e, ensure_ascii=False, default=str))
    tmp.replace(pasta() / "estado.json")


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ Receita (WebDAV)

def _propfind(http: httpx.Client, url: str) -> str:
    r = http.request("PROPFIND", url, headers={"Depth": "1"})
    if r.status_code >= 400:
        raise RuntimeError(f"Receita respondeu HTTP {r.status_code} em {url.rsplit('/CNPJ', 1)[-1] or '/'}")
    return r.text


def meses(http: httpx.Client) -> list[str]:
    return sorted(set(re.findall(r"/CNPJ/(\d{4}-\d{2})/", _propfind(http, BASE + "/"))))


def arquivos(http: httpx.Client, mes: str) -> dict[str, int]:
    out = {}
    for bloco in re.findall(r"<d:response>(.*?)</d:response>", _propfind(http, f"{BASE}/{mes}/"), re.S):
        href = re.search(r"<d:href>([^<]+)</d:href>", bloco)
        tam = re.search(r"<d:getcontentlength>(\d+)</d:getcontentlength>", bloco)
        if href and tam and href.group(1).lower().endswith(".zip"):
            out[href.group(1).rstrip("/").rsplit("/", 1)[-1]] = int(tam.group(1))
    return out


def baixar(http: httpx.Client, mes: str, nome: str, tamanho: int, tentativas: int = 30) -> Path:
    """Baixa com retomada: cada tentativa continua do byte em que a anterior parou."""
    destino = pasta() / nome
    for _ in range(tentativas):
        feito = destino.stat().st_size if destino.exists() else 0
        if feito == tamanho:
            return destino
        if feito > tamanho:
            destino.unlink()
            feito = 0
        try:
            with http.stream("GET", f"{BASE}/{mes}/{nome}", headers={"Range": f"bytes={feito}-"} if feito else {}) as r:
                if r.status_code not in (200, 206):
                    raise RuntimeError(f"HTTP {r.status_code}")
                if feito and r.status_code == 200:      # servidor ignorou o Range: recomeça
                    destino.unlink()
                with open(destino, "ab") as fh:
                    for bloco in r.iter_bytes(1 << 20):
                        fh.write(bloco)
        except (httpx.HTTPError, RuntimeError):
            time.sleep(5)
    if not destino.exists() or destino.stat().st_size != tamanho:
        raise RuntimeError(f"{nome}: download incompleto depois de {tentativas} tentativas")
    return destino


# ------------------------------------------------------------------ filtro por setor

def _norm(t: str | None) -> str:
    t = (t or "").lower()
    return t if t.isascii() else unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii")


class Setor:
    def __init__(self, vertical: str, cfg: dict):
        self.v, self.p, self.cfg = vertical, P.perfil(vertical), cfg
        self.palavras = [(k.strip(), _norm(k).strip()) for k in self.p["palavras"] if _norm(k).strip()]
        self.excluir = [(k, f" {_norm(k)} ") for k in self.p["excluir"]]
        self.ufs = {u.upper() for u in cfg.get("ufs") or []}

    def kw(self, texto_norm: str) -> str | None:
        return next((k for k, n in self.palavras if n in texto_norm), None)

    def fora(self, texto_norm: str) -> str | None:
        pad = f" {texto_norm} "
        return next((k for k, n in self.excluir if n in pad), None)

    def cnae(self, principal: str | None, secundaria: str | None) -> tuple[float, list[str]]:
        return P.match_cnae(self.p, principal, secundaria)


CAMPOS_CAND = ["cnpj_basico", "cnpj_ordem", "cnpj_dv", "matriz", "nome_fantasia", "cnae_fiscal_principal",
               "cnae_fiscal_secundaria", "data_inicio_atividade", "uf", "municipio", "telefones", "correio_eletronico",
               "pct", "cnaes_alvo", "motivo", "palavra_chave"]


def _cand_path(v: str) -> Path:
    return pasta() / f"candidatos_{v}.csv"


# ------------------------------------------------------------------ o trabalho

def iniciar(ws_slug: str, ator: str, mes: str | None = None, verticais: list[str] | None = None,
            limite: int = LIMITE_POR_SETOR, sincrono: bool = False) -> dict:
    """Começa (ou retoma) a importação em segundo plano. Um trabalho por vez no servidor."""
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            raise RuntimeError("já tem uma importação da Receita rodando")
        verticais = [v for v in (verticais or list(P.PERFIS)) if v in P.PERFIS] or [P.PADRAO]
        e = estado()
        retomar = e.get("interrompido") and e.get("workspace") == ws_slug and (not mes or mes == e.get("mes")) \
            and sorted(e.get("verticais") or []) == sorted(verticais)
        if not retomar:
            for f in pasta().glob("*"):
                if f.name != "estado.json":
                    f.unlink(missing_ok=True)
            e = {"workspace": ws_slug, "mes": mes, "verticais": verticais, "limite": int(limite), "por": ator,
                 "inicio": _agora(), "fase": "iniciando", "feitos": [], "resultado": {},
                 "meses_importados": e.get("meses_importados") or {}}
        e.pop("erro", None)
        _salvar(e)
        if sincrono:
            _rodar(e)
            return estado()
        _thread = threading.Thread(target=_rodar, args=(e,), name="receita-cnpj", daemon=True)
        _thread.start()
        return estado() | {"rodando": True, "retomado": bool(retomar)}


def _rodar(e: dict) -> None:
    try:
        with _http_factory() as http:
            _executar(http, e)
    except Exception as ex:   # noqa: BLE001 — o erro fica no estado para a tela; nada é enviado
        e.update(fase="erro", erro=str(ex)[:300], fim=_agora())
        _salvar(e)


def _passo(e: dict, fase: str, arquivo: str | None = None, **kw) -> None:
    e.update(fase=fase, arquivo=arquivo, atualizado=_agora(), **kw)
    _salvar(e)


def _executar(http: httpx.Client, e: dict) -> None:
    from bx.db.models import Workspace
    from bx.db.session import factory
    from bx.prospect import service as S
    from sqlalchemy import select

    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == e["workspace"]))
        if ws is None:
            raise RuntimeError("workspace não encontrado")
        setores = [Setor(v, S.icp(db, ws, v)) for v in e["verticais"]]
    if not e.get("mes"):
        e["mes"] = meses(http)[-1]
    mes = e["mes"]
    lista = arquivos(http, mes)
    e["total_bytes"] = sum(t for n, t in lista.items() if re.match(r"(Empresas|Estabelecimentos|Socios)\d\.zip", n))
    feitos: list = e.setdefault("feitos", [])

    def zip_(tipo: str, i: int) -> Path:
        nome = f"{tipo}{i}.zip"
        if nome not in lista:
            raise RuntimeError(f"a Receita não publicou {nome} em {mes}")
        _passo(e, f"baixando {tipo}", nome)
        return baixar(http, mes, nome, lista[nome])

    # 1) Empresas: CNPJs com palavra-chave do setor na razão social
    kw_path = pasta() / "kw_razao.json"
    kw = {s.v: set() for s in setores}
    if kw_path.exists():
        kw.update({k: set(v) for k, v in json.loads(kw_path.read_text()).items()})
    for i in PARTES:
        marca = f"empresas_kw{i}"
        if marca in feitos:
            continue
        z = zip_("Empresas", i)
        _passo(e, "lendo Empresas (palavras)", z.name)
        for r in C.abrir(str(z), C.CAMPOS_EMPRESAS):
            n = _norm(r.get("razao_social"))
            for s in setores:
                if s.kw(n):
                    kw[s.v].add((r.get("cnpj_basico") or "").strip())
        kw_path.write_text(json.dumps({k: sorted(v) for k, v in kw.items()}))
        feitos.append(marca)
        _salvar(e)

    # 2) Estabelecimentos: ativos, no CNAE/palavra do setor, na UF do ICP → candidatos em disco
    for i in PARTES:
        marca = f"estab{i}"
        if marca in feitos:
            continue
        z = zip_("Estabelecimentos", i)
        _passo(e, "lendo Estabelecimentos", z.name)
        saidas = {s.v: open(_cand_path(s.v), "a", newline="", encoding="utf-8") for s in setores}
        try:
            ws_ = {v: csv.writer(f) for v, f in saidas.items()}
            for r in C.abrir(str(z), C.CAMPOS_ESTAB):
                if not C._ativo(r.get("situacao_cadastral")):
                    continue
                cb = (r.get("cnpj_basico") or "").strip()
                if not cb:
                    continue
                fant = _norm(r.get("nome_fantasia"))
                uf = (r.get("uf") or "").upper()
                for s in setores:
                    if s.ufs and uf not in s.ufs:
                        continue
                    pct, achados = s.cnae(r.get("cnae_fiscal_principal"), r.get("cnae_fiscal_secundaria"))
                    k = s.kw(fant)
                    if not (pct >= s.cfg["limiar"] or k or cb in kw[s.v]):
                        continue
                    if s.fora(fant):
                        continue
                    tels = "|".join(x for x in ((r.get("ddd_1") or "") + (r.get("telefone_1") or ""),
                                                (r.get("ddd_2") or "") + (r.get("telefone_2") or "")) if x.strip())
                    motivo = "cnae" if pct >= s.cfg["limiar"] else ("nome_fantasia" if k else "razao_social")
                    ws_[s.v].writerow([cb, r.get("cnpj_ordem"), r.get("cnpj_dv"), int(r.get("identificador_matriz_filial") == "1"),
                                       r.get("nome_fantasia") or "", r.get("cnae_fiscal_principal") or "",
                                       r.get("cnae_fiscal_secundaria") or "", r.get("data_inicio_atividade") or "", uf,
                                       r.get("municipio") or "", tels, (r.get("correio_eletronico") or "").strip().lower(),
                                       pct, ",".join(achados), motivo, k or ""])
        finally:
            for f in saidas.values():
                f.close()
        z.unlink(missing_ok=True)
        feitos.append(marca)
        _salvar(e)

    # 3) Empresas de novo: razão social e capital dos candidatos; corta por exclusão/capital e fica com os melhores
    pct: dict[str, dict[str, float]] = {s.v: {} for s in setores}
    for s in setores:
        if _cand_path(s.v).exists():
            with open(_cand_path(s.v), newline="", encoding="utf-8") as fh:
                for row in csv.reader(fh):
                    pct[s.v][row[0]] = max(pct[s.v].get(row[0], 0.0), float(row[12] or 0))
    todos = set().union(*pct.values()) if pct else set()
    empresa: dict[str, tuple[str, float]] = {}
    for i in PARTES:
        z = zip_("Empresas", i)
        _passo(e, "lendo Empresas (razão e capital)", z.name)
        for r in C.abrir(str(z), C.CAMPOS_EMPRESAS):
            cb = (r.get("cnpj_basico") or "").strip()
            if cb in todos:
                empresa[cb] = (r.get("razao_social") or "", C._capital(r.get("capital_social")))
    escolhidos: dict[str, list[str]] = {}
    for s in setores:
        ok = []
        for cb, p in pct[s.v].items():
            if cb not in empresa:
                continue
            razao, cap = empresa[cb]
            if s.fora(_norm(razao)):
                continue
            if s.cfg.get("capital_maximo") is not None and cap > s.cfg["capital_maximo"]:
                continue
            if s.cfg.get("capital_minimo") and cap and cap < s.cfg["capital_minimo"] * 0.5:
                continue
            ok.append((p + (0.05 if cb in kw[s.v] else 0), cb))
        ok.sort(reverse=True)
        escolhidos[s.v] = [cb for _, cb in ok[: int(e.get("limite") or LIMITE_POR_SETOR)]]
    for i in PARTES:
        (pasta() / f"Empresas{i}.zip").unlink(missing_ok=True)

    # 4) Sócios: o decisor de cada escolhido (administrador primeiro, depois o mais antigo)
    alvo = set().union(*escolhidos.values()) if escolhidos else set()
    dec_path = pasta() / "decisores.json"
    decisor: dict = json.loads(dec_path.read_text()) if dec_path.exists() else {}
    for i in PARTES:
        marca = f"socios{i}"
        if marca in feitos:
            continue
        z = zip_("Socios", i)
        _passo(e, "lendo Sócios", z.name)
        for r in C.abrir(str(z), C.CAMPOS_SOCIOS):
            cb = (r.get("cnpj_basico") or "").strip()
            if cb not in alvo:
                continue
            q = (r.get("qualificacao_socio") or "").strip()
            rank = [0 if q in C.QUALIF_ADMIN else 1, r.get("data_entrada_sociedade") or "99999999"]
            if cb not in decisor or rank < decisor[cb][0]:
                decisor[cb] = [rank, {"nome": (r.get("nome_socio_razao_social") or "").strip(), "qualificacao": q,
                                      "administrador": q in C.QUALIF_ADMIN, "entrada": r.get("data_entrada_sociedade") or None}]
        dec_path.write_text(json.dumps(decisor))
        z.unlink(missing_ok=True)
        feitos.append(marca)
        _salvar(e)

    # 5) importa cada setor (matriz primeiro; mesmo cálculo de score/telefone/supressão do upload)
    _passo(e, "importando")
    for s in setores:
        quero = set(escolhidos[s.v])
        melhor: dict[str, list] = {}
        if _cand_path(s.v).exists():
            with open(_cand_path(s.v), newline="", encoding="utf-8") as fh:
                for row in csv.reader(fh):
                    if row[0] in quero and (row[0] not in melhor or (row[3] == "1" and melhor[row[0]][3] != "1")):
                        melhor[row[0]] = row
        regs = []
        for cb in escolhidos[s.v]:
            row = melhor.get(cb)
            if not row:
                continue
            d = dict(zip(CAMPOS_CAND, row))
            razao, cap = empresa.get(cb, ("", 0.0))
            regs.append({
                "cnpj": cb + d["cnpj_ordem"] + d["cnpj_dv"], "razao_social": razao, "nome_fantasia": d["nome_fantasia"] or None,
                "percentual_match_cnae": float(d["pct"] or 0), "cnaes_alvo": [c for c in d["cnaes_alvo"].split(",") if c],
                "motivo_match": d["motivo"], "palavra_chave": d["palavra_chave"] or s.kw(_norm(razao)),
                "cnae_principal": d["cnae_fiscal_principal"], "cnae_secundaria": d["cnae_fiscal_secundaria"],
                "inicio_atividade": d["data_inicio_atividade"] or None, "capital_social": cap or None,
                "uf": d["uf"] or None, "municipio": d["municipio"] or None,
                "telefones": [t for t in d["telefones"].split("|") if t], "email": d["correio_eletronico"] or None,
                "decisor": (decisor.get(cb) or [None, None])[1]})
        with factory()() as db:
            ws = db.scalar(select(Workspace).where(Workspace.slug == e["workspace"]))
            lote = S.importar(db, ws, regs, "receita_arquivos", f"Receita {mes}", e.get("por") or "receita",
                              {"mes": mes, "candidatos": len(pct[s.v]), "limite": e.get("limite")}, vertical=s.v)
            db.flush()
            from bx.db.models import ProspectLead
            from bx.prospect import contatos
            hist = contatos.marcar(db, ws, list(db.scalars(select(ProspectLead).where(ProspectLead.batch_id == lote.id))),
                                   apollo_path=apollo_path())
            db.commit()
            lote_hist = hist
            e["resultado"][s.v] = {"candidatos": len(pct[s.v]), "importados": len(regs), "lote": lote.id, **(lote.stats or {}),
                                   "ja_chamados": lote_hist["ja_chamados"]}
        _salvar(e)
    for f in pasta().glob("*"):
        if f.name not in ("estado.json",) and not f.name.endswith(".zip"):
            f.unlink(missing_ok=True)
    e.setdefault("meses_importados", {})[e["workspace"]] = mes
    e.update(fase="concluido", arquivo=None, fim=_agora())
    _salvar(e)


# ------------------------------------------------------------------ automático (heartbeat do executor)

def workspaces_auto() -> set[str]:
    return {x.strip() for x in os.environ.get("BX_RECEITA_WORKSPACES", "binary").split(",") if x.strip()}


def talvez_automatico(db, ws) -> None:
    """Rotina: saiu base nova da Receita → baixa e importa sozinho (só lê dado público, não envia nada).
    Vale para os workspaces de BX_RECEITA_WORKSPACES (padrão: binary; o Core fica de fora por governança).
    Kill switch do workspace ou da integração prospect para a rotina. Olha a Receita no máximo a cada 12 h."""
    from sqlalchemy import select
    from bx.db.models import KillSwitchRow
    from bx.settings import get_settings
    if get_settings().env in ("test", "dev") or ws.is_demo or ws.slug not in workspaces_auto():
        return
    if _thread and _thread.is_alive():
        return
    travado = db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "prospect"))))
    if travado:
        return
    e = estado()
    if e.get("interrompido") and e.get("workspace") == ws.slug:
        iniciar(ws.slug, "agente:receita", e.get("mes"), e.get("verticais"), e.get("limite") or LIMITE_POR_SETOR)
        return
    ult = e.get("checado_em")
    if ult and (datetime.now(timezone.utc) - datetime.fromisoformat(ult)).total_seconds() < 12 * 3600:
        return
    e["checado_em"] = _agora()
    _salvar(e)
    with _http_factory() as http:
        novo = meses(http)[-1]
    if (e.get("meses_importados") or {}).get(ws.slug) == novo:
        return
    iniciar(ws.slug, "agente:receita", novo)


# ------------------------------------------------------------------ pipeline do agente (depois da base importada)

INTERVALO_ENRIQ_S = 20 * 60
_enriq: threading.Thread | None = None


def rotina_estado() -> dict:
    try:
        r = json.loads((pasta() / "rotina.json").read_text())
    except (OSError, ValueError):
        r = {}
    r["enriquecendo"] = bool(_enriq and _enriq.is_alive())
    return r


def _rotina_salvar(r: dict) -> None:
    r = {k: v for k, v in r.items() if k != "enriquecendo"}
    (pasta() / "rotina.json").write_text(json.dumps(r, ensure_ascii=False, default=str))


def talvez_enriquecer(db, ws, sincrono: bool = False) -> None:
    """O agente segue o pipeline do Fintech OS em cada setor: os leads que a Receita trouxe (já com CNAE, decisor e
    telefone validado) são enriquecidos com fonte em lotes, revezando os setores, a cada 20 min, em segundo plano.
    Respeita o modo da prospecção (on = busca de verdade) e o kill switch; a aprovação final continua do dono."""
    global _enriq
    from bx.settings import get_settings
    if not sincrono and (get_settings().env in ("test", "dev") or ws.is_demo or ws.slug not in workspaces_auto()):
        return
    if (_enriq and _enriq.is_alive()) or (_thread and _thread.is_alive()):
        return
    r = rotina_estado()
    ult = r.get("ultima")
    if ult and (datetime.now(timezone.utc) - datetime.fromisoformat(ult)).total_seconds() < INTERVALO_ENRIQ_S:
        return
    setores = list(P.PERFIS)
    vez = setores[(setores.index(r["vertical"]) + 1) % len(setores)] if r.get("vertical") in setores else setores[0]
    r.update(ultima=_agora(), vertical=vez)
    _rotina_salvar(r)

    def roda():
        from sqlalchemy import select
        from bx.api.prospect import search_factory
        from bx.db.models import Workspace
        from bx.db.session import factory
        from bx.prospect import service as S
        extra = {}
        try:
            extra = passos_do_agente(ws.id, vez)
        except Exception as ex:   # noqa: BLE001
            extra = {"erro_historico": str(ex)[:200]}
        try:
            with factory()() as s:
                w = s.scalar(select(Workspace).where(Workspace.id == ws.id))
                res = S.enriquecer(s, w, search_factory, vertical=vez)
                s.commit()
        except Exception as ex:   # noqa: BLE001 — falha vira nota na tela; nada é enviado
            res = {"erro": str(ex)[:200]}
        try:
            extra |= conferir_finalistas(ws.id, vez)
        except Exception as ex:   # noqa: BLE001
            extra["erro_chatwoot"] = str(ex)[:200]
        res = {**res, **extra}
        r2 = rotina_estado()
        r2.setdefault("por_setor", {})[vez] = {**{k: v for k, v in res.items() if k != "vertical"}, "em": _agora()}
        _rotina_salvar(r2)

    if sincrono:
        roda()
        return
    _enriq = threading.Thread(target=roda, name="prospect-enriquecer", daemon=True)
    _enriq.start()


def apollo_path() -> Path:
    return pasta() / "apollo.json"


APOLLO_INTERVALO_S = 12 * 3600


def passos_do_agente(ws_id, vertical: str) -> dict:
    """Antes de enriquecer: lista do Apollo atualizada (a cada 12 h) e 'já chamamos?' nos leads do setor
    (novos ou checados há mais de 1 dia)."""
    from datetime import timedelta
    from sqlalchemy import or_, select
    from bx.db.models import ProspectLead, Workspace
    from bx.db.session import factory
    from bx.prospect import apollo, contatos
    out: dict = {}
    r = rotina_estado()
    ult = r.get("apollo_em")
    if apollo.configurado() and (not ult or (datetime.now(timezone.utc) - datetime.fromisoformat(ult)).total_seconds() > APOLLO_INTERVALO_S):
        r["apollo_em"] = _agora()
        try:
            r["apollo"] = apollo.sincronizar(apollo_path())
        except Exception as ex:   # noqa: BLE001
            r["apollo"] = {"erro": str(ex)[:200]}
        _rotina_salvar(r)
        out["apollo"] = r["apollo"]
    with factory()() as db:
        ws = db.get(Workspace, ws_id)
        velho = datetime.now(timezone.utc) - timedelta(days=1)
        leads = list(db.scalars(select(ProspectLead).where(
            ProspectLead.workspace_id == ws_id, ProspectLead.vertical == vertical,
            ProspectLead.stage.in_(("filtrado", "validado", "enriquecido")),
            or_(ProspectLead.historico_em.is_(None), ProspectLead.historico_em < velho)).limit(3000)))
        if leads:
            out["historico"] = contatos.marcar(db, ws, leads, apollo_path=apollo_path())
            db.commit()
    return out


def conferir_finalistas(ws_id, vertical: str, limite: int = 15) -> dict:
    """Leads enriquecidos (prontos para a sua aprovação): confirma ao vivo no Chatwoot, em todas as contas."""
    from sqlalchemy import select
    from bx.db.models import ProspectLead, Workspace
    from bx.db.session import factory
    from bx.prospect import contatos
    with factory()() as db:
        ws = db.get(Workspace, ws_id)
        cand = [l for l in db.scalars(select(ProspectLead).where(
            ProspectLead.workspace_id == ws_id, ProspectLead.vertical == vertical, ProspectLead.stage == "enriquecido",
            ProspectLead.suppressed.is_(False)).order_by(ProspectLead.score.desc()).limit(200))
            if not (l.historico or {}).get("chatwoot_vivo")][:limite]
        if not cand:
            return {}
        r = contatos.chatwoot_vivo(cand)
        if "pulado" not in r:
            contatos.marcar(db, ws, cand, apollo_path=apollo_path())
        db.commit()
        return {"chatwoot": r}
