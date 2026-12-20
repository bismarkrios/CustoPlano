"""Página do diagnóstico grátis: formulário sem JavaScript, pedido guardado e e-mail ao contato@.
Rodar com:  CP_BANCO=/tmp/diag.db CP_SECRET=x CP_COPIAS_AUTO=0 CP_CODIGO_EQUIPE=0 python teste_diagnostico.py
"""
import sys

import app
import banco
import correio

falhas = []
enviados = []


def checar(cond, msg):
    if not cond:
        falhas.append(msg)


correio.enviar = lambda para, assunto, texto: enviados.append((para, assunto, texto))
c = app.app.test_client()

r = c.get("/diagnostico")
html = r.get_data(as_text=True)
checar(r.status_code == 200 and "Diagnóstico grátis" in html, "página não abriu")
checar("script-src 'none'" in r.headers.get("Content-Security-Policy", ""), "página sem a trava de JavaScript")
checar("<script" not in html, "página com script")
checar("R$" not in html, "página com preço")

ok = {"nome": "Ana", "construtora": "Construtora Teste", "email": "ana@teste.com", "obra": "Residencial Teste"}
r = c.post("/diagnostico", data=ok)
checar(r.status_code == 200 and "Pedido recebido" in r.get_data(as_text=True), f"pedido válido recusado: {r.status_code}")
checar(len(enviados) == 1 and enviados[0][0] == "contato@custoplano.com.br" and "ana@teste.com" in enviados[0][2], f"e-mail errado: {enviados}")
with banco.conectar() as con:
    p = con.execute("SELECT * FROM pedidos_diagnostico").fetchall()
checar(len(p) == 1 and p[0]["enviado"] == 1 and p[0]["construtora"] == "Construtora Teste", "pedido não guardado")

# origem do pedido: ?origem= do link (pelo endereço de onde veio o formulário); valor fora da lista vira "direto"
c.post("/diagnostico", data=dict(ok, construtora="Via Insta"), headers={"Referer": "https://custoplano.com.br/diagnostico?origem=instagram"})
c.post("/diagnostico", data=dict(ok, construtora="Via Lixo"), headers={"Referer": "https://custoplano.com.br/diagnostico?origem=<script>"})
with banco.conectar() as con:
    og = {r["construtora"]: r["origem"] for r in con.execute("SELECT construtora, origem FROM pedidos_diagnostico")}
checar(og.get("Via Insta") == "instagram" and og.get("Via Lixo") == "direto" and og.get("Construtora Teste") == "direto", f"origem errada: {og}")
checar("Origem: instagram" in enviados[-2][2], "e-mail sem a origem")
app.TENTATIVAS.clear()

# robô (campo escondido) não gera pedido nem e-mail
antes = len(enviados)
c.post("/diagnostico", data=dict(ok, site="http://spam"))
checar(len(enviados) == antes, "robô gerou e-mail")

# dados faltando ou inválidos
checar(c.post("/diagnostico", data=dict(ok, email="nao-e-email")).status_code == 400, "aceitou e-mail inválido")
checar(c.post("/diagnostico", data=dict(ok, obra="")).status_code == 400, "aceitou obra vazia")
checar(c.post("/diagnostico", data=dict(ok, nome="x" * 121)).status_code == 400, "aceitou nome longo")
r = c.post("/diagnostico", data=dict(ok, nome="<script>alert(1)</script>"))
checar("<script>alert" not in r.get_data(as_text=True), "devolveu HTML sem escapar")

# limite por IP: 5 pedidos em 15 minutos
for _ in range(5):
    r = c.post("/diagnostico", data=ok)
checar(r.status_code == 429, f"sem limite por IP: {r.status_code}")

# e-mail fora do ar: o pedido fica guardado
def falha(*a):
    raise RuntimeError("fora")
correio.enviar = falha
app.TENTATIVAS.clear()
r = c.post("/diagnostico", data=dict(ok, construtora="Sem Email"))
with banco.conectar() as con:
    q = con.execute("SELECT enviado FROM pedidos_diagnostico WHERE construtora = 'Sem Email'").fetchone()
checar(r.status_code == 200 and q is not None and q["enviado"] == 0, "pedido sumiu quando o e-mail falhou")

if falhas:
    print("FALHOU:\n- " + "\n- ".join(falhas))
    sys.exit(1)
print("ok: diagnóstico grátis")
