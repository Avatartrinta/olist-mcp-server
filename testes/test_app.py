"""Regras que não podem quebrar: nota, estoque, trava da conferência, acesso, etapas e aviso. O Olist é simulado."""
import asyncio
import contextlib
import datetime

import httpx
import pytest
from psycopg.types.json import Jsonb

import app as A
import canais

AGORA = datetime.datetime.now(A.UTC)
TABELAS = "eventos, entradas, emissoes, preparos, resultados, midias, conferencias, notas_devolucao, responsaveis, sessoes, sincronizacao, devolucoes, usuarios"


def roda(cenario):
    """Cada teste tem um banco limpo e o próprio laço."""
    def teste(monkeypatch):
        async def tudo():
            A.pool = A.AsyncConnectionPool(A.DATABASE_URL, min_size=1, max_size=4, open=False, kwargs={"row_factory": A.dict_row, "autocommit": True})
            A.falhas.clear()
            async with A.vida(A.app):
                await A.sql(f"TRUNCATE {TABELAS} RESTART IDENTITY CASCADE")
                for nome, admin in (("chefe", True), ("equipe", False)):
                    await A.sql("INSERT INTO usuarios (nome, senha, admin) VALUES (%s, %s, %s)", (nome, A.cifra("senha-boa"), admin))
                await cenario(monkeypatch)
        asyncio.run(tudo())
    teste.__name__ = cenario.__name__
    return teste


def cliente(ip="1.1.1.1"):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=A.app), base_url="http://t", headers={"x-forwarded-for": ip})


@contextlib.asynccontextmanager
async def entrar(nome):
    async with cliente() as c:
        assert (await c.post("/api/entrar", json={"nome": nome, "senha": "senha-boa"})).status_code == 200
        yield c


async def devolucao(chave="1", **campos):
    d = {"canal": "Shopee", "chave": chave, "pedido": "P" + chave, "etapa": "chegou", "tipo": "devolucao", "nota": Jsonb({"id": 10, "chave": "C" + chave}), **campos}
    return (await A.sql(f"INSERT INTO devolucoes ({', '.join(d)}) VALUES ({', '.join(['%s'] * len(d))}) RETURNING id", list(d.values()), um=True))["id"]


async def conferida(dev, quando=AGORA):
    await A.sql("INSERT INTO conferencias (devolucao_id, usuario_id, estado, causa, destino, recebida_em) VALUES (%s, 2, 'perfeito', 'desistiu', 'venda', %s)", (dev, quando))
    await A.sql("UPDATE devolucoes SET causa='desistiu' WHERE id=%s", (dev,))


async def com_nota(dev, nota, situacao="1", estado="pendente", dias=0):
    pedido = (await A.sql("SELECT pedido FROM devolucoes WHERE id=%s", (dev,), um=True))["pedido"]
    await A.sql("INSERT INTO notas_devolucao VALUES (%s, %s, %s, current_date - %s, 10, '', %s)", (nota, str(nota), situacao, dias, pedido))
    await A.sql("INSERT INTO emissoes (devolucao_id, usuario_id, estado, nota_id) VALUES (%s, 1, %s, %s)", (dev, estado, nota))


def olist(monkeypatch, notas, lista=()):
    async def get(caminho, params=None, esperas=()):
        if caminho == "/notas":
            return {"itens": [{"id": i} for i in lista]}
        r = notas.get(int(caminho.split("/")[2]), "erro 404")
        if not r.isdigit():
            raise canais.CanalErro(r)
        return {"situacao": r}
    dorme = lambda *_, real=asyncio.sleep: real(0)  # sem espera
    async def nada(*_):
        return []
    monkeypatch.setattr(canais, "olist_get", get)
    monkeypatch.setattr(canais, "olist_sem_pressa", get)
    monkeypatch.setattr(canais, "notas_de_devolucao", nada)
    monkeypatch.setattr(A.asyncio, "sleep", dorme)


async def emissao(dev):
    return await A.sql("SELECT estado, nota_id FROM emissoes WHERE devolucao_id=%s", (dev,), um=True)


@roda
async def test_nota_excluida_no_olist_libera_outra(mp):
    dev = await devolucao()
    await conferida(dev)
    await com_nota(dev, 77)
    await A.marcar_lido(A.NOTAS_LIDAS, AGORA)
    olist(mp, {})
    await A.sincronizar_olist()
    assert await emissao(dev) == {"estado": "erro", "nota_id": None}
    assert not await A.sql("SELECT 1 FROM notas_devolucao")


@roda
async def test_falha_do_olist_nao_apaga_a_nota(mp):
    for notas, lista in (({77: "erro 500"}, ()), ({77: "sem conexão (ConnectTimeout)"}, ()), ({}, (77,))):
        await A.sql("TRUNCATE devolucoes, notas_devolucao CASCADE")
        dev = await devolucao()
        await com_nota(dev, 77)
        await A.marcar_lido(A.NOTAS_LIDAS, AGORA)
        olist(mp, notas, lista)
        await A.sincronizar_olist()
        assert await emissao(dev) == {"estado": "pendente", "nota_id": 77}


@roda
async def test_nota_autorizada_semanas_depois_e_vista(mp):
    dev = await devolucao()
    await com_nota(dev, 77, dias=50)
    await A.marcar_lido(A.NOTAS_LIDAS, AGORA)
    olist(mp, {77: "6"})
    await A.sincronizar_olist()
    assert (await emissao(dev))["estado"] == "transmitida"


async def preparar_estoque(mp, incertas, horas):
    feitas = []

    async def entrada(d, nota):
        feitas.append(nota)
        return "lancada"
    mp.setattr(A, "dar_entrada", entrada)
    await A.marcar_lido(A.PRIMEIRA_ENTRADA, AGORA)
    for n in range(incertas):
        dev = await devolucao(f"i{n}")
        await A.sql("INSERT INTO entradas (devolucao_id, nota_id, estado, em) VALUES (%s, %s, 'incerta', now() - %s * interval '1 hour')", (dev, 900 + n, horas))
    boa = await devolucao("boa")
    await conferida(boa)
    await com_nota(boa, 1, "6", "transmitida")
    await A.entrar_no_estoque()
    return feitas


@roda
async def test_uma_entrada_incerta_nao_trava_as_outras(mp):
    assert await preparar_estoque(mp, 1, 2) == [1]


@roda
async def test_entrada_incerta_agora_espera(mp):
    assert await preparar_estoque(mp, 1, 0) == []


@roda
async def test_tres_entradas_incertas_param_tudo(mp):
    assert await preparar_estoque(mp, 3, 5) == []


@roda
async def test_conferencia_fecha_depois_da_nota(mp):
    dev = await devolucao()
    muda = {"estado": "perfeito", "causa": "anuncio", "destino": "analise"}
    async with entrar("equipe") as e, entrar("chefe") as c:
        assert (await e.post(f"/api/devolucoes/{dev}/conferir", json=muda)).status_code == 200
        assert (await e.post(f"/api/devolucoes/{dev}/conferir", json=muda)).status_code == 200
        await com_nota(dev, 77)
        assert (await e.get(f"/api/devolucoes/{dev}")).json()["fechada"]
        assert (await e.post(f"/api/devolucoes/{dev}/conferir", json=muda)).status_code == 403
        assert (await e.post(f"/api/devolucoes/{dev}/culpa", json={"causa": "separacao"})).status_code == 403
        assert (await c.post(f"/api/devolucoes/{dev}/conferir", json=muda)).status_code == 200


@roda
async def test_estranho_nao_bloqueia_a_equipe(mp):
    async with cliente("9.9.9.9") as ruim, cliente("1.1.1.1") as bom:
        codigos = [(await ruim.post("/api/entrar", json={"nome": "chefe", "senha": "x"})).status_code for _ in range(9)]
        assert codigos == [401] * 8 + [429]
        assert (await bom.post("/api/entrar", json={"nome": "chefe", "senha": "senha-boa"})).status_code == 200


@roda
async def test_toda_devolucao_tem_etapa(mp):
    velho = AGORA - datetime.timedelta(days=40)
    casos = [({"etapa": "armazem", "caso": "aberto"}, "aberto"), ({"etapa": "armazem", "caso": "encerrado"}, "encerrado"), ({"etapa": "sem_retorno", "pago_por": "confirmar"}, "dinheiro"),
             ({"etapa": "reembolsada", "reembolso_em": AGORA}, "caminho"), ({"etapa": "reembolsada", "reembolso_em": velho}, "dinheiro"), ({"etapa": "caminho"}, "caminho"),
             ({"etapa": "responder"}, "aberto"), ({"etapa": "analise"}, "aberto"), ({"etapa": "chegou"}, "conferir")]
    for n, (campos, fase) in enumerate(casos):
        dev = await devolucao(str(n), **campos)
        assert (await A.sql(f"SELECT {A.FASE} AS f {A.JUNCAO_TUDO} WHERE d.id=%s", (dev,), um=True))["f"] == fase, campos
    k = await A.contar()
    assert k["sem_pacote"] == 1
    assert sum(k["fase_" + f] for f in A.FASES) == len(casos)


@roda
async def test_aviso_responsavel_e_painel(mp):
    await devolucao("9", etapa="responder", prazo=AGORA + datetime.timedelta(hours=30))
    parada = await devolucao("8")
    await conferida(parada)
    await A.sql("INSERT INTO resultados (devolucao_id, usuario_id, contestacao, alterado_em) VALUES (%s, 1, 'aberta', now() - interval '9 days')", (parada,))
    async with entrar("equipe") as e, entrar("chefe") as c:
        assert (await e.post("/api/responsaveis", json={"fase": "aberto", "usuario": 2})).status_code == 403
        assert (await c.post("/api/responsaveis", json={"fase": "aberto", "usuario": 2})).status_code == 200
        texto = (await e.get("/api/aviso")).json()["texto"]
        assert "pedido P9" in texto and "Responder: equipe (1)" in texto and "1 contestadas" in texto
        p = await e.get("/api/painel")
        assert p.status_code == 200 and p.json()["responsaveis"] == {"aberto": "equipe"}
        for filtro in A.FILTROS:
            assert (await e.get("/api/devolucoes", params={"filtro": filtro})).status_code == 200, filtro


@roda
async def test_email_do_aviso_uma_vez_por_dia(mp):
    enviados = []

    class Falso:
        def __init__(self, **_): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *_): pass
        async def post(self, *a, **k):
            enviados.append(k["json"])
            return httpx.Response(200)
    mp.setattr(A.httpx, "AsyncClient", Falso)
    dia = datetime.datetime(2026, 12, 30, 7, 50, tzinfo=A.BRT)
    assert not await A.enviar_aviso(dia)
    assert await A.enviar_aviso(dia + datetime.timedelta(minutes=20))
    assert not await A.enviar_aviso(dia + datetime.timedelta(hours=5))
    assert await A.enviar_aviso(dia + datetime.timedelta(days=1, hours=1))
    assert len(enviados) == 2


def test_foto_do_iphone_vira_jpg(tmp_path):
    pillow_heif = pytest.importorskip("pillow_heif")
    from PIL import Image
    pillow_heif.register_heif_opener()
    f = tmp_path / "x.parcial"
    Image.new("RGB", (64, 48), "red").save(f, "HEIF")
    assert A.tipo_real(f.read_bytes()[:16]) == "image/heic"
    A.heic_para_jpg(f)
    assert A.tipo_real(f.read_bytes()[:16]) == "image/jpeg"
