"""Backup do banco: cópia diária no servidor, cópia criptografada fora dele e restauração.

- `fazer()`: pg_dump comprimido, conferido (o arquivo é lido inteiro de volta) e guardado com permissão 600; ficam os
  últimos 7. Sessões de login não entram na cópia.
- Cópia de fora: só depois que o superadmin liga na tela. O sistema gera um código, mostrado uma única vez; o arquivo sai
  criptografado com ele e vai para a própria caixa do Zoho (nunca para contato). Sem o código ninguém abre o arquivo.
- As chaves do cofre NÃO entram na cópia: depois de perder o servidor, elas são importadas de novo.
- `restaurar()`: confere o arquivo, tira uma cópia de segurança do banco atual, troca tudo numa transação só e deixa o envio
  desligado: o que estava aprovado expira (pode já ter sido enviado depois da cópia) e as integrações voltam a dry-run.
- Falha de backup nunca derruba o site; aparece em "Começar o dia"."""
from __future__ import annotations

import base64
import glob
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

MANTER = 7
INTERVALO = timedelta(hours=24)
PARTE = 9_000_000          # anexo do Zoho: fica abaixo do limite mesmo nos planos menores
MAX_PARTES = 12
MAGICO = b"BXBK1"
_lock = threading.Lock()


class BackupErro(Exception):
    pass


def pasta() -> Path:
    if os.environ.get("BX_BACKUP_DIR"):
        return Path(os.environ["BX_BACKUP_DIR"])
    if Path("/app").is_dir() and os.access("/app", os.W_OK):
        return Path("/app/bxdata/backup")
    return Path(os.environ.get("BX_APP_ROOT", ".")) / ".backup"


def _estado() -> dict:
    try:
        return json.loads((pasta() / "estado.json").read_text())
    except (OSError, ValueError):
        return {}


def _salvar(**kw) -> None:
    p = pasta()
    p.mkdir(parents=True, exist_ok=True)
    tmp = p / "estado.tmp"
    tmp.write_text(json.dumps({**_estado(), **kw}))
    os.replace(tmp, p / "estado.json")


def copias() -> list[Path]:
    return sorted(pasta().glob("bx-*.dump"), reverse=True)


def estado() -> dict:
    from bx import cofre, email_zoho
    e = _estado()
    return {"copias": [{"nome": p.name, "bytes": p.stat().st_size} for p in copias()],
            "feito_em": e.get("feito_em"), "erro": e.get("erro"),
            "fora_ligado": bool(cofre.get("backup_codigo")), "fora_em": e.get("fora_em"), "fora_erro": e.get("fora_erro"),
            "zoho": email_zoho.configurado(), "rodando": _lock.locked()}


# ------------------------------------------------------------------ ferramentas do Postgres

def _bin(nome: str) -> str:
    try:
        import pgserver
        p = Path(pgserver.__file__).parent / "pginstall" / "bin" / nome
        if p.exists():
            return str(p)
    except Exception:   # noqa: BLE001 — sem o Postgres embutido, usa o do sistema
        pass
    achados = sorted(glob.glob(f"/usr/lib/postgresql/*/bin/{nome}"), key=lambda x: int(x.split("/")[4]), reverse=True)
    exe = achados[0] if achados else shutil.which(nome)
    if not exe:
        raise BackupErro(f"ferramenta {nome} não encontrada no servidor")
    return exe


def _conexao() -> tuple[list[str], dict]:
    """Argumentos e ambiente para pg_dump/pg_restore; a senha vai só no ambiente do processo."""
    from sqlalchemy.engine import make_url

    from bx.settings import get_settings
    u = make_url(get_settings().database_url)
    host = u.host or u.query.get("host")
    args = []
    for op, v in (("-h", host), ("-p", u.port or u.query.get("port")), ("-U", u.username)):
        if v:
            args += [op, str(v)]
    env = {**os.environ, **({"PGPASSWORD": str(u.password)} if u.password else {})}
    return [*args, "-d", u.database or "postgres"], env


def _rodar(nome: str, args: list[str], env: dict | None = None, prazo: int = 900) -> None:
    try:
        r = subprocess.run([_bin(nome), *args], env=env, capture_output=True, text=True, timeout=prazo)
    except subprocess.TimeoutExpired:
        raise BackupErro(f"{nome} passou do prazo")
    if r.returncode:
        raise BackupErro(f"{nome}: {(r.stderr or '').strip()[-300:] or r.returncode}")


def _conferir(arq: Path) -> None:
    """Lê o arquivo inteiro de volta: pega cópia cortada ou corrompida."""
    _rodar("pg_restore", ["-f", os.devnull, str(arq)])


def _despejar(prefixo: str) -> Path:
    p = pasta()
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)
    ult = copias()
    livre = shutil.disk_usage(p).free
    if livre < 300_000_000 + 2 * (ult[0].stat().st_size if ult else 0):
        raise BackupErro(f"pouco espaço no disco ({livre // 1_000_000} MB livres)")
    destino = p / f"{prefixo}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.dump"
    tmp = destino.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    try:
        con, env = _conexao()
        _rodar("pg_dump", [*con, "-Fc", "--no-owner", "--no-privileges", "--exclude-table-data=user_session", "-f", str(tmp)], env)
        _conferir(tmp)
        os.replace(tmp, destino)
    finally:
        tmp.unlink(missing_ok=True)
    return destino


# ------------------------------------------------------------------ criptografia

def novo_codigo() -> str:
    """160 bits, fácil de copiar."""
    c = base64.b32encode(secrets.token_bytes(20)).decode()
    return "-".join(c[i:i + 4] for i in range(0, 32, 4))


def _chave(codigo: str, sal: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    limpo = re.sub(r"[^A-Z2-7]", "", codigo.upper())
    if len(limpo) != 32:
        raise BackupErro("o código do backup tem 32 letras e números")
    return Scrypt(salt=sal, length=32, n=2 ** 15, r=8, p=1).derive(limpo.encode())


def cifrar(dados: bytes, codigo: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    sal, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return MAGICO + sal + nonce + AESGCM(_chave(codigo, sal)).encrypt(nonce, dados, MAGICO)


def decifrar(dados: bytes, codigo: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not dados.startswith(MAGICO):
        raise BackupErro("não é um arquivo de backup do bxsales")
    sal, nonce, corpo = dados[5:21], dados[21:33], dados[33:]
    try:
        return AESGCM(_chave(codigo, sal)).decrypt(nonce, corpo, MAGICO)
    except InvalidTag:
        raise BackupErro("código errado, arquivo incompleto ou partes fora de ordem")


# ------------------------------------------------------------------ fazer e mandar para fora

def mandar_fora(arq: Path) -> None:
    from bx import cofre, email_zoho
    codigo = cofre.get("backup_codigo")
    if not codigo:
        return
    dados = cifrar(arq.read_bytes(), codigo)
    partes = [dados[i:i + PARTE] for i in range(0, len(dados), PARTE)]
    if len(partes) > MAX_PARTES:
        raise BackupErro(f"a cópia tem {len(dados) // 1_000_000} MB, grande demais para e-mail")
    for n, parte in enumerate(partes, 1):
        nome = f"{arq.stem}.parte{n:02d}de{len(partes):02d}.bxb"
        email_zoho.guardar_na_caixa(f"bxsales: backup {arq.stem[3:]} ({n}/{len(partes)})",
                                    "Cópia criptografada do banco do bxsales.\n"
                                    "Para restaurar: Integrações > Backup > Restaurar, com todas as partes do mesmo dia e o código do backup.\n"
                                    "As chaves do cofre não estão nesta cópia.", nome, parte)


def fazer() -> dict:
    """Uma cópia agora. Erro fica registrado no estado (sem dado do banco) e é devolvido; nunca sobe."""
    if not _lock.acquire(blocking=False):
        raise BackupErro("já existe um backup rodando")
    try:
        agora = lambda: datetime.now(timezone.utc).isoformat()   # noqa: E731
        try:
            arq = _despejar("bx")
        except Exception as e:   # noqa: BLE001
            _salvar(erro=str(e)[:300] if isinstance(e, BackupErro) else type(e).__name__, tentado_em=agora())
            print(f"[backup] falhou: {type(e).__name__}", flush=True)
            return estado()
        _salvar(feito_em=agora(), tentado_em=agora(), erro=None)
        for velho in copias()[MANTER:]:
            velho.unlink(missing_ok=True)
        print(f"[backup] ok: {arq.stat().st_size // 1000} KB", flush=True)
        _fora(arq)
        return estado()
    finally:
        _lock.release()


def _fora(arq: Path) -> None:
    from bx import cofre
    if not cofre.get("backup_codigo"):
        return
    try:
        mandar_fora(arq)
        _salvar(fora_em=datetime.now(timezone.utc).isoformat(), fora_erro=None)
        print("[backup] cópia de fora ok", flush=True)
    except Exception as e:   # noqa: BLE001
        from bx.email_zoho import EmailErro
        _salvar(fora_erro=str(e)[:300] if isinstance(e, (BackupErro, EmailErro)) else type(e).__name__)
        print(f"[backup] cópia de fora falhou: {type(e).__name__}", flush=True)


def vencido(agora: datetime | None = None) -> bool:
    agora = agora or datetime.now(timezone.utc)
    e = _estado()
    def t(k):
        return datetime.fromisoformat(e[k]) if e.get(k) else None
    if t("tentado_em") and agora - t("tentado_em") < timedelta(hours=1):
        return False
    return t("feito_em") is None or agora - t("feito_em") >= INTERVALO or not copias()


def iniciar_rotina(atraso_s: int = 120) -> None:
    def laco():
        time.sleep(atraso_s)
        while True:
            try:
                if vencido():
                    fazer()
            except Exception:   # noqa: BLE001
                pass
            time.sleep(900)
    threading.Thread(target=laco, daemon=True, name="backup").start()


# ------------------------------------------------------------------ restaurar

def restaurar(dados: bytes, codigo: str | None, migrar=None) -> dict:
    """`dados` é o .bxb (partes já juntas) ou um .dump do próprio servidor."""
    if not _lock.acquire(blocking=False):
        raise BackupErro("há um backup rodando; espere terminar")
    arq = None
    try:
        if dados.startswith(MAGICO):
            dados = decifrar(dados, codigo or "")
        if not dados.startswith(b"PGDMP"):
            raise BackupErro("não é um arquivo de backup do bxsales")
        pasta().mkdir(parents=True, exist_ok=True)
        arq = pasta() / "restaurar.tmp"
        fd = os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(dados)
        _conferir(arq)
        antes = _despejar("antes-da-restauracao")
        for velho in sorted(pasta().glob("antes-da-restauracao-*.dump"), reverse=True)[2:]:
            velho.unlink(missing_ok=True)
        # Esquema novo e vazio + cópia, tudo numa transação: se algo falhar, o banco fica como estava. Apagar tabela por
        # tabela (--clean) deixaria para trás as que só existem numa versão mais nova do sistema.
        sql = pasta() / "restaurar.sql"
        try:
            _rodar("pg_restore", ["--no-owner", "--no-privileges", "-f", str(sql), str(arq)])
            os.chmod(sql, 0o600)
            con, env = _conexao()
            _rodar("psql", [*con, "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction",
                            "-c", "SET lock_timeout='60s'", "-c", "DROP SCHEMA public CASCADE", "-c", "CREATE SCHEMA public",
                            "-f", str(sql), "-c", TRAVAR], env)
        finally:
            sql.unlink(missing_ok=True)
        (migrar or _migrar)()
        from bx.db.session import engine
        engine().dispose()
        _salvar(restaurado_em=datetime.now(timezone.utc).isoformat())
        print("[backup] banco restaurado; envios desligados", flush=True)
        return {"restaurado": True, "copia_anterior": antes.name}
    finally:
        if arq:
            arq.unlink(missing_ok=True)
        _lock.release()


# Roda dentro da mesma transação da restauração: nunca existe um instante com o banco antigo e o envio ligado.
TRAVAR = ("UPDATE public.exec_action SET status='expirado', motivo='backup restaurado: confira antes de mandar de novo' "
          "WHERE status IN ('aprovado','em_envio');"
          "UPDATE public.integration_setting SET mode='dry_run' WHERE mode IN ('on','canary','allowlist');")


def _migrar() -> None:
    from types import SimpleNamespace

    from bx.cli import cmd_migrate
    cmd_migrate(SimpleNamespace())
