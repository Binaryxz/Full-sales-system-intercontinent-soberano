"""Cofre de segredos do servidor: um arquivo no disco persistente do app (modo 600), fora do Git, do banco, do log
e das variáveis de ambiente (que no Flux são públicas).

Só o superadmin grava, pela tela de Integrações. Os valores nunca voltam pela API: ela só diz se cada um está definido.
Variável de ambiente, quando existe, tem precedência (útil em desenvolvimento e nos testes).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

NOMES = {
    "binary_plat_key": "Binary plat · chave da API (abliterated)",
    "binary_plat_url": "Binary plat · URL da API",
    "polimata_url": "Polímata · URL do MCP",
    "polimata_token": "Polímata · token",
    "chatwoot_token": "Chatwoot · token de acesso (leitura das conversas)",
    "meta_token": "Meta · token da Graph API (WhatsApp)",
    "anthropic_key": "Anthropic · chave da API (IA Geral com Opus 5.5)",
}
SEGREDOS = {"binary_plat_key", "polimata_token", "chatwoot_token", "meta_token", "anthropic_key"}

# Demais chaves dos handoffs: (variáveis que aparecem nos documentos, nome no cofre, rótulo, é segredo?).
# Segredos de infraestrutura interna dos outros sistemas (senha de Postgres/ClickHouse/Grafana/Langfuse, NEXTAUTH,
# ENCRYPTION_KEY, DATABASE_URL) ficam de fora de propósito: não servem ao bxsales e só aumentariam o risco.
EXTRAS = [
    (("META_ADS_TOKEN", "META_USER_TOKEN", "STUDIO_IG_TOKEN"), "meta_ads_token", "Meta · token normal (anúncios e Instagram; o de WhatsApp fica no campo acima)", True),
    (("META_AD_ACCOUNT_ID",), "meta_ad_account", "Meta · conta de anúncios (act_…)", False),
    (("META_WABA_ID",), "meta_waba_id", "Meta · WhatsApp Business Account ID", False),
    (("META_PHONE_NUMBER_ID",), "meta_phone_id", "Meta · Phone Number ID", False),
    (("GITHUB_TOKEN", "GH_TOKEN"), "github_token", "GitHub · token (issues no repositório, para a IA pedir mudanças de código)", True),
    (("GITHUB_REPO",), "github_repo", "GitHub · repositório do bxsales (dono/nome)", False),
    (("GITHUB_TOKEN", "GH_TOKEN"), "github_token", "GitHub · token (issues no repositório, para a IA pedir mudanças de código)", True),
    (("GITHUB_REPO",), "github_repo", "GitHub · repositório do bxsales (dono/nome)", False),
    (("APROVACAO_WHATSAPP",), "aprovacao_whatsapp", "Aprovações · seu WhatsApp para avisos de operação crítica (+55…)", False),
    (("APROVACAO_TEMPLATE",), "aprovacao_template", "Aprovações · modelo WhatsApp aprovado para fora da janela de 24h (nome:pt_BR)", False),
    (("META_APP_ID",), "meta_app_id", "Meta · App ID", False),
    (("META_APP_SECRET",), "meta_app_secret", "Meta · App Secret", True),
    (("META_VERIFY_TOKEN",), "meta_verify_token", "Meta · token de verificação do webhook", True),
    (("CHATWOOT_ACCOUNT_ID",), "chatwoot_conta", "Chatwoot · conta principal", False),
    (("TWENTY_API_KEY", "TWENTY_API_TOKEN", "CRM_API_TOKEN"), "twenty_key", "Twenty CRM · chave da API", True),
    (("TWENTY_URL", "TWENTY_BASE_URL", "CRM_BASE_URL"), "twenty_url", "Twenty CRM · URL", False),
    (("ZOHO_CLIENT_ID",), "zoho_client_id", "Zoho · client ID", False),
    (("ZOHO_CLIENT_SECRET",), "zoho_client_secret", "Zoho · client secret", True),
    (("ZOHO_REFRESH_TOKEN",), "zoho_refresh_token", "Zoho · refresh token", True),
    (("ZOHO_ACCOUNT_ID",), "zoho_conta", "Zoho · conta", False),
    (("ZOHO_DC",), "zoho_dc", "Zoho · região da conta (com, eu, in...)", False),
    (("ELEVENLABS_API_KEY",), "elevenlabs_key", "ElevenLabs · chave da API (voz dos vídeos)", True),
    (("APIFY_TOKEN",), "apify_token", "Apify · token (coleta)", True),
    (("APOLLO_API_KEY",), "apollo_key", "Apollo · chave (prospecção)", True),
    (("SERPAPI_KEY",), "serpapi_key", "SerpAPI · chave (busca)", True),
    (("COMPANIES_HOUSE_API_KEY",), "companies_house_key", "Companies House · chave (UK)", True),
    (("FCA_API_KEY",), "fca_key", "FCA · chave (UK)", True),
    (("OPENCORPORATES_API_TOKEN",), "opencorporates_token", "OpenCorporates · token", True),
    (("UNIPILE_API_KEY",), "unipile_key", "Unipile · chave (LinkedIn)", True),
    (("UNIPILE_ACCOUNT_ID",), "unipile_conta", "Unipile · conta", False),
    (("CALCOM_API_KEY",), "calcom_key", "Cal.com · chave (agenda)", True),
    (("CALENDLY_TOKEN",), "calendly_token", "Calendly · token (agenda)", True),
    (("EVO_KEY",), "evolution_key", "Evolution API · chave (WhatsApp)", True),
    (("EVO_URL",), "evolution_url", "Evolution API · URL", False),
    (("S3_ACCESS_KEY",), "s3_access_key", "S3 · access key (mídia)", True),
    (("S3_SECRET_KEY",), "s3_secret_key", "S3 · secret key (mídia)", True),
    (("STUDIO_YT_CLIENT_ID",), "youtube_client_id", "YouTube · client ID", False),
    (("STUDIO_YT_CLIENT_SECRET",), "youtube_client_secret", "YouTube · client secret", True),
    (("OMNICHANNEL_API_TOKEN",), "omnichannel_token", "Omnichannel · token", True),
    (("BRAVE_API_KEY", "BRAVE_KEY", "BRAVE_SEARCH_KEY"), "brave_key", "Brave Search · chave (enriquecer leads com site e LinkedIn)", True),
    (("SMTP_HOST",), "smtp_host", "E-mail · servidor SMTP (Zoho: smtp.zoho.com)", False),
    (("SMTP_PORT",), "smtp_port", "E-mail · porta SMTP (465 SSL ou 587 TLS)", False),
    (("SMTP_USER", "SMTP_USERNAME"), "smtp_user", "E-mail · usuário SMTP (o endereço inteiro)", False),
    (("SMTP_PASSWORD", "SMTP_PASS"), "smtp_password", "E-mail · senha de app do Zoho", True),
    (("EMAIL_FROM", "SMTP_FROM"), "email_from", "E-mail · remetente", False),
    (("BACKUP_CODIGO",), "backup_codigo", "Backup · código da cópia criptografada (gerado pelo sistema)", True),
]
SEM_REGRA_DE_TAMANHO = {"smtp_password"}   # senha de app do Zoho tem 12 caracteres, sem número obrigatório
for _envs, _nome, _rot, _seg in EXTRAS:
    NOMES[_nome] = _rot
    if _seg:
        SEGREDOS.add(_nome)
_lock = threading.Lock()


def caminho() -> Path:
    if os.environ.get("BX_COFRE"):
        return Path(os.environ["BX_COFRE"])
    if Path("/app").is_dir() and os.access("/app", os.W_OK):
        return Path("/app/bxdata/cofre.json")
    return Path(os.environ.get("BX_APP_ROOT", ".")) / ".cofre.json"


def _ler() -> dict:
    p = caminho()
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def get(nome: str) -> str | None:
    v = os.environ.get("BX_" + nome.upper()) or _ler().get(nome)
    return v or None


def definir(nome: str, valor: str | None) -> None:
    if nome not in NOMES:
        raise KeyError(nome)
    with _lock:
        d = _ler()
        if valor:
            d[nome] = valor.strip()
        else:
            d.pop(nome, None)
        p = caminho()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.replace(tmp, p)


def estado() -> list[dict]:
    d = _ler()
    out = []
    for nome, rotulo in NOMES.items():
        env = bool(os.environ.get("BX_" + nome.upper()))
        v = os.environ.get("BX_" + nome.upper()) or d.get(nome)
        item = {"nome": nome, "rotulo": rotulo, "definido": bool(v), "origem": "ambiente" if env else ("cofre" if v else None),
                "segredo": nome in SEGREDOS, "testado": (d.get("_testado") or {}).get(nome)}
        if v and nome not in SEGREDOS:
            item["valor"] = v   # URLs não são segredo
        out.append(item)
    return out


def chatwoot_token() -> str | None:
    from bx.settings import get_settings
    t = get_settings().chatwoot_token
    return t.get_secret_value() if t else get("chatwoot_token")


# ------------------------------------------------------------------ importação de arquivo (handoffs, .env)
import re as _re
import zipfile as _zip
import io as _io

MAPA = {"CHATWOOT_API_TOKEN": "chatwoot_token", "CHATWOOT_TOKEN": "chatwoot_token", "META_ACCESS_TOKEN": "meta_token",
        "GRAPH_API_TOKEN": "meta_token", "WHATSAPP_TOKEN": "meta_token", "ANTHROPIC_API_KEY": "anthropic_key",
        "BINARY_PLAT_API_KEY": "binary_plat_key", "BINARY_API_KEY": "binary_plat_key", "BINARY_PLAT_URL": "binary_plat_url",
        "POLIMATA_TOKEN": "polimata_token", "POLIMATA_URL": "polimata_url"}
for _envs, _nome, _rot, _seg in EXTRAS:
    for _e in _envs:
        MAPA[_e] = _nome
_LINHA = _re.compile(r"\b(" + "|".join(sorted(MAPA, key=len, reverse=True)) + r")\b\s*[=:]\s*[\"']?([^\s\"'`#,;]{1,400})")
_FALSOS = ("xxx", "changeme", "seu_token", "your_", "example", "placeholder", "cole_aqui", "coleaqui", "preencha", "...")
_OUTRA_CHAVE = _re.compile(r"^[A-Z][A-Z0-9_]{2,}=")   # "META_WABA_ID=META_PHONE_NUMBER_ID=": a linha ficou sem valor


def candidatos(nome: str, dados: bytes) -> dict[str, list[str]]:
    """Nome do segredo -> valores encontrados (na ordem, sem repetir). Lê .md/.txt/.env/.yaml/.json e .zip com eles."""
    textos: list[str] = []
    if nome.lower().endswith(".zip"):
        with _zip.ZipFile(_io.BytesIO(dados)) as z:
            for i in z.infolist()[:2000]:
                if i.file_size < 2_000_000 and _re.search(r"\.(md|txt|env|ya?ml|json|example|sh|py|cfg|ini)$|(^|/)\.env", i.filename, _re.I):
                    textos.append(z.read(i).decode("utf-8", "ignore"))
    else:
        textos.append(dados.decode("utf-8", "ignore"))
    out: dict[str, list[str]] = {}
    for t in textos:
        for chave, valor in _LINHA.findall(t):
            nome_c = MAPA[chave]
            if any(f in valor.lower() for f in _FALSOS) or valor.startswith(("$", "<", "{")) or _OUTRA_CHAVE.match(valor) or \
                    not valor.strip(".-_*") or \
                    "}" in valor or (nome_c in SEGREDOS and nome_c not in SEM_REGRA_DE_TAMANHO and (len(valor) < 16 or not any(c.isdigit() for c in valor))) or \
                    (nome_c in SEM_REGRA_DE_TAMANHO and len(valor) < 8):
                continue
            lst = out.setdefault(MAPA[chave], [])
            if valor in lst:
                lst.remove(valor)
            lst.insert(0, valor)   # como num .env, a última atribuição vale: ela é a primeira candidata
    return out


TESTAVEIS = {"binary_plat_key", "chatwoot_token", "meta_token", "meta_ads_token", "anthropic_key", "elevenlabs_key", "calendly_token"}


def validar(nome: str, valor: str, http, achados: dict | None = None) -> bool | None:
    """Testa o token no serviço antes de guardar (falha fechado: erro de rede conta como inválido).
    None = não há teste para esta chave (é guardada como 'não testada'). Nunca põe segredo em URL."""
    from bx.settings import get_settings
    if nome not in TESTAVEIS:
        return None
    try:
        if nome == "chatwoot_token":
            r = http.get(get_settings().chatwoot_url.rstrip("/") + "/api/v1/profile", headers={"api_access_token": valor})
        elif nome in ("meta_token", "meta_ads_token"):
            r = http.get("https://graph.facebook.com/v21.0/me", headers={"Authorization": f"Bearer {valor}"})
        elif nome == "anthropic_key":
            r = http.get("https://api.anthropic.com/v1/models", headers={"x-api-key": valor, "anthropic-version": "2023-06-01"})
        elif nome == "binary_plat_key":
            url = ((achados or {}).get("binary_plat_url") or [None])[0] or get("binary_plat_url") or get_settings().binary_plat_url
            r = http.get(url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {valor}", "x-api-key": valor})
            return False if r.status_code in (401, 403) else True if r.status_code == 200 else None   # plat fora do ar não descarta a chave
        elif nome == "elevenlabs_key":
            r = http.get("https://api.elevenlabs.io/v1/user", headers={"xi-api-key": valor})
        else:
            r = http.get("https://api.calendly.com/users/me", headers={"Authorization": f"Bearer {valor}"})
        return r.status_code == 200
    except Exception:
        return False


def testado(nome: str) -> bool | None:
    return (_ler().get("_testado") or {}).get(nome)


def marcar_teste(nome: str, ok: bool | None) -> None:
    with _lock:
        d = _ler()
        t = dict(d.get("_testado") or {})
        t[nome] = ok
        d["_testado"] = t
        p = caminho()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.replace(tmp, p)
