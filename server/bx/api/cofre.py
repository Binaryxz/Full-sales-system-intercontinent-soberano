"""Cofre: o superadmin grava chaves de integração; a API nunca devolve os valores secretos."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as Db

from bx import cofre
from bx.api.deps import current_user
from bx.auth.core import audit
from bx.db.models import User
from bx.db.session import get_db

router = APIRouter(prefix="/api")


def _super(user: User = Depends(current_user)) -> User:
    if not user.is_superadmin:
        raise HTTPException(403, "só o superadmin mexe no cofre")
    return user


class SegredoIn(BaseModel):
    valor: str | None = Field(default=None, max_length=4000)


@router.get("/cofre")
def listar(user: User = Depends(_super)) -> dict:
    return {"itens": cofre.estado()}


@router.put("/cofre/{nome}")
def definir(nome: str, body: SegredoIn, user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    if nome not in cofre.NOMES:
        raise HTTPException(404, "segredo desconhecido")
    v = (body.valor or "").strip() or None
    if v and nome.endswith("_url") and not v.startswith("https://"):
        raise HTTPException(422, "a URL precisa começar com https://")
    cofre.definir(nome, v)
    audit(db, user.email, "cofre.definido" if v else "cofre.apagado", target=nome)   # nunca o valor
    db.commit()
    return {"itens": cofre.estado()}


_http_factory = None   # testes substituem


def guardar(db: Db, ator: str, nome_arquivo: str, dados: bytes, manter_testadas: bool = False) -> dict:
    """Acha as chaves no arquivo, testa e guarda. Com manter_testadas, chave que já passou no teste não é trocada."""
    import httpx
    from concurrent.futures import ThreadPoolExecutor
    try:
        achados = cofre.candidatos(nome_arquivo, dados)
    except Exception:
        raise HTTPException(422, "não consegui ler o arquivo")
    if manter_testadas:
        ja = {i["nome"] for i in cofre.estado() if i["definido"] and (i["testado"] is True or i["origem"] == "ambiente")}
        mantidas = {n: {"encontrados": len(v), "guardado": True, "testado": True, "mantida": True} for n, v in achados.items() if n in ja}
    else:
        ja, mantidas = set(), {}
    http = _http_factory() if _http_factory else httpx.Client(timeout=8)
    pares = [(n, v) for n, vs in achados.items() if n not in ja for v in vs[:4]]
    with ThreadPoolExecutor(max_workers=8) as ex:
        res = dict(zip(pares, ex.map(lambda nv: cofre.validar(nv[0], nv[1], http, achados), pares)))
    resultado = dict(mantidas)
    for nome, valores in sorted(achados.items()):
        if nome in ja:
            continue
        testes = [(v, res[(nome, v)]) for v in valores[:4]]
        bom = next((v for v, ok in testes if ok), None)
        sem_teste = all(ok is None for _, ok in testes)
        if bom is None and sem_teste:
            bom = valores[0]   # sem como testar: guarda o primeiro, marcado como não testado
        if bom:
            cofre.definir(nome, bom)
            cofre.marcar_teste(nome, None if sem_teste else True)
            audit(db, ator, "cofre.importado", target=nome, detail={"candidatos": len(valores), "testado": not sem_teste})
        resultado[nome] = {"encontrados": len(valores), "guardado": bool(bom), "testado": None if sem_teste else bool(bom)}
    return resultado


@router.post("/cofre/importar")
def importar(arquivo: UploadFile = File(...), user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    """Lê um handoff (.md, .env, .zip...) e guarda os tokens que o sistema usa, só os que o serviço aceitar.
    Nenhum valor volta na resposta nem vai para log. Síncrono (roda fora do loop) e com os testes em paralelo."""
    dados = arquivo.file.read()
    if len(dados) > 60_000_000:
        raise HTTPException(413, "arquivo grande demais")
    resultado = guardar(db, user.email, arquivo.filename or "", dados)
    db.commit()
    return {"resultado": resultado, "itens": cofre.estado()}
