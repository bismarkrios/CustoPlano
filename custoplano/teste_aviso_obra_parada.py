"""Aviso de obra paralisada (Lei 14.133/2021, art. 115, § 6º): dias sem medição, texto da equipe e PDF.
Obra privada: alerta só para a equipe, sem PDF. Obra pública (marcada na Administração): cliente vê e baixa o PDF.
Rodar com:  CP_BANCO=/tmp/parada.db CP_SECRET=x CP_COPIAS_AUTO=0 CP_CODIGO_EQUIPE=0 python teste_aviso_obra_parada.py
"""
import datetime as dt
import sys

import app
import banco
import resumo

falhas = []


def checar(cond, msg):
    if not cond:
        falhas.append(msg)


def entrar(email, senha="senha-forte-123"):
    c = app.app.test_client()
    r = c.post("/api/login", json={"email": email, "senha": senha})
    assert r.status_code == 200, (email, r.get_json())
    return c


obra = banco.criar_obra("Escola Municipal Teste")
eng = banco.criar_usuario("eng@teste.com", "senha-forte-123", "Eng")
banco.definir_acesso(eng, obra, "editor")
lei = banco.criar_usuario("leitor@teste.com", "senha-forte-123", "Leitor")
banco.definir_acesso(lei, obra, "leitor")
outra = banco.criar_obra("Outra obra")
estranho = banco.criar_usuario("x@teste.com", "senha-forte-123", "X")
banco.definir_acesso(estranho, outra, "editor")

hoje = dt.date.today()
# sem cronograma: nada a avisar
checar(resumo.dias_sem_medicao(obra) == (0, None), "obra sem cronograma deveria dar 0 dias")

# cronograma com data de status de 45 dias atrás
ds = (hoje - dt.timedelta(days=45)).isoformat()
banco.salvar_cronograma(obra, "obra.xml", "<Project/>", "duracao", ds, {})
checar(resumo.dias_sem_medicao(obra) == (45, ds), f"dias errados: {resumo.dias_sem_medicao(obra)}")

adm = banco.criar_usuario("adm@teste.com", "senha-forte-123", "Equipe")
banco.tornar_admin(adm)
ac = entrar("adm@teste.com")
ac.post("/api/obra/abrir", json={"id": obra})

# obra privada (padrão): o cliente não vê nada, a equipe vê; PDF público não sai para ninguém
checar(not banco.obra_publica(obra), "obra nova devia nascer privada")
c = entrar("eng@teste.com")
r = c.get("/api/paralisacao").get_json()
checar(r["dias"] == 0 and r["ultima"] is None and r["publica"] is False, f"obra privada mostrou alerta ao cliente: {r}")
checar(c.post("/api/paralisacao", json={"motivo": "x"}).status_code == 403, "cliente gravou paralisação em obra privada")
checar(c.get("/api/paralisacao.pdf").status_code == 403, "PDF público saiu de obra privada (cliente)")
r = ac.get("/api/paralisacao").get_json()
checar(r["dias"] == 45 and r["publica"] is False, f"equipe não viu o alerta da obra privada: {r}")
checar(ac.post("/api/paralisacao", json={"motivo": "Interna"}).status_code == 200, "equipe não gravou em obra privada")
checar(ac.get("/api/paralisacao.pdf").status_code == 403, "PDF público saiu de obra privada (equipe)")
banco.salvar_paralisacao(obra, "", "", "")

# só a equipe marca a obra como pública
checar(c.post("/api/admin/obra/publica", json={"id": obra, "publica": True}).status_code == 403, "cliente marcou a obra como pública")
checar(ac.post("/api/admin/obra/publica", json={"id": 99999, "publica": True}).status_code == 404, "marcou obra inexistente")
r = ac.post("/api/admin/obra/publica", json={"id": obra, "publica": True})
checar(r.status_code == 200 and r.get_json()["publica"] is True and banco.obra_publica(obra), "equipe não marcou como pública")
checar(not banco.obra_publica(outra), "marcar uma obra mexeu na outra")

r = c.get("/api/paralisacao").get_json()
checar(r["dias"] == 45 and r["ultima"] == ds and r["limite"] == 30 and r["publica"] is True, f"GET errado: {r}")
checar(r["motivo"] == "" and r["responsavel"] == "" and r["reinicio"] == "", "campos deviam vir vazios")

# PDF sem dados preenchidos: sai com "a preencher", nada inventado
r = c.get("/api/paralisacao.pdf")
checar(r.status_code == 200 and r.data[:4] == b"%PDF", "PDF não gerado")

# salvar e validar
r = c.post("/api/paralisacao", json={"motivo": "Falta de repasse", "responsavel": "Secretaria de Obras", "reinicio": "2027-02-01"})
checar(r.status_code == 200 and r.get_json()["motivo"] == "Falta de repasse", f"não salvou: {r.get_json()}")
checar(c.post("/api/paralisacao", json={"reinicio": "31/02/2027"}).status_code == 400, "aceitou data inválida")
checar(c.post("/api/paralisacao", json={"motivo": "x" * 601}).status_code == 400, "aceitou motivo longo demais")
checar(banco.paralisacao(obra)["responsavel"] == "Secretaria de Obras", "inválido apagou o que estava salvo")
r = c.get("/api/paralisacao.pdf")
checar(r.status_code == 200 and "aviso-obra-paralisada" in r.headers.get("Content-Disposition", ""), "PDF sem nome certo")

# leitor vê mas não grava; outra obra não vê esta
lc = entrar("leitor@teste.com")
checar(lc.get("/api/paralisacao").get_json()["motivo"] == "Falta de repasse", "leitor não vê o aviso")
checar(lc.post("/api/paralisacao", json={"motivo": "y"}).status_code == 403, "leitor conseguiu gravar")
xc = entrar("x@teste.com")
checar(xc.get("/api/paralisacao").get_json()["motivo"] == "", "vazou o aviso para outra obra")
checar(app.app.test_client().get("/api/paralisacao").status_code == 401, "sem login abriu o aviso")

# desmarcar volta a esconder do cliente
ac.post("/api/admin/obra/publica", json={"id": obra, "publica": False})
checar(c.get("/api/paralisacao").get_json()["dias"] == 0, "obra desmarcada continuou mostrando o alerta ao cliente")
checar(c.get("/api/paralisacao.pdf").status_code == 403, "obra desmarcada continuou gerando PDF")

if falhas:
    print("FALHOU:\n- " + "\n- ".join(falhas))
    sys.exit(1)
print("ok: aviso de obra paralisada")
