"""Código de acesso de 6 dígitos: obrigatório para a equipe, opcional para o cliente, códigos de recuperação,
código usado não vale de novo, link de senha também pede o código, zerar pela administração.
Rodar com:  CP_BANCO=/tmp/p/t.db CP_SECRET=x CP_COPIAS_AUTO=0 python teste_codigo_acesso.py
"""
import contextlib
import io
import os
import time

os.environ["CP_ADMIN_EMAIL"] = ""
os.environ["CP_CODIGO_EQUIPE"] = "1"  # o padrão do servidor (os outros testes rodam com 0)
import app  # noqa: E402
import banco  # noqa: E402
import codigo_acesso as ca  # noqa: E402

falhas = []


def checar(cond, msg):
    if not cond:
        falhas.append(msg)


SENHA = "senha-forte-123"
banco.criar_usuario("equipe@teste.com", SENHA, "Equipe", admin=True)
banco.criar_usuario("equipe2@teste.com", SENHA, "Equipe 2", admin=True)
banco.criar_usuario("cliente@construtora.com", SENHA, "Cliente")

# RFC 6238 (vetor de teste com SHA-1): segredo "12345678901234567890", tempo 59 -> 94287082 (6 dígitos: 287082)
seg_rfc = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
checar(ca.conferir(seg_rfc, "287082", agora=59) == 1, "vetor da RFC 6238 não confere")
checar(ca.conferir(seg_rfc, "287082", ultimo_passo=1, agora=59) is None, "código já usado valeu de novo")
checar(ca.conferir(seg_rfc, "28708", agora=59) is None, "código curto valeu")
cif = ca.cifrar(seg_rfc, "x")
checar(seg_rfc not in cif and ca.decifrar(cif, "x") == seg_rfc and ca.decifrar(cif, "y") is None, "cifra do segredo errada")


def entrar(c, email):
    return c.post("/api/login", json={"email": email, "senha": SENHA})


def logado(c):
    return c.get("/api/me").get_json()["email"]


saida = io.StringIO()
with contextlib.redirect_stdout(saida):
    # 1. equipe sem código: a senha certa não abre a sessão; pede para configurar
    eq = app.app.test_client()
    r = entrar(eq, "equipe@teste.com").get_json()
    checar(r.get("codigo") == "configurar" and r.get("chave") and r.get("endereco", "").startswith("otpauth://totp/"),
           f"equipe sem código não foi para a configuração: {r}")
    checar(logado(eq) is None, "equipe entrou só com a senha")
    checar(eq.get("/api/admin").status_code == 401, "administração abriu antes do código")
    with eq.session_transaction() as s:
        checar("seg" in s["pre"] and seg_rfc not in str(s["pre"]), "segredo novo ficou sem cifra na sessão")
    seg = r["chave"].replace(" ", "")
    checar(eq.post("/api/login/codigo", json={"codigo": "000000"}).status_code == 400, "código errado foi aceito")
    p = int(time.time() // 30)
    r = eq.post("/api/login/codigo", json={"codigo": ca._codigo(seg, p)}).get_json()
    checar(logado(eq) == "equipe@teste.com", "equipe não entrou com o código certo")
    rec = r.get("recuperacao") or []
    checar(len(rec) == 8 and r.get("codigo") is True, f"códigos de recuperação não vieram: {r}")
    est = banco.codigo_estado(banco.usuario_por_email("equipe@teste.com")["id"])
    checar(est["totp_ativo"] == 1 and seg not in (est["totp_segredo"] or ""), "segredo gravado sem cifra")
    checar(not any(c in (est["totp_recuperacao"] or "") for c in rec), "código de recuperação gravado sem hash")

    # 2. próximo login da equipe: pede o código; o mesmo código não vale de novo
    eq2 = app.app.test_client()
    checar(entrar(eq2, "equipe@teste.com").get_json().get("codigo") == "pedir", "segundo login não pediu o código")
    checar(eq2.post("/api/login/codigo", json={"codigo": ca._codigo(seg, p)}).status_code == 400, "código repetido foi aceito")
    checar(logado(eq2) is None, "entrou com código repetido")
    # código de recuperação vale uma vez
    checar(eq2.post("/api/login/codigo", json={"codigo": rec[0].upper()}).status_code == 200, "código de recuperação não valeu")
    checar(logado(eq2) == "equipe@teste.com", "não entrou com o código de recuperação")
    eq3 = app.app.test_client()
    entrar(eq3, "equipe@teste.com")
    checar(eq3.post("/api/login/codigo", json={"codigo": rec[0]}).status_code == 400, "código de recuperação valeu duas vezes")

    # 3. sem passar pela senha, /api/login/codigo não faz nada
    vaz = app.app.test_client()
    checar(vaz.post("/api/login/codigo", json={"codigo": ca._codigo(seg, int(time.time() // 30) + 1)}).status_code == 400,
           "código sem senha antes foi aceito")
    checar(logado(vaz) is None, "entrou sem senha")

    # 4. passo da senha vence em 10 min
    ven = app.app.test_client()
    entrar(ven, "equipe@teste.com")
    with ven.session_transaction() as s:
        s["pre"] = dict(s["pre"], t=time.time() - 11 * 60)
    checar(ven.post("/api/login/codigo", json={"codigo": rec[1]}).status_code == 400 and logado(ven) is None,
           "código aceito depois de 10 min")

    # 5. tentativas demais bloqueiam
    blq = app.app.test_client()
    entrar(blq, "equipe@teste.com")
    for _ in range(app.MAX_TENTATIVAS):
        blq.post("/api/login/codigo", json={"codigo": "111111"})
    checar(blq.post("/api/login/codigo", json={"codigo": rec[1]}).status_code == 429, "sem bloqueio por tentativas")
    app.TENTATIVAS.clear()

    # 6. cliente entra só com a senha até ligar; liga, e o login passa a pedir; desliga com o código
    cli = app.app.test_client()
    r = entrar(cli, "cliente@construtora.com").get_json()
    checar(r.get("email") == "cliente@construtora.com" and r.get("codigo") is False, "cliente sem código não entrou direto")
    st = cli.get("/api/conta/codigo").get_json()
    checar(st == {"ativo": False, "obrigatorio": False, "recuperacao_restantes": 0}, f"estado do cliente errado: {st}")
    ini = cli.post("/api/conta/codigo/iniciar", json={}).get_json()
    seg_c = ini["chave"].replace(" ", "")
    checar(cli.post("/api/conta/codigo/ligar", json={"codigo": "123456"}).status_code == 400, "cliente ligou com código errado")
    r = cli.post("/api/conta/codigo/ligar", json={"codigo": ca._codigo(seg_c, int(time.time() // 30))}).get_json()
    checar(len(r.get("recuperacao") or []) == 8, "cliente não recebeu códigos de recuperação")
    cli2 = app.app.test_client()
    checar(entrar(cli2, "cliente@construtora.com").get_json().get("codigo") == "pedir", "cliente com código entrou só com a senha")
    checar(cli.post("/api/conta/codigo/desligar", json={"codigo": "000000"}).status_code == 400, "desligou com código errado")
    checar(cli.post("/api/conta/codigo/desligar", json={"codigo": ca._codigo(seg_c, int(time.time() // 30) + 1)}).status_code == 200,
           "cliente não conseguiu desligar")
    checar(entrar(app.app.test_client(), "cliente@construtora.com").get_json().get("email") == "cliente@construtora.com",
           "cliente continuou precisando de código depois de desligar")

    # 7. equipe não desliga o próprio código; administração zera o de outra pessoa da equipe
    checar(eq.post("/api/conta/codigo/desligar", json={"codigo": rec[2]}).status_code == 403, "equipe desligou o código obrigatório")
    e2 = app.app.test_client()
    seg2 = entrar(e2, "equipe2@teste.com").get_json()["chave"].replace(" ", "")
    e2.post("/api/login/codigo", json={"codigo": ca._codigo(seg2, int(time.time() // 30))})
    id2 = banco.usuario_por_email("equipe2@teste.com")["id"]
    checar(eq.post("/api/admin/usuario/codigo/zerar", json={"id": id2}).status_code == 200, "administração não zerou o código")
    checar(entrar(app.app.test_client(), "equipe2@teste.com").get_json().get("codigo") == "configurar",
           "equipe com código zerado não voltou para a configuração")

    # 8. link de senha também passa pelo código
    uid = banco.usuario_por_email("equipe@teste.com")["id"]
    lk = banco.criar_link_senha(uid, 24)
    lc = app.app.test_client()
    r = lc.post("/api/senha/definir", json={"codigo": lk, "senha": "outra-senha-forte-1"}).get_json()
    checar(r.get("codigo") == "pedir" and logado(lc) is None, f"link de senha pulou o código: {r}")

    # 8b. troca de CP_SECRET: segredos ilegíveis; não entra sem código, recuperação leva a cadastrar de novo
    chave_antiga = app.app.secret_key
    app.app.secret_key = "chave-nova-depois-de-incidente"
    tr = app.app.test_client()
    r = tr.post("/api/login", json={"email": "equipe@teste.com", "senha": "outra-senha-forte-1"}).get_json()
    checar(r.get("codigo") == "pedir" and r.get("recadastrar") is True and logado(tr) is None, f"troca de chave sem aviso: {r}")
    checar(tr.post("/api/login/codigo", json={"codigo": ca._codigo(seg, int(time.time() // 30) + 1)}).status_code == 400,
           "código antigo valeu com a chave nova")
    r = tr.post("/api/login/codigo", json={"codigo": rec[3]}).get_json()
    checar(r.get("codigo") == "configurar" and logado(tr) is None, f"recuperação depois da troca de chave não pediu cadastro novo: {r}")
    seg_n = (r.get("chave") or "").replace(" ", "")
    r = tr.post("/api/login/codigo", json={"codigo": ca._codigo(seg_n, int(time.time() // 30))}).get_json()
    checar(logado(tr) == "equipe@teste.com" and len(r.get("recuperacao") or []) == 8, "cadastro novo depois da troca de chave falhou")
    app.app.secret_key = chave_antiga
    banco.desligar_codigo(banco.usuario_por_email("equipe@teste.com")["id"])

    # 9. emergência: CP_CODIGO_EQUIPE=0 deixa a equipe sem código entrar só com a senha
    os.environ["CP_CODIGO_EQUIPE"] = "0"
    banco.desligar_codigo(id2)
    checar(entrar(app.app.test_client(), "equipe2@teste.com").get_json().get("email") == "equipe2@teste.com",
           "CP_CODIGO_EQUIPE=0 não desligou a exigência")
    # equipe com código ligado também entra só com a senha na emergência (cliente com código continua pedindo)
    cl = app.app.test_client()
    entrar(cl, "cliente@construtora.com")
    s_cli = cl.post("/api/conta/codigo/iniciar", json={}).get_json()["chave"].replace(" ", "")
    cl.post("/api/conta/codigo/ligar", json={"codigo": ca._codigo(s_cli, int(time.time() // 30))})
    e3 = app.app.test_client()
    s3 = entrar(e3, "equipe2@teste.com")
    os.environ["CP_CODIGO_EQUIPE"] = "1"
    s3 = entrar(e3, "equipe2@teste.com").get_json()["chave"].replace(" ", "")
    e3.post("/api/login/codigo", json={"codigo": ca._codigo(s3, int(time.time() // 30))})
    os.environ["CP_CODIGO_EQUIPE"] = "0"
    checar(entrar(app.app.test_client(), "equipe2@teste.com").get_json().get("email") == "equipe2@teste.com",
           "emergência não valeu para equipe com código ligado")
    checar(entrar(app.app.test_client(), "cliente@construtora.com").get_json().get("codigo") == "pedir",
           "emergência tirou o código do cliente")
    os.environ["CP_CODIGO_EQUIPE"] = "1"

log = saida.getvalue()
checar("ALERTA-LOGIN: código de acesso ligado para eq***@teste.com" in log, "ligar o código não foi para o registro")
checar("código de recuperação usado por eq***@teste.com; restam 7" in log, "uso de código de recuperação sem alerta")
checar("zerado pela equipe" in log, "zerar código sem alerta")
checar("equipe@teste.com" not in log and seg not in log and rec[0] not in log, "o registro tem e-mail, segredo ou código")

if falhas:
    print("FALHAS:\n- " + "\n- ".join(falhas))
    raise SystemExit(1)
print("código de acesso ok")
