"""Carteira do cliente (Suas obras): cada pessoa vê só as obras liberadas para ela, cada uma só com os números
dos serviços contratados e sem os avisos internos da equipe.
Rodar com:  CP_BANCO=/tmp/carteira.db CP_SECRET=x CP_COPIAS_AUTO=0 CP_CODIGO_EQUIPE=0 python teste_carteira.py
"""
import datetime as dt
import sys

import app
import banco

falhas = []


def checar(cond, msg):
    if not cond:
        falhas.append(msg)


def entrar(email, senha="senha-forte-123"):
    c = app.app.test_client()
    r = c.post("/api/login", json={"email": email, "senha": senha})
    assert r.status_code == 200, (email, r.get_json())
    return c


a = banco.criar_obra("Torre A", "Construtora Um", ["planejamento"])
b = banco.criar_obra("Torre B", "Construtora Um", ["qualidade"])
cc = banco.criar_obra("Torre C", "Construtora Um", ["planejamento", "custos", "qualidade"])
outra = banco.criar_obra("Obra de outro cliente", "Outra")
ds = (dt.date.today() - dt.timedelta(days=10)).isoformat()
banco.salvar_cronograma(a, "a.xml", "<Project/>", "duracao", ds, {})

dir_ = banco.criar_usuario("diretor@um.com", "senha-forte-123", "Diretor")
banco.definir_acesso(dir_, a, "leitor")
banco.definir_acesso(dir_, b, "editor")
banco.definir_acesso(dir_, cc, "leitor")
x = banco.criar_usuario("x@outra.com", "senha-forte-123", "X")
banco.definir_acesso(x, outra, "editor")

c = entrar("diretor@um.com")
r = c.get("/api/minhas-obras")
checar(r.status_code == 200, f"carteira não abriu: {r.status_code}")
obras = {o["id"]: o for o in r.get_json()["obras"]}
checar(set(obras) == {a, b, cc}, f"obras erradas na carteira: {sorted(obras)}")
oa, ob, oc = obras.get(a, {}), obras.get(b, {}), obras.get(cc, {})
checar(oa.get("ultima_medicao") == ds and "ppc" in oa, f"obra de planejamento sem medição/PPC: {oa}")
checar("ncs_abertas" not in oa and "indice_custo" not in oa, f"obra só de planejamento mostrou qualidade/custo: {oa}")
checar("real" not in ob and "ppc" not in ob and "indice_custo" not in ob and ob.get("ncs_abertas") == 0, f"obra só de qualidade mostrou prazo/custo: {ob}")
checar("indice_custo" in oc and "ncs_abertas" in oc and "ppc" in oc, f"obra com os 3 serviços incompleta: {oc}")
for o in obras.values():
    checar(not ({"alertas", "faltas", "aviso_enviado", "dias_sem_medicao"} & set(o)), f"aviso interno da equipe vazou: {o}")
checar(oa.get("papel") == "leitor" and ob.get("papel") == "editor", "papel errado")

# outro cliente não vê as obras da Construtora Um
r = entrar("x@outra.com").get("/api/minhas-obras").get_json()
checar([o["id"] for o in r["obras"]] == [outra], f"vazou obra de outro cliente: {r}")

# sem login
checar(app.app.test_client().get("/api/minhas-obras").status_code == 401, "carteira abriu sem login")

# equipe vê todas
adm = banco.criar_usuario("adm@cp.com", "senha-forte-123", "Equipe")
banco.tornar_admin(adm)
r = entrar("adm@cp.com").get("/api/minhas-obras").get_json()
checar({a, b, cc, outra} <= {o["id"] for o in r["obras"]}, "equipe não viu todas as obras")

if falhas:
    print("FALHOU:\n- " + "\n- ".join(falhas))
    sys.exit(1)
print("ok: carteira do cliente")
