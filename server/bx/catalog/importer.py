"""Importa os "modelos" dos repositórios legados para o catálogo versionado da plataforma.

Modelos = templates de mensagem, prompts de agentes, bases de conhecimento, experimentos
pré-registrados, playbooks/rotinas, diários de aprendizado e configurações de play.

Cada item sai com proveniência (repo, commit, caminho, sha256 do arquivo de origem) e status
`pending_approval`: nada importado muda comportamento até alguém aprovar (regra "documento legado
não altera comportamento implicitamente"). Telefones e e-mails no conteúdo são redigidos.
Alegações comerciais (números, %, "x mais rápido") são listadas para virarem ClaimRule.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

PHONE = re.compile(r"(?<![\w/{])\+?\d[\d\s().-]{9,}\d(?![\w}])")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
CLAIM = re.compile(r"(\d[\d.,]*\s?(?:%|x\b|×|vezes|times|million|milhões|mil\b|bilh|billion|€|US\$|R\$)"
                   r"|€\s?\d|US\$\s?\d|R\$\s?\d)", re.I)
ALLOWED_EMAIL_DOMAINS = ("example.com", "corebr.io", "binaryxz.com")


@dataclass
class Source:
    repo: str
    commit: str
    path: str
    sha256: str


@dataclass
class CatalogItem:
    kind: str                 # template | prompt | knowledge | experiment | playbook | learning_log | play_config
    workspace: str            # binary | core
    key: str
    title: str
    source: Source
    content: Any
    product: str | None = None
    market: str | None = None
    channel: str | None = None
    language: str | None = None
    status: str = "pending_approval"
    claims: list[str] = field(default_factory=list)
    redactions: int = 0


def _commit(repo: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def redact(text: str) -> tuple[str, int]:
    n = 0

    def ph(m: re.Match) -> str:
        nonlocal n
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) < 10 or re.fullmatch(r"(19|20)\d{2}\D?\d{2}\D?\d{2}.*", m.group(0)):
            return m.group(0)  # datas e números curtos
        n += 1
        return "[telefone]"

    def em(m: re.Match) -> str:
        nonlocal n
        if m.group(0).lower().endswith(ALLOWED_EMAIL_DOMAINS):
            return m.group(0)
        n += 1
        return "[email]"

    text = PHONE.sub(ph, text)
    text = EMAIL.sub(em, text)
    return text, n


def _claims(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        if CLAIM.search(line):
            s = line.strip()[:200]
            if s and s not in out:
                out.append(s)
    return out[:40]


class Reader:
    def __init__(self, root: Path, repo: str):
        self.root, self.repo = root / repo, repo
        self.commit = _commit(self.root)

    def exists(self, rel: str) -> bool:
        return (self.root / rel).is_file()

    def src(self, rel: str) -> Source:
        data = (self.root / rel).read_bytes()
        return Source(self.repo, self.commit, rel, hashlib.sha256(data).hexdigest())

    def text(self, rel: str) -> tuple[str, int]:
        return redact((self.root / rel).read_text(encoding="utf-8"))

    def json(self, rel: str) -> tuple[Any, int]:
        t, n = self.text(rel)
        return json.loads(t), n


def _doc(r: Reader, rel: str, kind: str, ws: str, key: str, title: str, **kw) -> CatalogItem:
    t, n = r.text(rel)
    return CatalogItem(kind, ws, key, title, r.src(rel), t, claims=_claims(t), redactions=n, **kw)


def core_items(root: Path) -> Iterator[CatalogItem]:
    r = Reader(root, "agent_monitor_core")
    if r.exists("templates/core_templates.json"):
        data, n = r.json("templates/core_templates.json")
        for t in data:
            yield CatalogItem("template", "core", t["elementName"], t["elementName"], r.src("templates/core_templates.json"),
                              t, channel="whatsapp", language=t.get("language"), claims=_claims(t.get("body", "")),
                              redactions=n, market="br")
    if r.exists("ops/experimentos.json"):
        data, n = r.json("ops/experimentos.json")
        for e in data:
            yield CatalogItem("experiment", "core", e["id"], e.get("hipotese", e["id"])[:120], r.src("ops/experimentos.json"),
                              e, channel="whatsapp", market="br", redactions=n)
    for rel, kind, key, title in [
        ("agent_monitor/knowledge/core.md", "knowledge", "core-kb", "Base de conhecimento da Core"),
        ("ops/PLAYBOOK.md", "playbook", "core-playbook", "Operação diária da Core"),
        ("ops/APRENDIZADOS.md", "learning_log", "core-aprendizados", "Diário de aprendizados da Core"),
        ("ops/REFERENCIAS.md", "knowledge", "core-referencias", "Referências de mercado (evidências A/B/C)"),
    ]:
        if r.exists(rel):
            yield _doc(r, rel, kind, "core", key, title, market="br", language="pt_BR")
    if r.exists("ops/templates_log.json"):
        data, n = r.json("ops/templates_log.json")
        yield CatalogItem("learning_log", "core", "core-templates-log", "Ciclo de templates (Meta)",
                          r.src("ops/templates_log.json"), data, channel="whatsapp", redactions=n)
    if r.exists("agent_monitor/responder.py"):
        yield _doc(r, "agent_monitor/responder.py", "prompt", "core", "core-responder",
                   "Atendente Core: regras de conduta e schema de decisão", channel="whatsapp", language="pt_BR")


def binary_items(root: Path) -> Iterator[CatalogItem]:
    am = Reader(root, "agent_monitor")
    if am.exists("campanhas/ab_variants.json"):
        data, n = am.json("campanhas/ab_variants.json")
        for v in data:
            yield CatalogItem("template", "binary", f"am-{v['id']}", f"Variante A/B {v['id']}", am.src("campanhas/ab_variants.json"),
                              v, channel="whatsapp", market="br", claims=_claims(json.dumps(v, ensure_ascii=False)), redactions=n)
    for rel, kind, key, title in [
        ("operacao/PLAYBOOK.md", "playbook", "binary-playbook", "Operação diária Binary (Wati/Chatwoot)"),
        ("operacao/APRENDIZADOS.md", "learning_log", "binary-aprendizados", "Diário de aprendizados Binary"),
        ("campanhas/README.md", "playbook", "binary-campanhas", "Campanhas A/B Binary"),
    ]:
        if am.exists(rel):
            yield _doc(am, rel, kind, "binary", key, title, market="br", language="pt_BR")

    eu = Reader(root, "agentic_prospeccao_europa")
    if eu.exists("templates/whatsapp_templates.json"):
        data, n = eu.json("templates/whatsapp_templates.json")
        for t in data.get("templates", []):
            name = t.get("name") or t.get("elementName")
            yield CatalogItem("template", "binary", name, name, eu.src("templates/whatsapp_templates.json"), t,
                              product="fintech", channel="whatsapp", language=t.get("language"),
                              claims=_claims(json.dumps(t, ensure_ascii=False)), redactions=n)
    if eu.exists("config/settings.yaml"):
        yield _doc(eu, "config/settings.yaml", "play_config", "binary", "europa-settings",
                   "Prospecção Europa: alvos, janelas, blocos, follow-ups e experimentos", product="fintech")

    oc = Reader(root, "omnichannel_integrated")
    for rel, key, market, lang in [("prompts/europa.md", "voice-europa", None, "en"),
                                   ("prompts/binary_br.md", "voice-binary-br", "br", "pt_BR")]:
        if oc.exists(rel):
            yield _doc(oc, rel, "prompt", "binary", key, f"Agente de voz ({key})", product="fintech",
                       channel="voice", market=market, language=lang)
    if oc.exists("config/profiles.example.yaml"):
        yield _doc(oc, "config/profiles.example.yaml", "play_config", "binary", "voice-profiles",
                   "Perfis de ligação (horários, tentativas, consentimento)", channel="voice")

    mo = Reader(root, "momentum")
    if mo.exists("config/momentum.example.json"):
        data, n = mo.json("config/momentum.example.json")
        yield CatalogItem("play_config", "binary", "momentum-config", "Momentum: coleta, scoring, outreach, LGPD",
                          mo.src("config/momentum.example.json"), data, channel="instagram", market="br", redactions=n)
    for rel, key, title in [("src/play.ts", "momentum-play", "Play do Momentum (passos)"),
                            ("src/ai/sdr.ts", "momentum-sdr", "SDR de IA do Momentum")]:
        if mo.exists(rel):
            yield _doc(mo, rel, "prompt" if "sdr" in key else "playbook", "binary", key, title,
                       channel="instagram", language="pt_BR")

    ad = Reader(root, "agent_audit_ads")
    if ad.exists("ads_audit/rotina.py"):
        yield _doc(ad, "ads_audit/rotina.py", "playbook", "binary", "audit-ads-rotina", "Rotina semanal do Audit Ads")


def import_all(root: Path) -> list[dict]:
    items = list(core_items(root)) + list(binary_items(root))
    return [asdict(i) for i in items]


def main(root: str, out: str) -> None:
    data = import_all(Path(root))
    Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    by: dict[str, int] = {}
    for d in data:
        by[f"{d['workspace']}/{d['kind']}"] = by.get(f"{d['workspace']}/{d['kind']}", 0) + 1
    print(json.dumps({"total": len(data), "por_tipo": by,
                      "redacoes": sum(d["redactions"] for d in data),
                      "itens_com_alegacoes": sum(1 for d in data if d["claims"])}, ensure_ascii=False, indent=1))
