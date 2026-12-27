"""Prospecção Brasil e scanner: regras portadas do repo docs e dos classificadores da Core (sem rede, sem banco)."""
import io
import zipfile

from bx.prospect import cnpj as C
from bx.prospect.enrich import Lead, investigar
from bx.prospect.phone import validar
from bx.scanner.classify import abertura, classificar
from bx.scanner.chatwoot import achados
from bx.scanner.store import account_map, split


def _receita(tmp):
    # arquivos brutos da Receita: sem cabeçalho, ';', Latin-1; Empresas dentro de .zip
    estab = [
        # basico;ordem;dv;matriz;fantasia;situacao;...;cnae_principal;cnae_secundaria;...;uf;municipio;ddd1;tel1;ddd2;tel2;...;email
        ["11111111", "0001", "11", "1", "PAGFACIL", "02", "", "", "", "", "20200101", "6619302", "7490104,6209100", "",
         "", "", "", "", "", "SP", "7107", "11", "87654321", "", "", "", "", "contato@pagfacil.com.br", "", ""],
        ["22222222", "0001", "22", "1", "PADARIA", "02", "", "", "", "", "20200101", "1091101", "", "", "", "", "", "", "",
         "MG", "4123", "31", "33334444", "", "", "", "", "", "", ""],
        ["33333333", "0001", "33", "1", "", "02", "", "", "", "", "20190101", "6201501", "", "", "", "", "", "", "", "RJ",
         "6001", "21", "999999999", "", "", "", "", "", "", ""],
        ["44444444", "0001", "44", "1", "GRANDE PAY", "02", "", "", "", "", "20100101", "6619302", "", "", "", "", "", "",
         "", "SP", "7107", "", "", "", "", "", "", "", "", ""],
        ["55555555", "0001", "55", "1", "BAIXADA PAY", "08", "", "", "", "", "20100101", "6619302", "", "", "", "", "", "",
         "", "SP", "7107", "", "", "", "", "", "", "", "", ""],          # baixada: fora
    ]
    (tmp / "ESTABELE0.csv").write_bytes("\n".join(";".join(r) for r in estab).encode("latin-1"))
    emp = ["11111111;PAGFACIL SOLUÇÕES DE PAGAMENTO LTDA;2062;49;100000,00;01;",
           "22222222;PADARIA DO ZÉ LTDA;2062;49;50000,00;01;",
           "33333333;XYZ FINTECH LTDA;2062;49;20000,00;01;",          # entra pela razão social
           "44444444;GRANDE PAY S.A.;2054;10;90000000,00;05;",        # passa do teto de capital
           "55555555;BAIXADA PAY LTDA;2062;49;1000,00;01;"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("K3241.EMPRECSV", "\n".join(emp).encode("latin-1"))
    (tmp / "Empresas0.zip").write_bytes(buf.getvalue())
    soc = ["11111111;2;JOAO SOCIO;***123456**;22;20200101;;;;;",            # 22 = sócio sem administração
           "11111111;2;MARIA ADMIN;***654321**;49;20210101;;;;;",            # 49 = sócio-administrador
           "33333333;2;ANA TITULAR;***111222**;65;20190101;;;;;"]
    (tmp / "SOCIOCSV0.csv").write_bytes("\n".join(soc).encode("latin-1"))
    return tmp


def test_filtro_receita_regras_do_guia(tmp_path):
    d = _receita(tmp_path)
    r = C.filtrar([str(d / "ESTABELE0.csv")], [str(d / "Empresas0.zip")], [str(d / "SOCIOCSV0.csv")])
    por = {l["cnpj"][:8]: l for l in r.leads}
    assert set(por) == {"11111111", "33333333"}                 # padaria fora, teto de capital, baixada fora
    pag = por["11111111"]
    assert pag["percentual_match_cnae"] == round(6 / 23, 2) and pag["motivo_match"] == "razao_social"  # "solucoes de pagamento"
    assert pag["decisor"]["nome"] == "MARIA ADMIN" and pag["decisor"]["administrador"]   # administrador vence o mais antigo
    assert "documento" not in pag["decisor"] and pag["email"] == "contato@pagfacil.com.br"
    assert por["33333333"]["motivo_match"] == "razao_social" and por["33333333"]["decisor"]["nome"] == "ANA TITULAR"
    assert r.stats["com_empresa"] == 3 and r.stats["apos_capital"] == 2
    r2 = C.filtrar([str(d / "ESTABELE0.csv")], [str(d / "Empresas0.zip")], filtro=C.Filtro(capital_maximo=None))
    assert "44444444" in {l["cnpj"][:8] for l in r2.leads}


def test_telefone_formato():
    assert validar("1187654321") == {"status": "valido", "tipo": "celular", "e164": "+5511987654321", "nove_adicionado": True}
    assert validar("(11) 3333-4444")["tipo"] == "fixo"
    assert validar("62999999999")["status"] == "suspeito_repetido"
    assert validar("123")["status"] == "invalido" and validar("")["status"] == "sem_numero"


def test_enriquecimento_so_com_fonte_e_sem_data_broker():
    res = {
        "linkedin": [{"titulo": "PagFacil | LinkedIn", "url": "https://www.linkedin.com/company/pagfacil",
                      "resumo": "Serviços financeiros · 11-50 employees"}],
        "site oficial": [{"titulo": "PagFacil CNPJ 11.111.111/0001-11", "url": "https://cnpj.biz/11111111000111", "resumo": "pagfacil"},
                         {"titulo": "PagFacil - pagamentos", "url": "https://www.pagfacil.com.br/sobre", "resumo": "PagFacil"}],
        "telefone": [{"titulo": "Contato PagFacil", "url": "https://www.pagfacil.com.br/contato",
                      "resumo": "PagFacil: (11) 98765-4321 · wa.me/5511987650000"},
                     {"titulo": "PagFacil telefone", "url": "https://telelistas.net/x", "resumo": "PagFacil (11) 3333-0000"}],
        "\"MARIA ADMIN\"": [{"titulo": "Maria Admin - CEO - PagFacil | LinkedIn", "url": "https://br.linkedin.com/in/maria-admin",
                             "resumo": ""}],
    }

    def search(q):
        return next((v for k, v in sorted(res.items(), key=lambda kv: -len(kv[0])) if k in q), [])
    e = investigar(Lead("PAGFACIL SOLUCOES DE PAGAMENTO LTDA", "PAGFACIL", "Sao Paulo", "SP", "MARIA ADMIN"), search, 50)
    assert e["site_oficial"] == "https://www.pagfacil.com.br"            # agregador de CNPJ ignorado
    assert e["telefone_comercial"] == "+5511987654321" and e["fontes"]["telefone_comercial"].endswith("/contato")
    assert e["whatsapp_publico"] == "+5511987650000"
    assert e["linkedin_decisor"] == "https://br.linkedin.com/in/maria-admin" and "telefone_decisor" not in e
    assert e["porte_linkedin"] == "11-50" and e["porte_ate_limite"] == "sim" and e["confianca"] == "alta"
    # porte acima do limite: para antes de gastar as outras buscas
    grande = investigar(Lead("PAGFACIL LTDA", "PAGFACIL", None, None, None), search, 10)
    assert grande["porte_ate_limite"] == "nao" and len(grande["buscas"]) == 1
    # juiz de IA não pode inventar URL fora dos resultados
    j = investigar(Lead("PAGFACIL LTDA", "PAGFACIL", None, None, None), search, None,
                   juiz=lambda s, u: '{"site_oficial": "https://inventado.com"}')
    assert j["site_oficial"] == "https://www.pagfacil.com.br"


def test_classificador_de_respostas():
    assert classificar("SAIR") == "optout" and classificar("*Dra Ana*: sair") == "optout"
    assert classificar("Onde você viu meu interesse? isso é golpe") == "reclamacao"
    assert classificar("Olá! Agradecemos seu contato. Em breve retornaremos.") == "robo"
    assert classificar("Sim") == "positivo" and classificar("Do que se trata?") == "pergunta"
    assert classificar("não tenho interesse") == "negativo"
    assert abertura("Olá, Dr. Carlos! Seu escritório 123 ...") == abertura("Olá, Dra. Ana! Seu escritório 999 ...")


def test_scanner_separa_workspaces_e_acha_problemas():
    snap = {"generated_at": "2026-12-27T00:00:00+00:00", "source": "x", "window_days": 30,
            "accounts": [{"id": 2, "name": "Binary"}, {"id": 9, "name": "Core"}],
            "inboxes": [{"account_id": 2, "account": "Binary", "id": 107, "name": "NewSales3", "channel": "Whatsapp",
                         "janela": {"sem_resposta_nossa": 7}, "primeira_resposta_mediana_min": 95.0},
                        {"account_id": 9, "account": "Core", "id": 112, "name": "Core BR", "channel": "Whatsapp"}],
            "openings": [{"account_id": 9, "inbox_id": 112, "inbox": "Core BR", "abertura": "ola! aqui e o douglas. vimos seu interesse",
                          "enviadas": 300, "taxa_resposta": 0.05, "taxa_positiva": 0.01, "taxa_optout": 0.04,
                          "taxa_reclamacao": 0.02, "taxa_falha": 0.1, "taxa_leitura": 0.4}],
            "meta_numbers": [{"inbox_id": 112, "inbox": "Core BR", "quality_rating": "RED"}],
            "conversations": [{"account_id": 2, "id": 1}, {"account_id": 9, "id": 2}, {"account_id": 99, "id": 3}]}
    partes = split(snap, account_map("2=binary,9=core"))
    assert [c["id"] for c in partes["binary"]["conversations"]] == [1] and partes["binary"]["meta_numbers"] == []
    assert [c["id"] for c in partes["core"]["conversations"]] == [2]
    textos = " | ".join(f["texto"] for f in partes["core"]["findings"] if f["nivel"] == "ruim")
    assert "RED" in textos and "reclamação" in textos and "interesse/cadastro" in textos
    b = " | ".join(f["texto"] for f in achados(partes["binary"]))
    assert "7 conversas com pessoa esperando" in b and "95 min" in b
