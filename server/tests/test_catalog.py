import json
from pathlib import Path

from bx.catalog.importer import _claims, redact

SEED = Path(__file__).parents[1] / "bx/catalog/seed/legacy_catalog.json"


def test_redact_phones_and_personal_emails_but_not_dates_or_company_domains():
    out, n = redact("Fale com +55 11 99999-0000 ou joao.silva@gmail.com; contato@corebr.io; em 2026-11-10.")
    assert "[telefone]" in out and "[email]" in out and "contato@corebr.io" in out and "2026-11-10" in out
    assert n == 2


def test_claims_are_flagged():
    assert _claims("about 10x faster and 40% cheaper\nolá") == ["about 10x faster and 40% cheaper"]


def test_seed_is_pending_with_provenance_and_no_raw_phones():
    data = json.loads(SEED.read_text())
    assert len(data) >= 40
    assert all(d["status"] == "pending_approval" for d in data)
    assert all(len(d["source"]["sha256"]) == 64 and len(d["source"]["commit"]) == 40 for d in data)
    assert {d["workspace"] for d in data} == {"binary", "core"}
    raw = SEED.read_text()
    out, n = redact(raw)
    assert n == 0, "telefone ou e-mail pessoal no catálogo"
