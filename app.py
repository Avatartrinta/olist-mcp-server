"""Central de Devoluções da PLIAR: receber devoluções pelo celular ou computador.

Etapa 1: lê as devoluções dos canais (só leitura), identifica o pacote pela
etiqueta, registra a conferência com fotos e guarda tudo no Postgres.
"""

from __future__ import annotations

import asyncio
import calendar
import contextlib
import datetime
import hashlib
import hmac
import io
import itertools
import json
import os
import re
import secrets
import sys
import time
import uuid
from pathlib import Path

import httpx
import uvicorn
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import canais
from canais import CanalErro

BASE = Path(__file__).parent
MIDIA_DIR = Path(os.environ.get("MIDIA_DIR", str(BASE / "midias")))
DATABASE_URL = os.environ["DATABASE_URL"]
CODIGO_INICIAL = os.environ.get("CODIGO_INICIAL", "")
COOKIE_SEGURO = os.environ.get("COOKIE_SEGURO", "1") != "0"
SINCRONIZAR = os.environ.get("SINCRONIZAR", "1") != "0"
DIAS_HISTORICO = int(os.environ.get("DIAS_HISTORICO", "95"))
ESPERA_PREPARO = int(os.environ.get("ESPERA_PREPARO", "90"))
PAUSA_OLIST = float(os.environ.get("PAUSA_OLIST", "1.5"))
INTERVALO = int(os.environ.get("INTERVALO_SEGUNDOS", "900"))
MAX_MIDIA = 150 * 1024 * 1024
COOKIE = "devolucoes"
DIAS_SESSAO = 60
UTC = datetime.timezone.utc

ESTADOS = {
    "perfeito": "Perfeito", "errado": "Produto errado, falha nossa", "incompleto": "Incompleto",
    "avariado": "Avariado ou com defeito", "trocado": "Usado ou trocado pelo comprador", "vazio": "Pacote vazio",
}
CAUSAS = {
    "separacao": "Erro de separação", "embalagem": "Embalagem", "fabricacao": "Fabricação",
    "anuncio": "Anúncio confuso", "transporte": "Avaria no transporte", "comprador": "Erro do cliente no pedido de devolução",
    "desistiu": "Sem erro, o cliente desistiu", "nao_sei": "Ainda não sei",
}
# de quem foi o erro: transporte e cliente vão para a lista de contestar; os da Pliar entram na conta do custo
CULPAS = {"transporte": ("transporte",), "cliente": ("comprador",), "pliar": ("separacao", "embalagem", "fabricacao", "anuncio"),
          "ninguem": ("desistiu",), "nao_sei": ("nao_sei",)}
NOME_CULPA = {"transporte": "Transporte", "cliente": "Cliente", "pliar": "PLIAR", "ninguem": "Ninguém", "nao_sei": "Ainda não sei"}
CULPA_DE = {causa: culpa for culpa, causas in CULPAS.items() for causa in causas}
CULPA_PLIAR = "d.causa IN ('separacao', 'embalagem', 'fabricacao', 'anuncio')"
ONSITE, AMAZON_PROPRIO, AMAZON_CLASSIC = "Amazon FBA Onsite", "Amazon envio próprio", "Amazon FBA Classic"
CANAIS_AVULSOS = [ONSITE, AMAZON_PROPRIO, "Shopee", "Mercado Livre", "TikTok Shop", "Shein", "Magalu", "Outro"]
ETAPAS = {"caminho": "A caminho", "chegou": "Entregue na Pliar", "responder": "Responder no canal", "analise": "Em análise pelo canal",
          "armazem": "Vai para o armazém do canal", "sem_retorno": "Produto não volta",
          "reembolsada": "Reembolsada, pacote não confirmado"}
CONTESTACOES = {"nao": "Não contestamos", "aberta": "Contestamos, aguardando resposta", "ganha": "Contestamos e deu certo", "perdida": "Contestamos e não deu certo"}
BRT = datetime.timezone(datetime.timedelta(hours=-3))
TIPOS = {"devolucao": "Devolução", "reclamacao": "Reclamação sem devolução", "reembolso": "Reembolso, pacote não confirmado"}
CASOS = {"aberto": "Aberta", "encerrado": "Encerrada"}
DECISOES = {"comprador": "A favor do comprador", "canal": "O canal cobriu o reembolso", "pliar": "A favor da Pliar", "sem": "Encerrada sem reembolso"}
PAGOU = {"pliar": "Pliar", "canal": "O canal", "confirmar": "A confirmar no extrato"}
# o T-REX pergunta do lacre e da embalagem do produto; só o Onsite mostra estes campos
LACRES = {"fechado": "Lacrado", "aberto": "Lacre aberto", "sem": "Não tem lacre"}
EMBALAGENS = {"boa": "Embalagem boa", "danificada": "Embalagem danificada", "sem": "Veio sem embalagem"}
DESTINOS = {"venda": "Volta para venda", "analise": "Vai para análise", "descarte": "Descarte", "nada": "Nada entrou"}
TIPOS_MIDIA = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
               "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm"}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
  id serial PRIMARY KEY, nome text NOT NULL, senha text NOT NULL,
  admin boolean NOT NULL DEFAULT false, ativo boolean NOT NULL DEFAULT true,
  criado_em timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS usuarios_nome ON usuarios (lower(nome));
CREATE TABLE IF NOT EXISTS sessoes (
  token text PRIMARY KEY, usuario_id int NOT NULL REFERENCES usuarios(id), expira timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS devolucoes (
  id serial PRIMARY KEY, canal text NOT NULL, chave text NOT NULL, pedido text NOT NULL DEFAULT '',
  codigos text[] NOT NULL DEFAULT '{}', rastreio text NOT NULL DEFAULT '',
  grupo_motivo text NOT NULL DEFAULT 'outro', motivo text NOT NULL DEFAULT '', texto_comprador text NOT NULL DEFAULT '',
  situacao_canal text NOT NULL DEFAULT '', etapa text NOT NULL DEFAULT 'caminho',
  valor numeric(12,2) NOT NULL DEFAULT 0, prazo timestamptz, afeta_reputacao boolean,
  criada_em timestamptz, canal_em timestamptz, itens jsonb NOT NULL DEFAULT '[]',
  fotos_comprador jsonb NOT NULL DEFAULT '[]', nota jsonb, manual boolean NOT NULL DEFAULT false,
  sincronizada_em timestamptz NOT NULL DEFAULT now(), UNIQUE (canal, chave));
ALTER TABLE devolucoes ADD COLUMN IF NOT EXISTS completa boolean NOT NULL DEFAULT false;
ALTER TABLE devolucoes ADD COLUMN IF NOT EXISTS postar_ate timestamptz, ADD COLUMN IF NOT EXISTS postada_em timestamptz,
  ADD COLUMN IF NOT EXISTS previsao timestamptz, ADD COLUMN IF NOT EXISTS entregue_em timestamptz, ADD COLUMN IF NOT EXISTS movimento_em timestamptz,
  ADD COLUMN IF NOT EXISTS movimento text NOT NULL DEFAULT '', ADD COLUMN IF NOT EXISTS acompanhada_em timestamptz;
ALTER TABLE devolucoes ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT '', ADD COLUMN IF NOT EXISTS caso text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS decisao text NOT NULL DEFAULT '', ADD COLUMN IF NOT EXISTS decidida_em timestamptz,
  ADD COLUMN IF NOT EXISTS reembolso numeric(12,2) NOT NULL DEFAULT 0, ADD COLUMN IF NOT EXISTS reembolso_em timestamptz,
  ADD COLUMN IF NOT EXISTS pago_por text NOT NULL DEFAULT '', ADD COLUMN IF NOT EXISTS compensado numeric(12,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS compensar_ate timestamptz, ADD COLUMN IF NOT EXISTS contas_em timestamptz;
ALTER TABLE devolucoes ADD COLUMN IF NOT EXISTS causa text NOT NULL DEFAULT '', ADD COLUMN IF NOT EXISTS perdidos jsonb,
  ADD COLUMN IF NOT EXISTS confirmada_em timestamptz, ADD COLUMN IF NOT EXISTS custo_canal numeric(12,2), ADD COLUMN IF NOT EXISTS custo_em timestamptz;
CREATE TABLE IF NOT EXISTS preparos (
  devolucao_id int PRIMARY KEY REFERENCES devolucoes(id), total numeric(12,2) NOT NULL DEFAULT 0, cfop text NOT NULL DEFAULT '',
  impede jsonb NOT NULL DEFAULT '[]', avisos jsonb NOT NULL DEFAULT '[]', em timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS custos (
  produto text PRIMARY KEY, custo numeric(12,2) NOT NULL, origem text NOT NULL, usuario_id int REFERENCES usuarios(id), em timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS devolucoes_codigos ON devolucoes USING gin (codigos);
CREATE INDEX IF NOT EXISTS devolucoes_pedido ON devolucoes (pedido);
CREATE TABLE IF NOT EXISTS conferencias (
  devolucao_id int PRIMARY KEY REFERENCES devolucoes(id), usuario_id int NOT NULL REFERENCES usuarios(id),
  estado text NOT NULL, causa text NOT NULL, destino text NOT NULL,
  faltando jsonb NOT NULL DEFAULT '[]', observacao text NOT NULL DEFAULT '',
  recebida_em timestamptz NOT NULL DEFAULT now(), alterada_em timestamptz NOT NULL DEFAULT now());
ALTER TABLE conferencias ADD COLUMN IF NOT EXISTS registrada_em timestamptz;
ALTER TABLE conferencias ADD COLUMN IF NOT EXISTS lacre text NOT NULL DEFAULT '', ADD COLUMN IF NOT EXISTS embalagem text NOT NULL DEFAULT '';
ALTER TABLE devolucoes ADD COLUMN IF NOT EXISTS chegou_em date, ADD COLUMN IF NOT EXISTS anuncios jsonb;
CREATE TABLE IF NOT EXISTS midias (
  id uuid PRIMARY KEY, devolucao_id int NOT NULL REFERENCES devolucoes(id), usuario_id int NOT NULL REFERENCES usuarios(id),
  arquivo text NOT NULL, mime text NOT NULL, tamanho bigint NOT NULL, criada_em timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS midias_devolucao ON midias (devolucao_id);
UPDATE devolucoes d SET causa=CASE WHEN c.causa='comprador' AND c.estado='perfeito' THEN 'desistiu' ELSE c.causa END FROM conferencias c WHERE c.devolucao_id=d.id AND d.causa='';
CREATE TABLE IF NOT EXISTS resultados (
  devolucao_id int PRIMARY KEY REFERENCES devolucoes(id), usuario_id int NOT NULL REFERENCES usuarios(id),
  contestacao text NOT NULL, feito text NOT NULL DEFAULT '', recuperado numeric(12,2) NOT NULL DEFAULT 0,
  alterado_em timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS notas_devolucao (
  id bigint PRIMARY KEY, numero text NOT NULL, situacao text NOT NULL, emitida_em date, valor numeric(12,2) NOT NULL DEFAULT 0,
  venda_chave text NOT NULL, pedido text NOT NULL);
CREATE TABLE IF NOT EXISTS emissoes (
  devolucao_id int PRIMARY KEY REFERENCES devolucoes(id), usuario_id int NOT NULL REFERENCES usuarios(id),
  estado text NOT NULL, nota_id bigint, detalhe text NOT NULL DEFAULT '', em timestamptz NOT NULL DEFAULT now());
ALTER TABLE emissoes ADD COLUMN IF NOT EXISTS lote boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS reembolsos_amazon_canal (
  pedido text NOT NULL, em timestamptz NOT NULL, canal text NOT NULL, valor numeric(12,2) NOT NULL, debito numeric(12,2) NOT NULL,
  itens jsonb NOT NULL, PRIMARY KEY (pedido, em, canal));
DROP TABLE IF EXISTS reembolsos_amazon;
ALTER TABLE reembolsos_amazon_canal ADD COLUMN IF NOT EXISTS origem text NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS amazon_avaliacoes (pedido text PRIMARY KEY, em date NOT NULL, estrelas int NOT NULL, texto text NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS amazon_saude (unica boolean PRIMARY KEY DEFAULT true, lida_em timestamptz NOT NULL, linhas jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS amazon_vendas (pedido text PRIMARY KEY, classic jsonb NOT NULL, lida_em timestamptz NOT NULL DEFAULT now());
ALTER TABLE devolucoes ADD COLUMN IF NOT EXISTS comprado jsonb;
CREATE TABLE IF NOT EXISTS vendas (
  canal text NOT NULL, dia date NOT NULL, sku text NOT NULL, nome text NOT NULL DEFAULT '', unidades int NOT NULL, PRIMARY KEY (canal, dia, sku));
CREATE TABLE IF NOT EXISTS perdidas (
  pedido text PRIMARY KEY, tipo text NOT NULL, vendida_em timestamptz NOT NULL, nome text NOT NULL, sku text NOT NULL, quantidade int NOT NULL,
  imagem text, valor numeric(12,2) NOT NULL, reembolso numeric(12,2) NOT NULL, coberta boolean NOT NULL,
  situacao text NOT NULL DEFAULT '', usuario_id int REFERENCES usuarios(id), marcada_em timestamptz);
CREATE TABLE IF NOT EXISTS eventos (
  id bigserial PRIMARY KEY, devolucao_id int REFERENCES devolucoes(id), usuario_id int REFERENCES usuarios(id),
  acao text NOT NULL, detalhe jsonb, em timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS entradas (
  devolucao_id int PRIMARY KEY REFERENCES devolucoes(id), nota_id bigint NOT NULL UNIQUE, usuario_id int REFERENCES usuarios(id),
  estado text NOT NULL, detalhe text NOT NULL DEFAULT '', em timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS insucessos (
  pedido text PRIMARY KEY, rastreio text NOT NULL DEFAULT '', lido_em timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS insucessos_rastreio ON insucessos (rastreio);
CREATE TABLE IF NOT EXISTS leituras (
  codigo text PRIMARY KEY, usuario_id int NOT NULL REFERENCES usuarios(id), em timestamptz NOT NULL DEFAULT now(), resolvida boolean NOT NULL DEFAULT false);
CREATE TABLE IF NOT EXISTS responsaveis (
  fase text PRIMARY KEY, usuario_id int NOT NULL REFERENCES usuarios(id));
CREATE TABLE IF NOT EXISTS sincronizacao (
  canal text PRIMARY KEY, ultimo_ok timestamptz, erro text, em timestamptz NOT NULL DEFAULT now());
"""

pool = AsyncConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row, "autocommit": True})


async def sql(q: str, args=(), um: bool = False):
    async with pool.connection() as con:
        cur = await con.execute(q, args)
        if not cur.description:
            return None
        return await (cur.fetchone() if um else cur.fetchall())


def log(*a):
    print(*a, flush=True)


# ---------- sincronização ----------

CAMPOS = ["canal", "chave", "pedido", "codigos", "rastreio", "grupo_motivo", "motivo", "texto_comprador", "situacao_canal",
          "etapa", "valor", "prazo", "afeta_reputacao", "criada_em", "canal_em", "itens", "fotos_comprador"]


async def gravar(d: dict, completa: bool = True) -> int:
    v = [Jsonb(d[c]) if c in ("itens", "fotos_comprador") else d[c] for c in CAMPOS]
    # uma leitura parcial não pode apagar códigos nem itens que já tínhamos
    conjunto = ", ".join(f"{c}=EXCLUDED.{c}" for c in CAMPOS if c not in ("canal", "chave", "codigos", "itens"))
    r = await sql(
        f"INSERT INTO devolucoes ({', '.join(CAMPOS)}, completa) VALUES ({', '.join(['%s'] * (len(CAMPOS) + 1))}) "
        f"ON CONFLICT (canal, chave) DO UPDATE SET {conjunto}, completa=EXCLUDED.completa, sincronizada_em=now(), "
        "codigos=ARRAY(SELECT DISTINCT unnest(devolucoes.codigos || EXCLUDED.codigos)), "
        "itens=CASE WHEN EXCLUDED.itens='[]'::jsonb THEN devolucoes.itens ELSE EXCLUDED.itens END RETURNING id", [*v, completa], um=True)
    return r["id"]


async def acompanhar(id_dev: int, p: dict) -> None:
    """Guarda o percurso da volta: postagem, previsão, último movimento e entrega."""
    await sql("UPDATE devolucoes SET postada_em=coalesce(%s, postada_em), previsao=coalesce(%s, previsao), entregue_em=coalesce(%s, entregue_em), "
              "movimento_em=%s, movimento=%s, acompanhada_em=now() WHERE id=%s",
              (p["postada_em"], p["previsao"], p["entregue_em"], p["movimento_em"], p["movimento"], id_dev))


async def guardar_caso(id_dev: int, c: dict) -> None:
    """Situação da reclamação e do reembolso. Reembolso None = não lido agora: vale o total quando o comprador ganhou."""
    await sql("UPDATE devolucoes SET tipo=%(tipo)s, caso=%(caso)s, decisao=%(decisao)s, decidida_em=%(decidida_em)s, "
              "reembolso=coalesce(%(reembolso)s, CASE WHEN reembolso > 0 THEN reembolso WHEN %(decisao)s IN ('comprador', 'canal') THEN valor ELSE 0 END) WHERE id=%(id)s",
              {**c, "id": id_dev})
    # quem pagou: o Mercado Livre diz na decisão; na Shopee vem do extrato do pedido
    await sql("UPDATE devolucoes SET reembolso_em=CASE WHEN reembolso > 0 THEN coalesce(decidida_em, reembolso_em, canal_em) END, "
              "pago_por=CASE WHEN reembolso > 0 THEN coalesce(%s, nullif(pago_por, ''), 'confirmar') ELSE '' END WHERE id=%s", (c.get("pago_por"), id_dev))


async def ler_contas_shopee() -> int:
    """Extrato dos pedidos reembolsados. Relê por um mês, porque o débito e a compensação podem entrar dias depois."""
    n = 0
    for d in await sql("SELECT DISTINCT ON (pedido) id, pedido, reembolso_em FROM devolucoes WHERE canal='Shopee' AND reembolso > 0 AND pedido <> '' AND "
                       "(contas_em IS NULL OR (contas_em < now() - interval '1 day' AND reembolso_em > now() - interval '30 days')) ORDER BY pedido, id LIMIT 60"):
        r = await canais.talvez(canais.shopee_get("/api/v2/payment/get_escrow_detail", {"order_sn": d["pedido"]}))
        if not (r or {}).get("order_income"):
            continue
        c = canais.contas_shopee(r["order_income"])
        recente = d["reembolso_em"] and d["reembolso_em"] > datetime.datetime.now(UTC) - datetime.timedelta(days=10)
        pagou = "pliar" if c["debito"] else "confirmar" if recente else "canal"
        # pedido com mais de uma reclamação: a compensação é do pedido, então conta uma vez só
        await sql("UPDATE devolucoes SET pago_por=%s, compensado=CASE WHEN id=%s THEN %s ELSE 0 END, contas_em=now() WHERE canal='Shopee' AND pedido=%s AND reembolso > 0",
                  (pagou, d["id"], c["compensado"], d["pedido"]))
        n += 1
    return n


async def sincronizar_shopee() -> int:
    agora = int(time.time())
    ini, n = agora - DIAS_HISTORICO * 86400, 0
    entregues = {r["chave"]: r["entregue_em"] for r in await sql("SELECT chave, entregue_em FROM devolucoes WHERE canal='Shopee' AND etapa='chegou'")}
    while ini < agora:
        fim = min(ini + 14 * 86400, agora)
        pagina = 0
        while pagina < 40:
            r = await canais.shopee_get("/api/v2/returns/get_return_list", {
                "page_no": pagina, "page_size": 50, "create_time_from": ini, "create_time_to": fim})
            for x in r.get("return") or []:
                chave = str(x["return_sn"])
                entregue = chave in entregues
                d, t = canais.normaliza_shopee(x, entregue), None
                if d["rastreio"] and (d["etapa"] == "caminho" or d["etapa"] == "chegou" and not entregues.get(chave)):
                    t = await canais.talvez(canais.shopee_get("/api/v2/returns/get_reverse_tracking_info", {"return_sn": chave}))
                    if t is None and not entregue and await sql("SELECT 1 FROM devolucoes WHERE canal='Shopee' AND chave=%s", (chave,), um=True):
                        continue
                    if (t or {}).get("reverse_logistics_status") == "LOGISTICS_DELIVERY_DONE":
                        d = canais.normaliza_shopee(x, True)
                ident = await gravar(d)
                await sql("UPDATE devolucoes SET postar_ate=%s WHERE id=%s", (canais.ts(x.get("return_ship_due_date")), ident))
                if t:
                    await acompanhar(ident, canais.percurso_shopee(t))
                await guardar_caso(ident, canais.caso_shopee(x))
                ate = None
                if x.get("seller_compensation_status") == "PENDING_REQUEST":
                    det = await canais.talvez(canais.shopee_get("/api/v2/returns/get_return_detail", {"return_sn": chave}))
                    ate = canais.ts(((det or {}).get("seller_compensation") or {}).get("seller_compensation_due_date"))
                await sql("UPDATE devolucoes SET compensar_ate=%s WHERE id=%s AND compensar_ate IS DISTINCT FROM %s", (ate, ident, ate))
                n += 1
            if not r.get("more"):
                break
            pagina += 1
        ini = fim
    await ler_contas_shopee()
    return n


async def ler_contas_tiktok() -> int:
    """Quem pagou cada reembolso do TikTok, pelo extrato do pedido. Relê por um mês, como na Shopee."""
    n = 0
    for d in await sql("SELECT DISTINCT ON (pedido) id, pedido, reembolso_em FROM devolucoes WHERE canal=%s AND reembolso > 0 AND pedido <> '' AND "
                       "(contas_em IS NULL OR (contas_em < now() - interval '1 day' AND reembolso_em > now() - interval '30 days')) ORDER BY pedido, id LIMIT 60", (canais.tiktok.nome,)):
        r = await canais.talvez(canais.tiktok_get(f"/finance/202309/orders/{d['pedido']}/statement_transactions"))
        if r is None:
            continue
        c = canais.contas_tiktok(r)
        antiga = d["reembolso_em"] and d["reembolso_em"] < datetime.datetime.now(UTC) - datetime.timedelta(days=30)
        # sem débito, o extrato pode só não ter fechado ainda: espera um mês antes de dizer que o TikTok pagou
        await sql("UPDATE devolucoes SET pago_por=%s, compensado=CASE WHEN id=%s THEN %s ELSE 0 END, contas_em=now() WHERE canal=%s AND pedido=%s AND reembolso > 0",
                  ("pliar" if c["debito"] else "canal" if antiga and r.get("statement_transactions") else "confirmar", d["id"], c["compensado"], canais.tiktok.nome, d["pedido"]))
        n += 1
    return n


async def sincronizar_tiktok() -> int:
    canal, n = canais.tiktok.nome, 0
    desde = int(time.time()) - DIAS_HISTORICO * 86400
    antes = {x["chave"]: x for x in await sql("SELECT chave, canal_em, completa FROM devolucoes WHERE canal=%s", (canal,))}
    casos = await canais.buscar_tiktok("returns", "return_orders", desde)
    # cancelamento comum não é devolução: entram só o pacote perdido ou danificado e o que espera resposta da Pliar
    cancelados = await canais.buscar_tiktok("cancellations", "cancellations", desde)
    casos += [canais.cancelamento_tiktok(x) for x in cancelados if "reason_package_" in (x.get("cancel_reason") or "")
              or x.get("seller_next_action_response") or str(x["cancel_id"]) in antes]
    novos = [x for x in casos if not (a := antes.get(str(x["return_id"]))) or not a["completa"] or a["canal_em"] != canais.ts(x["update_time"])]
    pedidos = sorted({str(x["order_id"]) for x in novos})
    vendidos = await canais.talvez(canais.itens_tiktok(pedidos)) if pedidos else {}
    for x in novos:
        registros, ok = [], True
        if "cancel_id" not in x:
            r = await canais.talvez(canais.tiktok_get(f"/return_refund/202309/returns/{x['return_id']}/records", {"locale": "pt-BR"}))
            if r is None and str(x["return_id"]) in antes:
                continue  # falha passageira não pode apagar o que já foi lido
            registros, ok = sorted((r or {}).get("records") or [], key=lambda r: r.get("create_time") or 0), r is not None
        d = canais.normaliza_tiktok(x, registros, (vendidos or {}).get(str(x["order_id"])) or [])
        ident = await gravar(d, completa=ok and vendidos is not None)
        await guardar_caso(ident, canais.caso_tiktok(x, d["etapa"], registros))
        if registros:
            await acompanhar(ident, canais.percurso_tiktok(registros))
        n += 1
    # o pacote que foi bipado deixa de ser só um reembolso
    await sql("UPDATE devolucoes d SET tipo='devolucao' WHERE d.canal=%s AND d.tipo='reembolso' AND EXISTS (SELECT 1 FROM conferencias c WHERE c.devolucao_id=d.id)", (canal,))
    await ler_contas_tiktok()
    if n:
        log("tiktok:", ", ".join(f"{x['tipo']}/{x['etapa']}={x['n']} (R$ {x['v']}, {x['s']} sem SKU)" for x in await sql(
            "SELECT tipo, etapa, count(*) AS n, sum(reembolso) AS v, count(*) FILTER (WHERE itens->0->>'sku' = '') AS s FROM devolucoes WHERE canal=%s GROUP BY 1, 2 ORDER BY 1, 2", (canal,))))
        log("tiktok, quem pagou:", ", ".join(f"{x['p']}={x['n']} (R$ {x['v']})" for x in await sql(
            "SELECT pago_por AS p, count(*) AS n, sum(reembolso) AS v FROM devolucoes WHERE canal=%s AND reembolso > 0 GROUP BY 1 ORDER BY 1", (canal,))))
        v = await sql("SELECT count(*) AS n, coalesce(sum(reembolso), 0) AS v FROM devolucoes WHERE canal=%s AND movimento=%s", (canal, canais.SEM_RESPOSTA), um=True)
        log(f"tiktok, aprovados porque ninguém respondeu: {v['n']} (R$ {v['v']})")
    return n


async def sincronizar_shein() -> int:
    """Pós-venda da Shein: devoluções e reembolsos. A primeira leitura vai pela data do pedido; depois, só o que mudou e o que está aberto."""
    canal, nome, agora = canais.shein.nome, "Shein: pós-venda", datetime.datetime.now(UTC)
    antes = await lido_ate(nome)
    corte = agora - datetime.timedelta(days=DIAS_HISTORICO)
    mudou = await canais.casos_shein(max(corte, antes - datetime.timedelta(days=1)) if antes else corte, bool(antes))
    abertos = [x["chave"] for x in await sql("SELECT chave FROM devolucoes WHERE canal=%s AND caso='aberto' AND NOT manual", (canal,))]
    casos, devolucoes = await canais.detalhes_shein(sorted({*mudou, *abertos}))
    for x in casos:
        dev = devolucoes.get(x.get("returnOrderNo") or "") or {}
        if x.get("returnOrderNo") and not dev and x["aftersalesOrderNo"] in abertos:
            continue  # resposta pela metade não pode apagar o que já foi lido
        d = canais.normaliza_shein(x, dev)
        d["canal_em"] = mudou.get(x["aftersalesOrderNo"]) or d["canal_em"]
        ident = await gravar(d, completa=not x.get("returnOrderNo") or bool(dev))
        await guardar_caso(ident, canais.caso_shein(x, d))
        await sql("UPDATE devolucoes SET entregue_em=coalesce(%s, entregue_em), compensar_ate=%s WHERE id=%s", (canais.hora_shein(dev.get("sellerSignedTime")), canais.recurso_shein(x), ident))
    await sql("UPDATE devolucoes d SET tipo='devolucao' WHERE d.canal=%s AND d.tipo='reembolso' AND EXISTS (SELECT 1 FROM conferencias c WHERE c.devolucao_id=d.id)", (canal,))
    await marcar_lido(nome, agora)
    log("shein:", ", ".join(f"{x['tipo']}/{x['etapa']}={x['n']} (R$ {x['v']}, {x['c']} com recurso de frete)" for x in await sql(
        "SELECT tipo, etapa, count(*) AS n, sum(reembolso) AS v, count(*) FILTER (WHERE compensar_ate > now()) AS c FROM devolucoes WHERE canal=%s GROUP BY 1, 2 ORDER BY 1, 2", (canal,))))
    return len(casos)


async def complemento(caminho: str) -> tuple[dict | None, bool]:
    """Dado extra do Mercado Livre. O segundo valor diz se dá para confiar: falha passageira faz ler de novo no próximo ciclo."""
    try:
        return await canais.ml_get(caminho), True
    except CanalErro as e:
        return None, str(e) in ("erro 400", "erro 403", "erro 404")


async def sincronizar_ml() -> int:
    corte = datetime.datetime.now(UTC) - datetime.timedelta(days=DIAS_HISTORICO)
    vistos = {r["chave"]: r for r in await sql("SELECT id, chave, canal_em, etapa, completa, acompanhada_em, tipo, rastreio, sincronizada_em FROM devolucoes WHERE canal='Mercado Livre'")}
    meio_dia = datetime.datetime.now(UTC) - datetime.timedelta(hours=12)  # o que vai para o armazém do canal não passa pela Pliar: basta reler duas vezes por dia
    n = 0
    for situacao in ("opened", "closed"):
        for pagina in range(20):
            r = await canais.ml_get("/post-purchase/v1/claims/search", {
                "status": situacao, "sort": "last_updated:desc", "limit": 50, "offset": pagina * 50})
            dados = r.get("data") or []
            for c in dados:
                if c.get("type") not in ("returns", "mediations") or canais.ts(c.get("date_created")) < corte:
                    continue
                antes = vistos.get(str(c["id"]))
                # entregue, encerrada e sem mudança desde a última leitura: nada a buscar
                if antes and antes["completa"] and antes["canal_em"] == canais.ts(c["last_updated"]) and (antes["etapa"] not in ("caminho", "armazem", "responder") or antes["etapa"] == "armazem" and antes["sincronizada_em"] > meio_dia) \
                        and (antes["etapa"] != "chegou" or antes["acompanhada_em"]):
                    if not antes["tipo"]:  # gravada antes de o app guardar a decisão: a lista já traz o que falta
                        await guardar_caso(antes["id"], canais.caso_ml(c, None, {"shipments": True} if antes["rastreio"] else None))
                    continue
                base = f"/post-purchase/v1/claims/{c['id']}"
                try:
                    retorno = await canais.ml_get(f"/post-purchase/v2/claims/{c['id']}/returns")
                except CanalErro as e:
                    if str(e) != "erro 404":  # 404 = reclamação sem devolução; outro erro fica para o próximo ciclo
                        log("ml retorno", c["id"], e)
                        continue
                    retorno = None
                num = c.get("resource_id") if c.get("resource") == "order" else None
                if not num:
                    num = next((o.get("order_id") for o in (retorno or {}).get("orders") or []), None)
                pedido, ok1 = await complemento(f"/orders/{num}") if num else (None, True)
                if not ok1 and antes:
                    continue
                detalhe, ok2 = await complemento(base + "/detail")
                reputacao, ok3 = await complemento(base + "/affects-reputation")
                d = canais.normaliza_ml(c, retorno, detalhe, pedido, reputacao)
                ident = await gravar(d, completa=ok1 and ok2 and ok3)
                await guardar_caso(ident, canais.caso_ml(c, pedido, retorno))
                envio = next((s.get("shipment_id") for s in (retorno or {}).get("shipments") or [] if (s.get("destination") or {}).get("name") == "seller_address"), None)
                if envio and d["etapa"] in ("caminho", "chegou"):
                    historia, ok4 = await complemento(f"/shipments/{envio}/history")
                    previsao, ok5 = await complemento(f"/shipments/{envio}/lead_time")
                    if ok4 and ok5:
                        await acompanhar(ident, canais.percurso_ml(historia or {}, previsao or {}))
                n += 1
            if len(dados) < 50 or canais.ts(dados[-1]["last_updated"]) < corte:
                break
    return n


async def notas_do_trecho(inicio: datetime.date, fim: datetime.date, tem: set) -> list[dict]:
    """O Olist às vezes recusa um período inteiro por causa de um dia: divide ao meio até isolar."""
    try:
        return await canais.notas_de_devolucao(inicio, fim, tem)
    except CanalErro as e:
        if not str(e).startswith("erro 400"):
            raise
        log(f"olist recusou as notas de {inicio} a {fim}:", e)
        if inicio == fim:
            return []
        meio = inicio + (fim - inicio) // 2
        return await notas_do_trecho(inicio, meio, tem) + await notas_do_trecho(meio + datetime.timedelta(days=1), fim, tem)


NOTAS_LIDAS = f"notas de devolução de cliente, {DIAS_HISTORICO} dias"


async def nota_sumiu(nota_id: int, numero: str) -> bool:
    """A nota foi excluída no Olist? Só vale com duas respostas "não encontrada" e sem ela na busca pelo número: por engano, o app faria outra."""
    for espera in (0, 3):
        await asyncio.sleep(espera)
        try:
            await canais.olist_get(f"/notas/{nota_id}", None, (3, 10))
            return False
        except CanalErro as e:
            if str(e) != "erro 404":
                raise
    r = await canais.olist_get("/notas", {"numero": numero, "tipo": "E", "limit": 20}, (3, 10))
    if not isinstance(r.get("itens"), list):
        raise CanalErro("resposta sem a lista de notas")
    return bool(numero) and not any(str(x.get("id")) == str(nota_id) for x in r["itens"])


async def reler_notas_abertas() -> None:
    """Notas ainda sem autorização, uma por uma: a leitura por data não mostra a que foi excluída nem a autorizada semanas depois."""
    for x in await sql("SELECT n.id, n.numero, n.situacao FROM notas_devolucao n WHERE n.situacao IN ('1', '4', '5', '9', '10') AND NOT EXISTS "
                       "(SELECT 1 FROM emissoes e WHERE e.nota_id=n.id AND e.estado='andamento') ORDER BY n.id DESC LIMIT 40"):
        try:
            try:
                n = await canais.olist_sem_pressa(f"/notas/{x['id']}")
            except CanalErro as e:
                if str(e) != "erro 404" or not await nota_sumiu(x["id"], x["numero"]):
                    raise
                n = None
        except CanalErro as e:  # na dúvida nada muda: tenta na próxima leitura
            log("nota sem autorização, fica para depois:", x["numero"], e)
            continue
        if n is not None:
            if n.get("situacao") and str(n["situacao"]) != x["situacao"]:
                await sql("UPDATE notas_devolucao SET situacao=%s WHERE id=%s", (str(n["situacao"]), x["id"]))
            continue
        log(f"nota {x['numero']} foi excluída no Olist")
        for e in await sql("UPDATE emissoes SET estado='erro', nota_id=NULL, detalhe=%s, em=now() WHERE nota_id=%s AND estado <> 'andamento' RETURNING devolucao_id, usuario_id",
                           (f"A nota {x['numero']} foi excluída no Olist. Dá para criar outra.", x["id"])):
            await evento(e["devolucao_id"], {"id": e["usuario_id"]}, "nota excluída no Olist", {"nota": x["id"], "numero": x["numero"]})
        await sql("DELETE FROM notas_devolucao n WHERE id=%s AND NOT EXISTS (SELECT 1 FROM emissoes e WHERE e.nota_id=n.id)", (x["id"],))


async def sincronizar_olist() -> int:
    """Notas de devolução já emitidas no Olist, ligadas ao pedido da venda que elas referenciam."""
    hoje = datetime.datetime.now(BRT).date()
    tem = {r["id"] for r in await sql("SELECT id FROM notas_devolucao")}
    completo = await sql("SELECT 1 FROM sincronizacao WHERE canal=%s", (NOTAS_LIDAS,), um=True)
    n, fora = 0, 0
    for dias in range(0, 20 if completo else DIAS_HISTORICO, 10):
        fim = hoje - datetime.timedelta(days=dias)
        for x in await notas_do_trecho(fim - datetime.timedelta(days=9), fim, tem):
            if not x["de_cliente"]:  # nota de estoque ou armazenagem (FBA, Full): não é devolução
                fora += 1
                await sql("DELETE FROM notas_devolucao n WHERE id=%s AND NOT EXISTS (SELECT 1 FROM emissoes e WHERE e.nota_id=n.id)", (x["id"],))
                continue
            n += 1
            if x["id"] in tem:
                await sql("UPDATE notas_devolucao SET numero=%s, situacao=%s, valor=%s WHERE id=%s", (x["numero"], x["situacao"], x["valor"], x["id"]))
                continue
            try:
                chave, pedido = await canais.venda_da_devolucao(x["id"])
            except CanalErro as e:  # tenta de novo na próxima leitura
                log("nota de devolução sem a venda:", x["numero"], e)
                continue
            await sql("INSERT INTO notas_devolucao (id, numero, situacao, emitida_em, valor, venda_chave, pedido) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                      "ON CONFLICT (id) DO NOTHING", (x["id"], x["numero"], x["situacao"], x["emitida_em"], x["valor"], chave, pedido))
    if completo:
        await reler_notas_abertas()
    guardadas = await sql("SELECT count(*) AS n FROM notas_devolucao", um=True)
    log(f"notas de devolução: {n} de cliente, {fora} de estoque ou armazenagem ignoradas, {guardadas['n']} guardadas")
    # nota do app que a Sefaz rejeitou depois, ou que foi cancelada no Olist: volta a aceitar nova tentativa
    await sql("UPDATE emissoes e SET estado='conferir', detalhe='A Sefaz rejeitou a nota ' || n.numero || '. Veja o motivo no Olist.' "
              "FROM notas_devolucao n WHERE n.id=e.nota_id AND e.estado='transmitida' AND n.situacao='5'")
    await sql("UPDATE emissoes e SET estado='erro', nota_id=NULL, detalhe='A nota ' || n.numero || ' foi cancelada no Olist.' "
              "FROM notas_devolucao n WHERE n.id=e.nota_id AND e.estado IN ('transmitida', 'pendente') AND n.situacao='3'")
    # criada pelo app e transmitida por uma pessoa no Olist
    await sql("UPDATE emissoes e SET estado='transmitida', detalhe='' FROM notas_devolucao n WHERE n.id=e.nota_id AND e.estado IN ('pendente', 'conferir') AND n.situacao IN ('6', '7')")
    # só depois de ler o histórico inteiro sem erro as próximas leituras olham apenas os últimos dias
    await sql("INSERT INTO sincronizacao (canal, ultimo_ok) VALUES (%s, now()) ON CONFLICT (canal) DO UPDATE SET ultimo_ok=now()", (NOTAS_LIDAS,))
    return n


# linha em que ninguém mexeu
SEM_USO = "".join(f"AND NOT EXISTS (SELECT 1 FROM {t} t WHERE t.devolucao_id=d.id) " for t in ("conferencias", "midias", "resultados", "emissoes", "eventos"))


async def lido_ate(nome: str) -> datetime.datetime | None:
    return (await sql("SELECT ultimo_ok FROM sincronizacao WHERE canal=%s", (nome,), um=True) or {}).get("ultimo_ok")


async def marcar_lido(nome: str, ate: datetime.datetime) -> None:
    await sql("INSERT INTO sincronizacao (canal, ultimo_ok) VALUES (%s, %s) ON CONFLICT (canal) DO UPDATE SET ultimo_ok=EXCLUDED.ultimo_ok, em=now()", (nome, ate))


async def vendas_classic(pedidos: set[str]) -> dict[str, list[str]]:
    """Quais produtos de cada pedido foram vendidos pelo Classic. A venda não muda, então cada pedido é lido uma vez só."""
    sabe = {x["pedido"]: x["classic"] for x in await sql("SELECT pedido, classic FROM amazon_vendas WHERE pedido = ANY(%s)", (list(pedidos),))}
    for pedido in sorted(pedidos - sabe.keys()):
        await asyncio.sleep(canais.PAUSA_AMAZON)
        try:
            skus = await canais.skus_classic(pedido)
        except CanalErro as e:
            log("amazon, venda no extrato:", pedido, e)
            continue
        if skus is not None:
            sabe[pedido] = skus
            await sql("INSERT INTO amazon_vendas (pedido, classic) VALUES (%s, %s) ON CONFLICT (pedido) DO NOTHING", (pedido, Jsonb(skus)))
    return sabe


async def sincronizar_amazon() -> int:
    """A Amazon não tem uma lista única. Junta os relatórios de devolução (Classic e envio próprio) com os reembolsos do extrato,
    que são a única fonte automática do Onsite. Reembolso não prova que há pacote voltando."""
    n, falha = 0, None
    for nome, tipo, ler, dias in (("Amazon: devoluções do Classic", canais.RELATORIO_CLASSIC, classic_amazon, 90),
                                  ("Amazon: devoluções do envio próprio", canais.RELATORIO_PROPRIO, proprio_amazon, DIAS_HISTORICO)):
        try:
            r = await canais.relatorio_amazon(tipo, await lido_ate(nome), dias)
            if r:
                n += await ler(r[1])
                await marcar_lido(nome, r[0])
        except CanalErro as e:  # um relatório que falha não impede a leitura dos reembolsos
            log(nome, e)
            falha = e
    try:
        await ler_reclamacoes_amazon()
    except (CanalErro, ValueError, KeyError, TypeError) as e:  # complemento: não segura o resto
        log("amazon, reclamações:", type(e).__name__, str(e)[:200])
    agora = datetime.datetime.now(UTC)
    antes = await lido_ate("Amazon: reembolsos pelo imposto da venda")
    # relê uma semana: a Amazon pode demorar dias para lançar
    desde = max(agora - datetime.timedelta(days=DIAS_HISTORICO), antes - datetime.timedelta(days=7)) if antes and await lido_ate("Amazon: origem dos reembolsos") else agora - datetime.timedelta(days=DIAS_HISTORICO)
    lancados = await canais.reembolsos_amazon(desde)
    classic = await vendas_classic({ev["AmazonOrderId"] for ev in lancados if canais.falta_a_venda(ev)})
    achados: dict[tuple[str, str, str], dict] = {}
    for ev in lancados:
        canais.somar_reembolso(achados, ev, classic.get(ev["AmazonOrderId"], ()))
    # o canal faz parte da chave: sai o que estava num canal que mudou
    await sql("DELETE FROM reembolsos_amazon_canal WHERE em >= %s AND pedido = ANY(%s)", (desde, [k[0] for k in achados]))
    for (pedido, em, canal), x in achados.items():
        if x["valor"] > 0:
            await sql("INSERT INTO reembolsos_amazon_canal (pedido, em, canal, valor, debito, itens, origem) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                      "ON CONFLICT (pedido, em, canal) DO UPDATE SET valor=EXCLUDED.valor, debito=EXCLUDED.debito, itens=EXCLUDED.itens, origem=EXCLUDED.origem",
                      (pedido, em, canal, x["valor"], x["debito"], Jsonb(x["itens"]), x["origem"]))
            n += 1
    if not antes:  # a primeira leitura guardava a primeira nota do pedido, que podia ser de outro canal: refaz essas linhas
        await sql("DELETE FROM devolucoes d WHERE d.canal LIKE 'Amazon%%' AND NOT d.manual AND d.etapa='reembolsada' AND d.nota->>'canal' <> d.canal " + SEM_USO)
    await marcar_lido("Amazon: reembolsos pelo imposto da venda", agora)
    await marcar_lido("Amazon: origem dos reembolsos", agora)
    await criar_reembolsadas()
    await aplicar_reembolsos()
    log("amazon, garantias e contestações no extrato:", ", ".join(f"{x['origem']}={x['n']} (R$ {x['v']})" for x in await sql(
        "SELECT origem, count(*) AS n, sum(valor) AS v FROM reembolsos_amazon_canal WHERE origem <> '' GROUP BY 1")) or "nenhuma")
    log("amazon por canal:", ", ".join(f"{x['canal']}={x['n']} ({x['r']} com reembolso, R$ {x['v']})" for x in await sql(
        "SELECT canal, count(*) AS n, count(*) FILTER (WHERE reembolso > 0) AS r, sum(reembolso) AS v FROM devolucoes WHERE canal LIKE 'Amazon%%' GROUP BY 1 ORDER BY 1")))
    log("amazon, pedidos de 22/11 a 20/12:", ", ".join(f"{x['canal']}={x['n']}" for x in await sql(
        "SELECT d.canal, count(DISTINCT a.pedido) AS n FROM reembolsos_amazon_canal a JOIN devolucoes d ON d.pedido=a.pedido AND d.canal=a.canal "
        "WHERE a.em >= '2026-11-22 00:00-03' AND a.em < '2026-12-21 00:00-03' GROUP BY 1 ORDER BY 1")))
    log("amazon por dia:", ", ".join(f"{x['dia']}={x['n']} (R$ {x['v']})" for x in await sql(
        "SELECT (em AT TIME ZONE 'UTC')::date AS dia, count(*) AS n, sum(valor) AS v FROM reembolsos_amazon_canal WHERE em > now() - interval '5 days' GROUP BY 1 ORDER BY 1")))
    if falha:
        raise falha
    return n


async def classic_amazon(linhas: list[dict]) -> int:
    """FBA Classic: o produto volta para o armazém da Amazon, mas o motivo e o comentário do comprador interessam."""
    corte = datetime.datetime.now(UTC) - datetime.timedelta(days=DIAS_HISTORICO)
    pedidos: dict[str, list[dict]] = {}
    for x in linhas:
        if x.get("order-id") and canais.ts(x["return-date"]) >= corte:
            pedidos.setdefault(x["order-id"], []).append(x)
    for pedido, xs in pedidos.items():
        em, (grupo, motivo) = min(canais.ts(x["return-date"]) for x in xs), canais.motivo_amazon(xs[0]["reason"])
        ident = await gravar({
            "canal": AMAZON_CLASSIC, "chave": f"pedido-{pedido}", "pedido": pedido,
            "codigos": [pedido, *{x["license-plate-number"].upper() for x in xs if x.get("license-plate-number")}],
            "rastreio": "", "grupo_motivo": grupo, "motivo": motivo,
            "texto_comprador": " / ".join(dict.fromkeys(x["customer-comments"] for x in xs if x.get("customer-comments"))),
            "situacao_canal": xs[0].get("detailed-disposition") or "", "etapa": "armazem", "valor": 0, "prazo": None, "afeta_reputacao": None,
            "criada_em": em, "canal_em": max(canais.ts(x["return-date"]) for x in xs), "fotos_comprador": [],
            "itens": [{"nome": x["product-name"], "sku": x["sku"], "quantidade": int(x["quantity"] or 1), "imagem": None} for x in xs]})
        await sql("UPDATE devolucoes SET tipo='devolucao', caso='encerrado' WHERE id=%s", (ident,))
    return len(pedidos)


async def proprio_amazon(linhas: list[dict]) -> int:
    """Envio próprio: pedidos de devolução com motivo, rastreio e entrega."""
    n = 0
    for x in linhas:
        pedido, criada = x.get("Order ID") or "", canais.dia_amazon(x.get("Return request date") or "")
        if not pedido or not criada:
            continue
        grupo, motivo = canais.motivo_amazon(x.get("Return Reason") or "")
        entregue, situacao = canais.dia_amazon(x.get("Return delivery date") or ""), x.get("Return request status") or ""
        etapa = "chegou" if entregue else "caminho" if situacao == "Approved" else "sem_retorno" if situacao in ("Denied", "Closed", "Cancelled") else "analise"
        rastreio = x.get("Tracking ID") or ""
        # o pacote pode ter sido bipado antes, com o canal que o Olist deu
        antes = await sql("SELECT d.canal, d.chave, d.valor, d.etapa FROM devolucoes d WHERE d.pedido=%s AND d.canal LIKE 'Amazon%%' ORDER BY d.id LIMIT 1", (pedido,), um=True)
        if antes and antes["etapa"] == "chegou":
            etapa = "chegou"
        ident = await gravar({
            "canal": antes["canal"] if antes else AMAZON_PROPRIO, "chave": antes["chave"] if antes else f"pedido-{pedido}", "pedido": pedido,
            "codigos": [c.upper() for c in (pedido, x.get("Amazon RMA ID"), x.get("Merchant RMA ID"), rastreio) if c],
            "rastreio": rastreio, "grupo_motivo": grupo, "motivo": motivo, "texto_comprador": "", "situacao_canal": situacao, "etapa": etapa,
            "valor": antes["valor"] if antes and antes["valor"] else canais.valor(x.get("Order Amount")), "prazo": entregue + datetime.timedelta(days=7) if entregue else None,
            "afeta_reputacao": None, "criada_em": criada, "canal_em": entregue or criada, "fotos_comprador": [],
            # as peças vindas do Olist, usadas na conferência, valem mais que o nome do anúncio
            "itens": [] if antes else [{"nome": x.get("Item Name") or "", "sku": x.get("Merchant SKU") or "", "quantidade": int(x.get("Return quantity") or 1), "imagem": None}]})
        await sql("UPDATE devolucoes SET tipo='devolucao', caso=CASE WHEN caso='' THEN 'aberto' ELSE caso END, entregue_em=coalesce(%s, entregue_em), compensado=%s WHERE id=%s",
                  (entregue, canais.valor(x.get("SafeT claim reimbursement amount")), ident))
        n += 1
    return n


# a devolução que recebe o reembolso: a do mesmo canal ou, se o pacote foi bipado com outro nome de canal, a única do pedido
DONA_DO_REEMBOLSO = ("(SELECT i.id FROM devolucoes i WHERE i.pedido=a.pedido AND i.canal LIKE 'Amazon%%' AND (i.canal=a.canal OR i.manual) "
                     "ORDER BY i.canal=a.canal DESC, i.id LIMIT 1)")


async def criar_reembolsadas() -> None:
    """Reembolso de pedido que ainda não está na base: cria a linha no canal que o extrato indica, com as peças da nota de venda."""
    if not canais.olist.configurado:
        return
    diferem = 0
    for x in await sql("SELECT a.pedido, a.canal, min(a.em) AS em, sum(a.valor) AS valor FROM reembolsos_amazon_canal a "
                       f"WHERE {DONA_DO_REEMBOLSO} IS NULL GROUP BY 1, 2 ORDER BY 3 DESC"):
        await asyncio.sleep(PAUSA_OLIST)  # devagar, para não tomar a vez de quem está bipando
        try:
            nota = await canais.nota_de_venda(x["pedido"], x["canal"], float(x["valor"]))
        except CanalErro as e:
            log("amazon, venda no olist", e)
            if str(e) == "erro 429":
                await asyncio.sleep(30)
            continue
        if nota and nota["canal"] != x["canal"]:
            diferem += 1
            log("amazon, canal diferente:", "extrato", x["canal"], "olist", nota["canal"])
        await sql("INSERT INTO devolucoes (canal, chave, pedido, codigos, motivo, etapa, valor, prazo, criada_em, canal_em, itens, nota, completa) "
                  "VALUES (%s,%s,%s,%s,'Motivo não veio do canal',%s,%s,%s,%s,%s,%s,%s,true) ON CONFLICT (canal, chave) DO NOTHING",
                  (x["canal"], f"pedido-{x['pedido']}", x["pedido"], [x["pedido"]], "armazem" if x["canal"] == AMAZON_CLASSIC else "reembolsada", x["valor"],
                   x["em"] + datetime.timedelta(days=7) if x["canal"] == AMAZON_PROPRIO else None, x["em"], x["em"],
                   Jsonb([{"nome": p["nome"], "sku": p["codigo"], "quantidade": p["quantidade"], "imagem": None} for p in (nota or {}).get("pecas") or []]),
                   Jsonb(nota) if nota else None))
    duvida = await sql(f"SELECT pedido, criada_em, reembolso FROM devolucoes WHERE canal='{ONSITE}' AND nota->>'canal'='{AMAZON_CLASSIC}' ORDER BY criada_em DESC")
    if duvida:
        log(f"onsite no extrato e classic no olist: {len(duvida)}:", ", ".join(f"{x['pedido']} ({x['criada_em']:%d/%m} R$ {x['reembolso']})" for x in duvida[:25]))
    if diferem:
        log("amazon, canais diferentes entre extrato e olist:", diferem)


async def ler_reclamacoes_amazon() -> None:
    """O que a Amazon informa de reclamação: as avaliações do vendedor, com o pedido, e a contagem de garantias de A a Z e compras contestadas."""
    nome = "Amazon: avaliações do vendedor"
    r = await canais.relatorio_amazon(canais.RELATORIO_AVALIACOES, await lido_ate(nome), 90, canais.avaliacoes_amazon)
    if r:
        for x in r[1]:
            await sql("INSERT INTO amazon_avaliacoes (pedido, em, estrelas, texto) VALUES (%(pedido)s, %(em)s, %(estrelas)s, %(texto)s) "
                      "ON CONFLICT (pedido) DO UPDATE SET em=EXCLUDED.em, estrelas=EXCLUDED.estrelas, texto=EXCLUDED.texto", x)
        # a que sumiu do relatório foi retirada pela Amazon ou pelo comprador
        await sql("DELETE FROM amazon_avaliacoes WHERE em > current_date - 85 AND em < %s::date - 1 AND NOT pedido = ANY(%s)", (r[0], [x["pedido"] for x in r[1]]))
        await marcar_lido(nome, r[0])
    nome = "Amazon: saúde da conta"
    r = await canais.relatorio_amazon(canais.RELATORIO_SAUDE, await lido_ate(nome), 0, canais.saude_amazon)
    if r:
        await sql("INSERT INTO amazon_saude (lida_em, linhas) VALUES (%s, %s) ON CONFLICT (unica) DO UPDATE SET lida_em=EXCLUDED.lida_em, linhas=EXCLUDED.linhas", (r[0], Jsonb(r[1])))
        await marcar_lido(nome, r[0])
        log("amazon, saúde da conta:", r[1])


async def api_amazon(req: Request):
    """Reclamações da Amazon: o que ela informa por aqui."""
    await usuario(req)
    return saida({"saude": await sql("SELECT lida_em, linhas FROM amazon_saude", um=True), "ligado": canais.amazon.configurado,
                  "casos": await sql("SELECT a.pedido, a.em, a.canal, a.valor, a.origem, d.id FROM reembolsos_amazon_canal a LEFT JOIN LATERAL "
                                     "(SELECT id FROM devolucoes d WHERE d.pedido=a.pedido AND d.canal LIKE 'Amazon%%' ORDER BY d.canal=a.canal DESC, d.id LIMIT 1) d ON true "
                                     "WHERE a.origem <> '' ORDER BY a.em DESC LIMIT 100"),
                  "avaliacoes": await sql("SELECT v.pedido, v.em, v.estrelas, v.texto, d.id, d.canal, d.reembolso FROM amazon_avaliacoes v LEFT JOIN LATERAL "
                                          "(SELECT id, canal, reembolso FROM devolucoes d WHERE d.pedido=v.pedido ORDER BY d.id LIMIT 1) d ON true "
                                          "WHERE v.estrelas <= 3 AND v.em > current_date - 90 ORDER BY v.em DESC LIMIT 100")})


async def aplicar_reembolsos() -> None:
    """Põe em cada devolução o reembolso do pedido naquele canal."""
    await sql("UPDATE devolucoes d SET reembolso=s.valor, reembolso_em=s.em, decidida_em=s.em, caso='encerrado', decisao='comprador', pago_por='pliar', "
              "valor=CASE WHEN d.valor=0 THEN s.valor ELSE d.valor END FROM (SELECT x.id, sum(x.valor) AS valor, max(x.em) AS em FROM "
              f"(SELECT a.valor, a.em, {DONA_DO_REEMBOLSO} AS id FROM reembolsos_amazon_canal a) x WHERE x.id IS NOT NULL GROUP BY x.id) s WHERE d.id=s.id")
    await sql("UPDATE devolucoes d SET tipo=CASE WHEN d.etapa <> 'reembolsada' OR EXISTS (SELECT 1 FROM conferencias c WHERE c.devolucao_id=d.id) "
              "THEN 'devolucao' ELSE 'reembolso' END WHERE d.canal LIKE 'Amazon%%'")
    # sobra da primeira leitura, que classificava o pedido inteiro num canal só; o que alguém tocou fica
    await sql("DELETE FROM devolucoes d WHERE d.canal LIKE 'Amazon%%' AND NOT d.manual AND d.motivo='Motivo não veio do canal' AND d.rastreio='' AND d.etapa IN ('reembolsada', 'armazem') "
              "AND NOT EXISTS (SELECT 1 FROM reembolsos_amazon_canal a WHERE a.pedido=d.pedido AND a.canal=d.canal) "
              + SEM_USO)


async def auditoria_notas(dias: int = 180) -> None:
    """Confere todas as notas de entrada do Olist, uma vez: de qual venda é cada devolução, como nasceu e o que chegou sem nota. Só leitura."""
    nome = f"auditoria das notas de entrada, {dias} dias"
    if await lido_ate(nome) or not canais.olist.configurado:
        return
    hoje = datetime.datetime.now(BRT).date()
    notas, falhas = [], []
    async def trecho(a: datetime.date, b: datetime.date):
        try:
            notas.extend(await canais.notas_de_entrada(a, b))
        except CanalErro as e:
            if a == b:
                falhas.append(f"{a} ({e})")
                return
            meio = a + (b - a) // 2
            await trecho(a, meio)
            await trecho(meio + datetime.timedelta(days=1), b)
    for i in range(0, dias, 5):
        await trecho(hoje - datetime.timedelta(days=i + 4), hoje - datetime.timedelta(days=i))
    grupos: dict[tuple, list] = {}
    for x in notas:
        g = grupos.setdefault((x["origem"], x["emitente"], x["cfops"], x["destinatario"], x["situacao"]), [0, 0.0])
        g[0] += 1
        g[1] += x["valor"]
    log(f"auditoria: {len(notas)} notas de entrada de {hoje - datetime.timedelta(days=dias - 1)} a {hoje}; dias não lidos: {falhas or 'nenhum'}")
    for k, g in sorted(grupos.items(), key=str):
        log("auditoria grupo:", "origem {} | emitente {} | CFOP {} | cliente {} | situação {}".format(*k), f"= {g[0]} (R$ {g[1]:.2f})")
    for x in notas:
        if not x["devolucao"]:
            continue
        chave, pedido, canal, venda = await canais.venda_referenciada(x["id"])
        d = await sql("SELECT d.id, d.canal, d.etapa FROM devolucoes d WHERE %s <> '' AND (d.pedido=%s OR %s = ANY(d.codigos) OR d.nota->>'chave'=%s) LIMIT 1", (chave or pedido, pedido, pedido, chave), um=True)
        log(f"auditoria nota {x['numero']} série {x['serie']} de {x['data']}: situação {x['situacao']}, origem {x['origem']}, emitente {x['emitente']}, R$ {x['valor']}, "
            f"venda {venda or 'não referenciada'}, canal {canal or '?'}, pedido {pedido or '?'}, no app: {d['etapa'] if d else 'não'}")
    for x in await sql(f"SELECT d.canal, count(*) AS n, count(*) FILTER (WHERE nd.numero IS NOT NULL AND nd.situacao NOT IN ('1','5')) AS com, count(*) FILTER (WHERE {FILTROS['sem_nota']}) AS sem, "
                       f"coalesce(sum(d.valor) FILTER (WHERE {FILTROS['sem_nota']}), 0) AS v, min(d.canal_em)::date AS de, max(d.canal_em)::date AS ate, "
                       f"count(*) FILTER (WHERE d.nota->>'id' IS NULL) AS sem_venda {JUNCAO_TUDO} "
                       "WHERE d.tipo <> 'reclamacao' AND (d.etapa='chegou' OR c.devolucao_id IS NOT NULL) GROUP BY 1 ORDER BY 1"):
        log(f"auditoria chegaram {x['canal']}: {x['n']}, com nota {x['com']}, sem nota {x['sem']} (R$ {x['v']}), de {x['de']} a {x['ate']}, venda não ligada {x['sem_venda']}")
    log("auditoria reembolsadas sem pacote confirmado:", ", ".join(f"{x['canal']}={x['n']}, com nota {x['com']}" for x in await sql(
        f"SELECT d.canal, count(*) AS n, count(nd.numero) AS com {JUNCAO_TUDO} WHERE d.etapa IN ('reembolsada', 'armazem') GROUP BY 1 ORDER BY 1")))
    await marcar_lido(nome, datetime.datetime.now(UTC))


async def auditar() -> None:
    try:
        await auditoria_notas()
    except Exception as e:  # noqa: BLE001
        log("auditoria com falha", type(e).__name__, str(e)[:300])


DIAS_VENDAS = 30
DIAS_PERDIDAS = 180


async def guardar_vendas(canal: str, inicio: datetime.date, linhas: list[dict]) -> int:
    soma: dict[tuple, list] = {}
    for x in linhas:
        # anúncio sem código usa o nome, para não juntar produtos diferentes
        s = soma.setdefault((x["dia"], (x["sku"] or x["nome"]).strip()), [x["nome"], 0])
        s[1] += x["unidades"]
    async with pool.connection() as con, con.transaction():
        await con.execute("DELETE FROM vendas WHERE canal=%s AND dia >= %s", (canal, inicio))
        async with con.cursor() as cur:
            await cur.executemany("INSERT INTO vendas (canal, dia, sku, nome, unidades) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (canal, dia, sku) DO UPDATE SET unidades=EXCLUDED.unidades",
                                  [(canal, dia, sku, nome, n) for (dia, sku), (nome, n) in soma.items() if dia >= inicio])
    return sum(n for _, n in soma.values())


async def ler_vendas() -> None:
    """Quantas unidades de cada produto saíram por dia. Relê os últimos dias, porque o pedido ainda pode ser pago ou cancelado."""
    agora = datetime.datetime.now(UTC)
    hoje = agora.astimezone(BRT).date()
    for cliente, ler in ((canais.ml, canais.vendas_ml), (canais.shopee, canais.vendas_shopee)):
        nome = f"vendas {cliente.nome}"
        antes = await lido_ate(nome)
        if not cliente.configurado or (antes and antes > agora - datetime.timedelta(hours=6)):
            continue
        inicio = max(hoje - datetime.timedelta(days=DIAS_VENDAS), antes.astimezone(BRT).date() - datetime.timedelta(days=5)) if antes else hoje - datetime.timedelta(days=DIAS_VENDAS)
        try:
            log(f"{nome}: {await guardar_vendas(cliente.nome, inicio, await ler(inicio))} unidades desde {inicio}")
            await marcar_lido(nome, agora)
        except CanalErro as e:
            log(nome, e)
    if canais.amazon.configurado:
        try:
            r = await canais.relatorio_amazon(canais.RELATORIO_VENDAS, await lido_ate("vendas Amazon"), DIAS_VENDAS)
            if r:
                linhas = canais.vendas_amazon(r[1])
                inicio = min((x["dia"] for x in linhas), default=hoje)
                log(f"vendas Amazon: {await guardar_vendas('Amazon', inicio, linhas)} unidades desde {inicio}")
                await marcar_lido("vendas Amazon", r[0])
        except CanalErro as e:
            log("vendas Amazon", e)


async def ler_perdidas() -> None:
    agora = datetime.datetime.now(UTC)
    antes = await lido_ate("perdidas no transporte")
    if not canais.ml.configurado or (antes and antes > agora - datetime.timedelta(hours=3)):
        return
    try:
        achadas = await canais.perdidas_ml(agora.astimezone(BRT).date() - datetime.timedelta(days=DIAS_PERDIDAS))
        tem = {x["pedido"] for x in await sql("SELECT pedido FROM perdidas WHERE imagem IS NOT NULL")}
        for x in achadas:
            foto = None if x["pedido"] in tem or not x["anuncio"] else await canais.foto_do_anuncio(x["anuncio"])
            await sql("INSERT INTO perdidas (pedido, tipo, vendida_em, nome, sku, quantidade, imagem, valor, reembolso, coberta) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                      "ON CONFLICT (pedido) DO UPDATE SET tipo=EXCLUDED.tipo, imagem=coalesce(EXCLUDED.imagem, perdidas.imagem), reembolso=EXCLUDED.reembolso, coberta=EXCLUDED.coberta",
                      (x["pedido"], x["tipo"], x["vendida_em"], x["nome"], x["sku"], x["quantidade"], foto, x["valor"], x["reembolso"], x["coberta"]))
        # a que voltou a andar deixa de ser perdida, a não ser que alguém já tenha marcado
        await sql("DELETE FROM perdidas WHERE situacao='' AND NOT pedido = ANY(%s)", ([x["pedido"] for x in achadas],))
        await marcar_lido("perdidas no transporte", agora)
        log("perdidas no transporte:", ", ".join(f"{x['s']}={x['n']} (R$ {x['v']})" for x in await sql(
            f"SELECT {SITUACAO_PERDIDA} AS s, count(*) AS n, sum(p.valor) AS v FROM perdidas p GROUP BY 1 ORDER BY 1")))
    except CanalErro as e:
        log("perdidas no transporte:", e)


DIAS_INSUCESSO = 45
PAUSA_INSUCESSO = float(os.environ.get("PAUSA_INSUCESSO", "0.5"))


async def ler_insucessos() -> None:
    """Rastreio das vendas canceladas da Shopee. O pacote não entregue (SPX Insucesso) volta sem devolução aberta, e só o rastreio leva à venda.
    Cada venda é lida uma vez: a cancelada antes de sair não tem rastreio."""
    agora = int(time.time())
    ini, novos = agora - DIAS_INSUCESSO * 86400, 0
    vistos = {x["pedido"] for x in await sql("SELECT pedido FROM insucessos")}
    while ini < agora:
        fim, cursor = min(ini + 14 * 86400, agora), ""
        for _ in range(20):
            r = await canais.shopee_get("/api/v2/order/get_order_list", {"time_range_field": "create_time", "time_from": ini, "time_to": fim,
                                                                         "page_size": 100, "order_status": "CANCELLED", "cursor": cursor})
            for pedido in (str(o["order_sn"]) for o in r.get("order_list") or []):
                if pedido in vistos:
                    continue
                t = await canais.talvez(canais.shopee_get("/api/v2/logistics/get_tracking_number", {"order_sn": pedido}))
                if t is None:
                    continue
                await sql("INSERT INTO insucessos (pedido, rastreio) VALUES (%s, %s) ON CONFLICT DO NOTHING", (pedido, str(t.get("tracking_number") or "").upper()))
                vistos.add(pedido)
                novos += 1
                await asyncio.sleep(PAUSA_INSUCESSO)
            cursor = r.get("next_cursor") or ""
            if not r.get("more") or not cursor:
                break
        ini = fim
    await sql("DELETE FROM insucessos WHERE lido_em < now() - interval '120 days'")
    if novos:
        n = await sql("SELECT count(*) AS n, count(*) FILTER (WHERE rastreio <> '') AS com FROM insucessos", um=True)
        log(f"canceladas da Shopee: {novos} novas, {n['com']} de {n['n']} com rastreio")


async def ciclo_vendas() -> None:
    while True:
        for f in (ler_insucessos, ler_perdidas, ler_vendas, ler_custos_dos_erros):
            try:
                await f()
            except Exception as e:  # noqa: BLE001
                log(f"falha {f.__name__}: {type(e).__name__}: {str(e)[:300]}")
        await asyncio.sleep(INTERVALO)


async def ciclo(cliente: canais.ClienteMCP, funcao, intervalo: int = INTERVALO):
    """Repete a leitura de um canal; erro fica visível na tela e no log."""
    while True:
        if cliente.configurado:
            t0 = time.time()
            try:
                n = await funcao()
                await sql("INSERT INTO sincronizacao (canal, ultimo_ok, erro) VALUES (%s, now(), NULL) "
                          "ON CONFLICT (canal) DO UPDATE SET ultimo_ok=now(), erro=NULL, em=now()", (cliente.nome,))
                etapas = await sql("SELECT etapa, count(*) AS n, count(*) FILTER (WHERE prazo > now()) AS no_prazo, count(*) FILTER (WHERE NOT completa) AS parciais "
                                   "FROM devolucoes WHERE canal LIKE %s GROUP BY 1 ORDER BY 1", (cliente.nome + "%",))
                log(f"sincronizou {cliente.nome}: {n} em {time.time() - t0:.0f}s",
                    ", ".join(f"{e['etapa']}={e['n']} ({e['no_prazo']} no prazo, {e['parciais']} parciais)" for e in etapas))
            except Exception as e:  # noqa: BLE001
                msg = str(e) if isinstance(e, CanalErro) else f"erro interno ({type(e).__name__})"
                log(f"falha {cliente.nome}: {type(e).__name__}: {str(e)[:300]}")
                with contextlib.suppress(Exception):
                    await sql("INSERT INTO sincronizacao (canal, erro) VALUES (%s, %s) "
                              "ON CONFLICT (canal) DO UPDATE SET erro=EXCLUDED.erro, em=now()", (cliente.nome, msg))
        await asyncio.sleep(intervalo)


# ---------- acesso ----------

def cifra(senha: str, sal: str | None = None) -> str:
    sal = sal or secrets.token_hex(16)
    return f"{sal}${hashlib.scrypt(senha.encode(), salt=sal.encode(), n=16384, r=8, p=1).hex()}"


def confere_senha(senha: str, guardada: str) -> bool:
    return hmac.compare_digest(cifra(senha, guardada.split("$")[0]), guardada)


class Recusa(Exception):
    def __init__(self, msg: str, codigo: int = 400):
        self.msg, self.codigo = msg, codigo


falhas: dict[str, list[float]] = {}


def freio(chave: str, limite: int = 8) -> None:
    agora = time.time()
    falhas[chave] = [t for t in falhas.get(chave, []) if agora - t < 900]
    if len(falhas[chave]) >= limite:
        raise Recusa("Muitas tentativas. Espere 15 minutos.", 429)


def aparelho(req: Request) -> str:
    """Endereço de quem está entrando, informado pelo Railway."""
    return (req.headers.get("x-real-ip") or req.headers.get("x-forwarded-for") or (req.client.host if req.client else "")).split(",")[-1].strip()


def resumo_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


async def usuario(req: Request) -> dict:
    t = req.cookies.get(COOKIE, "")
    u = await sql("SELECT u.id, u.nome, u.admin FROM sessoes s JOIN usuarios u ON u.id=s.usuario_id "
                  "WHERE s.token=%s AND s.expira>now() AND u.ativo", (resumo_token(t),), um=True) if t else None
    if not u:
        raise Recusa("Entre de novo.", 401)
    return u


async def corpo(req: Request) -> dict:
    if "application/json" not in req.headers.get("content-type", ""):
        raise Recusa("Formato inválido.")
    try:
        d = await req.json()
    except ValueError:
        raise Recusa("Formato inválido.") from None
    if not isinstance(d, dict):
        raise Recusa("Formato inválido.")
    return d


def nome_senha(d: dict) -> tuple[str, str]:
    nome, senha = str(d.get("nome") or "").strip(), str(d.get("senha") or "")
    if not 2 <= len(nome) <= 40:
        raise Recusa("Escreva o nome.")
    if not 8 <= len(senha) <= 100:
        raise Recusa("A senha precisa de pelo menos 8 caracteres.")
    return nome, senha


async def abrir_sessao(u: dict) -> Response:
    t = secrets.token_urlsafe(32)
    await sql("INSERT INTO sessoes VALUES (%s, %s, now() + %s * interval '1 day')", (resumo_token(t), u["id"], DIAS_SESSAO))
    r = JSONResponse({"nome": u["nome"], "admin": u["admin"]})
    r.set_cookie(COOKIE, t, max_age=DIAS_SESSAO * 86400, httponly=True, secure=COOKIE_SEGURO, samesite="lax")
    return r


async def api_entrar(req: Request):
    d = await corpo(req)
    nome = str(d.get("nome") or "").strip().lower()
    # o bloqueio é do nome naquele aparelho: um estranho não consegue mais impedir a equipe de entrar
    chave, rede = f"{nome}|{aparelho(req)}", f"rede|{aparelho(req)}"
    freio(chave)
    freio(rede, 40)
    u = await sql("SELECT * FROM usuarios WHERE lower(nome)=%s AND ativo", (nome,), um=True)
    if not u or not await asyncio.to_thread(confere_senha, str(d.get("senha") or ""), u["senha"]):
        falhas[chave].append(time.time())
        falhas[rede].append(time.time())
        raise Recusa("Nome ou senha não conferem.", 401)
    falhas.pop(chave, None)
    return await abrir_sessao(u)


async def api_primeiro(req: Request):
    """Cria o primeiro administrador. Só funciona com o código e enquanto não há ninguém cadastrado."""
    d = await corpo(req)
    freio("primeiro")
    if not CODIGO_INICIAL or not hmac.compare_digest(str(d.get("codigo") or "").encode(), CODIGO_INICIAL.encode()):
        falhas["primeiro"].append(time.time())
        raise Recusa("Este link de primeiro acesso não vale.", 403)
    nome, senha = nome_senha(d)
    async with pool.connection() as con, con.transaction():
        await con.execute("LOCK TABLE usuarios IN EXCLUSIVE MODE")
        if await (await con.execute("SELECT 1 FROM usuarios LIMIT 1")).fetchone():
            raise Recusa("O primeiro acesso já foi feito. Entre com seu nome e senha.", 403)
        u = await (await con.execute("INSERT INTO usuarios (nome, senha, admin) VALUES (%s, %s, true) RETURNING id, nome, admin",
                                     (nome, cifra(senha)))).fetchone()
    return await abrir_sessao(u)


async def api_sair(req: Request):
    await sql("DELETE FROM sessoes WHERE token=%s", (resumo_token(req.cookies.get(COOKIE, "")),))
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE)
    return r


async def anotar_equipe(u: dict, acao: str, alvo) -> None:
    await sql("INSERT INTO eventos (usuario_id, acao, detalhe) VALUES (%s, %s, %s)", (u["id"], "equipe: " + acao, Jsonb({"usuario": int(alvo)})))


async def api_equipe(req: Request):
    u = await usuario(req)
    if not u["admin"]:
        raise Recusa("Só o administrador mexe na equipe.", 403)
    if req.method == "POST":
        d = await corpo(req)
        if d.get("id"):
            if int(d["id"]) == u["id"]:
                raise Recusa("Você não pode mudar o próprio acesso.")
            if d.get("senha"):
                _, senha = nome_senha({"nome": "conta", "senha": d["senha"]})
                x = await sql("UPDATE usuarios SET senha=%s WHERE id=%s RETURNING nome", (cifra(senha), int(d["id"])), um=True)
                await sql("DELETE FROM sessoes WHERE usuario_id=%s", (int(d["id"]),))
                for k in [k for k in falhas if k.startswith(((x or {}).get("nome") or "").lower() + "|")]:
                    falhas.pop(k)
                await anotar_equipe(u, "senha trocada", d["id"])
                log(f"equipe: senha do usuário {int(d['id'])} trocada, por {u['id']}")
            elif "admin" in d:
                await sql("UPDATE usuarios SET admin=%s WHERE id=%s", (d["admin"] is True, int(d["id"])))
                await anotar_equipe(u, "virou administrador" if d["admin"] is True else "deixou de ser administrador", d["id"])
                log(f"equipe: usuário {int(d['id'])} administrador={d['admin'] is True}, por {u['id']}")
            else:
                await sql("UPDATE usuarios SET ativo=%s WHERE id=%s", (bool(d.get("ativo")), int(d["id"])))
                await anotar_equipe(u, "acesso ligado" if d.get("ativo") else "acesso desligado", d["id"])
        else:
            nome, senha = nome_senha(d)
            r = await sql("INSERT INTO usuarios (nome, senha) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING id",
                          (nome, cifra(senha)), um=True)
            if not r:
                raise Recusa("Já existe alguém com esse nome.")
            await anotar_equipe(u, "pessoa criada", r["id"])
    return saida({"eu": u["id"], "responsaveis": await sql("SELECT fase, usuario_id FROM responsaveis"), "equipe": await sql("SELECT id, nome, admin, ativo FROM usuarios ORDER BY ativo DESC, nome")})


# ---------- devoluções ----------

VENCIDA = "(d.prazo < now() OR (d.prazo IS NULL AND d.etapa='chegou' AND d.canal_em < now() - interval '10 days'))"
PARADA = "(d.movimento_em < now() - interval '5 days' OR (d.previsao IS NULL AND d.postada_em < now() - interval '15 days'))"
ATRASADA = f"(d.postada_em IS NOT NULL AND coalesce(d.previsao < now() OR {PARADA}, false))"
# o app começou nesse dia: pacote entregue antes pode ter passado pela bancada sem bipe
INICIO_APP = "timestamptz '2026-12-27 00:00-03'"
# Onsite: a Amazon dá 7 dias depois da chegada para registrar no T-REX. Vale a data corrigida à mão,
# depois o dia em que o pacote sem aviso foi bipado e, por fim, o dia da conferência
CHEGADA = ("coalesce(d.chegou_em, (CASE WHEN d.manual THEN d.criada_em END AT TIME ZONE 'America/Sao_Paulo')::date, "
           "(c.recebida_em AT TIME ZONE 'America/Sao_Paulo')::date)")
REGISTRAR_ATE = f"(CASE WHEN d.canal='{ONSITE}' AND c.registrada_em IS NULL THEN {CHEGADA} + 7 END)"
HOJE = "(now() AT TIME ZONE 'America/Sao_Paulo')::date"
DIA_LIMITE = "(({}) + 1)::timestamp AT TIME ZONE 'America/Sao_Paulo' - interval '1 second'"
# avaria no transporte ou erro do cliente, sem ninguém ter anotado ainda o que foi feito
CONTESTAR = "(d.causa IN ('transporte', 'comprador') AND r.devolucao_id IS NULL)"
# o prazo de quem ainda tem algo a fazer: responder ou conferir, contestar, pedir compensação e registrar no T-REX
AGIR_ATE = (f"least(CASE WHEN c.devolucao_id IS NULL AND d.confirmada_em IS NULL AND d.etapa IN ('responder', 'chegou') THEN d.prazo END, "
            f"CASE WHEN r.devolucao_id IS NULL AND d.compensar_ate > now() THEN d.compensar_ate END, "
            f"CASE WHEN {CONTESTAR} THEN d.prazo END, {DIA_LIMITE.format(REGISTRAR_ATE)})")
FIM_DO_DIA = DIA_LIMITE.format(HOJE)
# Nicolas, 29/12/2026: entra no estoque só o produto perfeito, com a nota autorizada, sem erro e sem contestação. Fora disso, não pode entrar.
# Vale para o que foi conferido depois da decisão e para a nota que o app criou: a do botão "devolver" do Olist já dá entrada sozinha.
ESTOQUE_ABERTO = ("coalesce(c.estado = 'perfeito' AND c.destino = 'venda' AND c.recebida_em >= timestamptz '2026-12-29 13:50-03' "
                  "AND (en.devolucao_id IS NULL OR en.estado NOT IN ('lancada', 'mao')) AND nd.situacao IN ('6', '7') "
                  "AND EXISTS (SELECT 1 FROM emissoes e WHERE e.devolucao_id=d.id AND e.nota_id IS NOT NULL), false)")
SEM_IMPEDIMENTO = "(d.causa IN ('desistiu', 'anuncio') AND c.faltando = '[]' AND coalesce(r.contestacao, 'nao') = 'nao')"
# Em que ponto a devolução está. É sempre calculado dos fatos: ela só encerra com produto, nota e dinheiro resolvidos.
NOTA_FALTA = "(d.nota->>'id' IS NOT NULL AND (nd.numero IS NULL OR nd.situacao IN ('1', '5')))"
FASE = (f"CASE WHEN c.devolucao_id IS NOT NULL THEN CASE WHEN {REGISTRAR_ATE} IS NOT NULL THEN 'conferir' WHEN c.estado <> 'vazio' AND {NOTA_FALTA} OR {ESTOQUE_ABERTO} THEN 'nota' "
        "WHEN r.devolucao_id IS NULL OR r.contestacao = 'aberta' OR d.pago_por = 'confirmar' THEN 'dinheiro' ELSE 'encerrado' END "
        "WHEN d.etapa IN ('responder', 'analise') THEN 'aberto' WHEN d.etapa = 'caminho' THEN 'caminho' "
        f"WHEN d.etapa = 'chegou' AND d.confirmada_em IS NULL THEN 'conferir' WHEN d.etapa = 'chegou' AND {NOTA_FALTA} THEN 'nota' "
        "WHEN r.devolucao_id IS NULL AND d.compensar_ate > now() OR d.etapa = 'chegou' AND d.pago_por = 'confirmar' OR r.contestacao = 'aberta' THEN 'dinheiro' "
        "WHEN d.etapa = 'chegou' THEN 'encerrado' "
        # o produto não passa pela bancada: vai para o armazém do canal, não volta, ou só o reembolso apareceu
        "WHEN d.etapa = 'reembolsada' THEN CASE WHEN r.devolucao_id IS NOT NULL THEN 'encerrado' WHEN d.reembolso_em < now() - interval '30 days' THEN 'dinheiro' ELSE 'caminho' END "
        "WHEN d.caso = 'aberto' THEN 'aberto' WHEN d.pago_por = 'confirmar' THEN 'dinheiro' ELSE 'encerrado' END")
FASES = ("aberto", "caminho", "conferir", "nota", "dinheiro", "encerrado")
FILTROS = {
    "conferir": f"c.devolucao_id IS NULL AND d.confirmada_em IS NULL AND d.etapa='chegou' AND NOT coalesce({VENCIDA}, false)",
    "responder": "c.devolucao_id IS NULL AND d.etapa='responder' AND d.prazo > now()",
    "analise": "c.devolucao_id IS NULL AND d.etapa='analise'",
    "caminho": "c.devolucao_id IS NULL AND d.etapa='caminho'",
    "atrasadas": f"c.devolucao_id IS NULL AND d.etapa='caminho' AND {ATRASADA}",
    "vence_hoje": f"{AGIR_ATE} >= now() AND {AGIR_ATE} <= {FIM_DO_DIA}",
    "vence_3": f"{AGIR_ATE} > {FIM_DO_DIA} AND {AGIR_ATE} <= {FIM_DO_DIA} + interval '3 days'",
    "vence_7": f"{AGIR_ATE} > {FIM_DO_DIA} + interval '3 days' AND {AGIR_ATE} <= {FIM_DO_DIA} + interval '7 days'",
    "vencidas": f"((c.devolucao_id IS NULL AND d.confirmada_em IS NULL AND d.etapa='chegou' AND coalesce({VENCIDA}, false)) OR coalesce({AGIR_ATE} < now(), false))",
    "chegaram_hoje": f"(c.recebida_em AT TIME ZONE 'America/Sao_Paulo')::date = {HOJE}",
    "problema_mes": f"c.estado <> 'perfeito' AND c.recebida_em >= date_trunc('month', now() AT TIME ZONE 'America/Sao_Paulo') AT TIME ZONE 'America/Sao_Paulo'",
    "compensar": "d.compensar_ate > now() AND r.devolucao_id IS NULL",
    "reclamacoes": "d.tipo='reclamacao' AND d.caso='aberto'",
    "registrar": f"{REGISTRAR_ATE} IS NOT NULL",
    "registrar_perto": f"{REGISTRAR_ATE} BETWEEN {HOJE} AND {HOJE} + 2",
    "registrar_vencido": f"{REGISTRAR_ATE} < {HOJE}",
    "nota": "c.estado <> 'vazio' AND d.nota->>'id' IS NOT NULL AND (nd.numero IS NULL OR nd.situacao IN ('1', '5'))",
    # chegou de volta na Pliar, com ou sem bipe, e a venda ainda não tem nota de devolução autorizada
    "sem_nota": "d.tipo <> 'reclamacao' AND (d.etapa='chegou' OR c.devolucao_id IS NOT NULL) AND coalesce(c.estado, '') <> 'vazio' AND (nd.numero IS NULL OR nd.situacao IN ('1', '5'))",
    # reembolso pago há mais de 30 dias, sem pacote bipado e sem ninguém ter anotado o que foi feito
    "sem_pacote": "c.devolucao_id IS NULL AND r.devolucao_id IS NULL AND d.etapa='reembolsada' AND d.reembolso_em < now() - interval '30 days'",
    "contestar": CONTESTAR,
    "contestando": "r.contestacao = 'aberta'",
    "contestando_parada": "r.contestacao = 'aberta' AND r.alterado_em < now() - interval '7 days'",
    "erros": CULPA_PLIAR,
    "resultado": f"c.devolucao_id IS NOT NULL AND r.devolucao_id IS NULL AND NOT {CONTESTAR}",
    "conferidas": "c.devolucao_id IS NOT NULL",
    # o prazo da Shopee corre mesmo com o pacote na estrada: vencido, ela aceita a devolução e não admite contestação
    "sem_chegar": "c.devolucao_id IS NULL AND d.etapa='caminho' AND d.prazo BETWEEN now() AND now() + interval '3 days'",
    "estoque": f"{ESTOQUE_ABERTO} AND (NOT {SEM_IMPEDIMENTO} OR en.devolucao_id IS NOT NULL)",
    **{f"fase_{x}": f"({FASE}) = '{x}'" for x in FASES},
    "todas": "true",
}
JUNCAO = "FROM devolucoes d LEFT JOIN conferencias c ON c.devolucao_id=d.id LEFT JOIN usuarios u ON u.id=c.usuario_id"
# nota de devolução da venda; a cancelada não conta e, se houver mais de uma, vale a última
NOTA_DEVOLUCAO = ("LEFT JOIN LATERAL (SELECT n.numero, n.situacao, n.emitida_em, n.valor FROM notas_devolucao n WHERE n.situacao <> '3' AND "
                  "((n.pedido <> '' AND (n.pedido = d.pedido OR n.pedido = ANY(d.codigos))) OR (n.venda_chave <> '' AND n.venda_chave = d.nota->>'chave')) "
                  "ORDER BY n.id DESC LIMIT 1) nd ON true")
JUNCAO_TUDO = f"{JUNCAO} LEFT JOIN resultados r ON r.devolucao_id=d.id LEFT JOIN entradas en ON en.devolucao_id=d.id {NOTA_DEVOLUCAO}"
ORDEM = {"sem_pacote": "d.valor DESC", "sem_chegar": "d.prazo", "fase_encerrado": "d.criada_em DESC", "conferidas": "c.recebida_em DESC", "nota": "c.recebida_em DESC", "resultado": "c.recebida_em DESC", "registrar": f"{REGISTRAR_ATE}, d.id",
         "contestando": "r.alterado_em", "erros": "coalesce(c.recebida_em, d.criada_em) DESC", "vencidas": "d.prazo DESC NULLS LAST", "vence_hoje": AGIR_ATE, "vence_3": AGIR_ATE, "vence_7": AGIR_ATE, "chegaram_hoje": "c.recebida_em DESC", "problema_mes": "c.recebida_em DESC", "todas": "d.criada_em DESC NULLS LAST"}
COLUNAS = (f"d.movimento = '{canais.SEM_RESPOSTA}' AS sem_resposta, "
           "d.id, d.canal, d.pedido, d.rastreio, d.grupo_motivo, d.motivo, d.texto_comprador, d.etapa, d.valor, d.prazo, "
           "d.afeta_reputacao, d.criada_em, d.itens, d.manual, d.tipo, d.caso, d.decisao, d.decidida_em, d.reembolso, d.reembolso_em, d.pago_por, d.compensado, d.compensar_ate, c.estado, c.recebida_em, u.nome AS conferida_por, "
           f"{REGISTRAR_ATE} AS registrar_ate, d.comprado->0->>'imagem' AS foto")


def saida(d, codigo: int = 200) -> Response:
    def conv(v):
        if isinstance(v, datetime.date):
            return v.isoformat()
        return str(v) if isinstance(v, uuid.UUID) else float(v)
    return Response(json.dumps(d, default=conv, ensure_ascii=False), codigo, media_type="application/json")


async def api_lista(req: Request):
    u = await usuario(req)
    p = req.query_params
    filtro = p.get("filtro", "conferir")
    if filtro not in FILTROS:
        raise Recusa("Filtro inválido.")
    busca, args = condicao_busca(p.get("q", ""))
    por_canal = await sql(f"SELECT d.canal, count(*) AS n {JUNCAO_TUDO} WHERE {FILTROS[filtro]}{busca} GROUP BY 1 ORDER BY 2 DESC, 1", args)
    if p.get("canal"):
        busca += " AND d.canal = %s"
        args.append(p["canal"])
    return saida({"usuario": {"nome": u["nome"], "admin": u["admin"]}, "contagem": await contar(busca, args), "por_canal": por_canal, "canais": await ligacoes(),
                  "devolucoes": await sql(f"SELECT {COLUNAS} {JUNCAO_TUDO} WHERE {FILTROS[filtro]}{busca} "
                                          f"ORDER BY {ORDEM.get(filtro, 'd.prazo ASC NULLS LAST, d.criada_em')} LIMIT 300", args)})


def condicao_busca(texto: str) -> tuple[str, list]:
    """Busca por palavras em pedido, código, produto e observação, sem depender de acento."""
    sem, args = "", []
    for palavra in texto.split()[:6]:
        sem += (" AND translate(lower(concat_ws(' ', d.pedido, array_to_string(d.codigos, ' '), d.itens::text, d.nota->>'pecas', c.observacao)), "
                f"'{ACENTOS[0]}', '{ACENTOS[1]}') LIKE %s")
        palavra = palavra[:60].lower().translate(str.maketrans(*ACENTOS))
        args.append("%" + re.sub(r"([\\%_])", r"\\\1", palavra) + "%")
    return sem, args


async def contar(extra: str = "", args=()) -> dict:
    return await sql("SELECT " + ", ".join(f"count(*) FILTER (WHERE {w}) AS {k}" for k, w in FILTROS.items()) + f" {JUNCAO_TUDO} WHERE true{extra}", args, um=True)


async def ligacoes() -> list[dict]:
    sinc = await sql("SELECT canal, ultimo_ok, erro FROM sincronizacao")
    por = {s["canal"]: s for s in sinc}
    limite = datetime.datetime.now(UTC) - datetime.timedelta(hours=3)
    return [{"canal": c.nome, "ligado": c.configurado, "ultimo_ok": por.get(c.nome, {}).get("ultimo_ok"),
                "parado": bool(por.get(c.nome, {}).get("ultimo_ok") and por[c.nome]["ultimo_ok"] < limite),
                "erro": por.get(c.nome, {}).get("erro")} for c in (canais.shopee, canais.ml, canais.amazon, canais.tiktok, canais.shein, canais.olist)]


SITUACOES_PERDIDA = {"conferir": "Falta conferir", "cobrar": "Cobrar do Mercado Livre", "pago": "Paga", "sem": "Sem direito"}
# sem marca de ninguém: se o comprador não foi reembolsado ou o Mercado Livre cobriu, a venda parece paga
SITUACAO_PERDIDA = "CASE WHEN p.situacao <> '' THEN p.situacao WHEN p.coberta OR p.reembolso = 0 THEN 'pago' ELSE 'conferir' END"


async def donos() -> dict[str, str]:
    """Quem cuida de cada etapa. Quem perdeu o acesso deixa a etapa sem responsável."""
    return {x["fase"]: x["nome"] for x in await sql("SELECT p.fase, u.nome FROM responsaveis p JOIN usuarios u ON u.id=p.usuario_id WHERE u.ativo")}


async def api_responsaveis(req: Request):
    u = await usuario(req)
    if not u["admin"]:
        raise Recusa("Só o administrador define os responsáveis.", 403)
    b = await corpo(req)
    if b.get("fase") not in FASES or b["fase"] == "encerrado":
        raise Recusa("Etapa inválida.")
    if b.get("usuario"):
        if not await sql("SELECT 1 FROM usuarios WHERE id=%s AND ativo", (int(b["usuario"]),), um=True):
            raise Recusa("Esta pessoa não tem acesso ativo.")
        await sql("INSERT INTO responsaveis VALUES (%s, %s) ON CONFLICT (fase) DO UPDATE SET usuario_id=EXCLUDED.usuario_id", (b["fase"], int(b["usuario"])))
    else:
        await sql("DELETE FROM responsaveis WHERE fase=%s", (b["fase"],))
    await sql("INSERT INTO eventos (usuario_id, acao, detalhe) VALUES (%s, 'equipe: responsável pela etapa', %s)", (u["id"], Jsonb({"fase": b["fase"], "usuario": b.get("usuario") or None})))
    return saida({"responsaveis": await sql("SELECT fase, usuario_id FROM responsaveis")})


AVISO = [("vence_hoje", "com prazo que acaba hoje"), ("vence_3", "com prazo nos próximos 3 dias"), ("responder", "para responder no canal"), ("contestar", "para contestar"), ("contestando_parada", "contestadas há mais de 7 dias sem resposta"),
         ("compensar", "para pedir compensação"), ("registrar_perto", "do Onsite para registrar no T-REX em até 2 dias"), ("conferir", "entregues e sem conferência"), ("estoque", "com o estoque para resolver"), ("sem_pacote", "reembolsadas há mais de 30 dias sem pacote")]


async def aviso_do_dia() -> str:
    """Resumo dos prazos em texto, pronto para colar no WhatsApp. Sem dado de comprador."""
    k = await contar()
    linhas = [f"*Devoluções PLIAR, {datetime.datetime.now(BRT):%d/%m}*"]
    linhas += [f"- {k[f]} {texto}" for f, texto in AVISO if k[f]] or ["Nenhum prazo aberto e nada esperando."]
    urgentes = await sql(f"SELECT d.canal, d.pedido, {AGIR_ATE} AS ate {JUNCAO_TUDO} WHERE {FILTROS['vence_hoje']} OR {FILTROS['vence_3']} ORDER BY 3 LIMIT 15")
    if urgentes:
        linhas += ["", "*Prazos mais próximos*"] + [f"- {x['ate'].astimezone(BRT):%d/%m %H:%M}: {x['canal']}, pedido {x['pedido'] or 'não identificado'}" for x in urgentes]
    quem = await donos()
    if quem:
        nomes = {"aberto": "Responder", "caminho": "A caminho", "conferir": "Conferir", "nota": "Nota e estoque", "dinheiro": "Dinheiro"}
        linhas += ["", "*Responsáveis*"] + [f"- {nome}: {quem.get(f, 'sem responsável')} ({k['fase_' + f]})" for f, nome in nomes.items()]
    parados = [c["canal"] for c in await ligacoes() if c["parado"] or c["erro"]]
    if parados:
        linhas += ["", f"Atenção: leitura com problema em {', '.join(parados)}. Pode faltar prazo nesta lista."]
    return "\n".join(linhas)


# e-mail do aviso: só liga com as três variáveis no Railway. Quem recebe é escolha do Nicolas.
RESEND_API_KEY, AVISO_DE = os.environ.get("RESEND_API_KEY", ""), os.environ.get("AVISO_DE", "")
AVISO_PARA = [x.strip() for x in os.environ.get("AVISO_PARA", "").split(",") if x.strip()]
AVISO_HORA = int(os.environ.get("AVISO_HORA", "8"))
AVISO_ENVIADO = "aviso do dia por e-mail"


async def enviar_aviso(agora: datetime.datetime) -> bool:
    """Um e-mail por dia, a partir da hora marcada. A falha é tentada de novo no próximo ciclo."""
    antes = await lido_ate(AVISO_ENVIADO)
    if agora.hour < AVISO_HORA or antes and antes.astimezone(BRT).date() >= agora.date():
        return False
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Idempotency-Key": f"devolucoes-{agora:%Y-%m-%d}"},
                         json={"from": AVISO_DE, "to": AVISO_PARA, "subject": f"Devoluções PLIAR: prazos de {agora:%d/%m}", "text": (await aviso_do_dia()).replace("*", "")})
    if r.status_code >= 300:
        log("aviso por e-mail recusado:", r.status_code)
        return False
    await marcar_lido(AVISO_ENVIADO, agora)
    log("aviso por e-mail enviado")
    return True


async def ciclo_aviso() -> None:
    if not (RESEND_API_KEY and AVISO_DE and AVISO_PARA):
        log("aviso por e-mail desligado: faltam variáveis")
        return
    while True:
        await asyncio.sleep(600)
        try:
            await enviar_aviso(datetime.datetime.now(BRT))
        except Exception as e:  # noqa: BLE001
            log("falha no aviso por e-mail:", type(e).__name__)


async def api_aviso(req: Request):
    await usuario(req)
    return saida({"texto": await aviso_do_dia()})


async def api_alerta(req: Request):
    """Faixa do topo, em todas as telas: o que vence hoje."""
    await usuario(req)
    return saida(await sql(f"SELECT count(*) AS n, coalesce(array_agg(DISTINCT d.canal), '{{}}') AS canais {JUNCAO_TUDO} WHERE {FILTROS['vence_hoje']}", um=True))


def foto_da_linha(x: dict) -> str | None:
    return next((i["imagem"] for i in [*(x["comprado"] or []), *x["itens"]] if i.get("imagem")), None)


async def api_painel(req: Request):
    """Tela de entrada: prazos, situação do dia, o que fazer agora e números do período. Vale para todos os canais ou para um só."""
    u = await usuario(req)
    p = req.query_params
    dias = {"7": 7, "30": 30, "60": 60}.get(p.get("dias"), 30)
    so, um_canal = ("", []) if not p.get("canal") else (" AND d.canal = %s", [p["canal"]])
    periodo = "d.criada_em > now() - %s * interval '1 day' AND d.situacao_canal NOT IN ('CANCELLED', 'cancelled')"
    onde, args = f"WHERE {periodo}{so}", [dias, *um_canal]
    f = FILTROS
    erros = await erros_nossos(f" AND coalesce(c.recebida_em, d.criada_em) > now() - %s * interval '1 day'{so}", args)
    return saida({
        "erros": {"n": len(erros), "total": round(sum(x["custo_erro"]["total"] for x in erros), 2), "incompletas": sum(bool(x["custo_erro"]["falta"]) for x in erros)},
        "usuario": {"nome": u["nome"], "admin": u["admin"]}, "responsaveis": await donos(), "dias": dias, "contagem": await contar(so, um_canal), "canais": await ligacoes(),
        "numeros": await sql("SELECT count(*) AS total, coalesce(sum(d.valor), 0) AS valor, count(c.devolucao_id) AS conferidas, count(*) FILTER (WHERE c.destino = 'venda') AS para_venda, "
                             "count(*) FILTER (WHERE c.estado <> 'perfeito') AS com_problema, coalesce(sum(r.recuperado), 0) AS recuperado "
                             f"{JUNCAO_TUDO} {onde}", args, um=True),
        "extra": await sql(f"SELECT min(coalesce(d.entregue_em, d.canal_em)) FILTER (WHERE {f['sem_nota']}) AS sem_nota_desde, "
                           f"coalesce(sum(d.valor) FILTER (WHERE {f['sem_nota']}), 0) AS sem_nota_valor, coalesce(sum(d.valor) FILTER (WHERE {f['problema_mes']}), 0) AS problema_valor, "
                           f"count(*) FILTER (WHERE c.devolucao_id IS NULL AND NOT d.manual AND d.etapa='chegou' AND coalesce(d.entregue_em, d.canal_em) >= {INICIO_APP}) AS sem_bipe "
                           f"{JUNCAO_TUDO} WHERE true{so}", um_canal, um=True),
        "perdidas": await sql(f"SELECT count(*) AS n, coalesce(sum(p.valor), 0) AS valor FROM perdidas p WHERE {SITUACAO_PERDIDA} IN ('conferir', 'cobrar')", um=True)
        if p.get("canal") in (None, "", "Mercado Livre") else {"n": 0, "valor": 0},
        "hoje": [{"id": x["id"], "hora": x["recebida_em"], "canal": x["canal"], "produto": _itens(x["itens"]), "foto": foto_da_linha(x),
                  "nota_venda": (x["nota"] or {}).get("numero"), "nota_devolucao": x["nd_numero"], "estado": x["estado"], "falta": pendencias(x)}
                 for x in await linhas_relatorio(f"WHERE {f['chegaram_hoje']}{so}", um_canal, "c.recebida_em DESC", "LIMIT 10")],
        "por_canal": await sql(f"SELECT d.canal, count(*) FILTER (WHERE {periodo}) AS total, coalesce(sum(d.valor) FILTER (WHERE {periodo}), 0) AS valor, "
                               f"count(*) FILTER (WHERE {f['responder']}) AS responder, count(*) FILTER (WHERE {f['conferir']}) AS conferir, "
                               f"count(*) FILTER (WHERE {f['caminho']}) AS caminho {JUNCAO_TUDO} GROUP BY 1 ORDER BY 2 DESC, 1", (dias, dias)),
        "motivos": await sql(f"SELECT d.motivo AS nome, count(*) AS total {JUNCAO} {onde} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 6", args),
        "produtos": await sql(f"SELECT coalesce(d.itens->0->>'nome', 'Sem produto') AS nome, count(*) AS total {JUNCAO} {onde} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 6", args),
    })


async def api_perdidas(req: Request):
    """Vendas do Mercado Livre perdidas, roubadas ou danificadas no transporte, para conferir se o valor foi pago. Só anota: nada vai ao canal."""
    u = await usuario(req)
    if req.method == "POST":
        b = await corpo(req)
        if b.get("situacao") not in SITUACOES_PERDIDA:
            raise Recusa("Situação inválida.")
        r = await sql("UPDATE perdidas SET situacao=%s, usuario_id=%s, marcada_em=now() WHERE pedido=%s RETURNING pedido", (b["situacao"], u["id"], str(b.get("pedido") or "")), um=True)
        if not r:
            raise Recusa("Venda não encontrada.", 404)
        await sql("INSERT INTO eventos (usuario_id, acao, detalhe) VALUES (%s, 'perdida', %s)", (u["id"], Jsonb({"pedido": r["pedido"], "situacao": b["situacao"]})))
    linhas = await sql(f"SELECT p.pedido, p.tipo, p.vendida_em, p.nome, p.quantidade, p.imagem, p.valor, p.reembolso, p.coberta, p.marcada_em, u.nome AS por, {SITUACAO_PERDIDA} AS situacao "
                       "FROM perdidas p LEFT JOIN usuarios u ON u.id=p.usuario_id ORDER BY p.vendida_em DESC")
    return saida({"situacoes": SITUACOES_PERDIDA, "tipos": canais.PERDAS, "dias": DIAS_PERDIDAS, "lida_em": await lido_ate("perdidas no transporte"), "perdidas": linhas})


# Devolvidas e vendidas pelo mesmo código de anúncio. A Amazon não lista a devolução do Onsite, então nela conta o reembolso;
# no envio próprio, só o reembolso que veio com devolução, porque o resto costuma ser cancelamento.
TAXA = """
WITH volta AS (
  SELECT d.canal, coalesce(nullif(trim(i->>'sku'), ''), i->>'nome') AS sku, i->>'nome' AS nome, (i->>'quantidade')::numeric::int AS n, d.motivo, d.id::text AS dev, i->>'imagem' AS imagem
  FROM devolucoes d, jsonb_array_elements(d.itens) i
  WHERE d.canal IN ('Shopee', 'Mercado Livre') AND d.tipo <> 'reclamacao' AND d.situacao_canal NOT IN ('CANCELLED', 'cancelled') AND (d.criada_em AT TIME ZONE 'America/Sao_Paulo')::date >= %(inicio)s
  UNION ALL
  SELECT 'Amazon', i.key, NULL, i.value::int, (SELECT d.motivo FROM devolucoes d WHERE d.pedido=a.pedido AND d.canal=a.canal AND d.motivo NOT LIKE 'Motivo não%%' LIMIT 1), a.pedido, NULL
  FROM reembolsos_amazon_canal a, jsonb_each_text(a.itens) i
  WHERE (a.em AT TIME ZONE 'America/Sao_Paulo')::date >= %(inicio)s AND (a.canal <> 'Amazon envio próprio' OR EXISTS (SELECT 1 FROM devolucoes d WHERE d.pedido=a.pedido AND d.canal=a.canal AND d.tipo='devolucao'))
), v AS (
  SELECT lower(sku) AS k, max(sku) AS sku, max(nome) AS nome, sum(unidades) AS vendidas FROM vendas WHERE dia >= %(inicio)s AND (%(canal)s = '' OR canal = %(canal)s) GROUP BY 1
), t AS (
  SELECT lower(sku) AS k, max(sku) AS sku, max(nome) AS nome, max(imagem) AS imagem, sum(n) AS devolvidas, count(DISTINCT dev) AS casos,
    mode() WITHIN GROUP (ORDER BY nullif(motivo, '')) AS motivo, string_agg(DISTINCT canal, ', ' ORDER BY canal) AS canais
  FROM volta WHERE n > 0 AND (%(canal)s = '' OR canal = %(canal)s) GROUP BY 1
)
SELECT t.sku, coalesce(t.nome, v.nome, t.sku) AS nome, t.imagem, t.devolvidas, t.casos, t.motivo, t.canais, coalesce(v.vendidas, 0) AS vendidas,
  CASE WHEN v.vendidas > 0 THEN round(100.0 * t.devolvidas / v.vendidas, 1) END AS taxa
FROM t LEFT JOIN v USING (k)
"""
CANAIS_TAXA = ("Shopee", "Mercado Livre", "Amazon")


async def api_taxa(req: Request):
    """Taxa de devolução por produto: de cada 100 unidades vendidas no período, quantas voltaram."""
    await usuario(req)
    canal = req.query_params.get("canal", "")
    if canal and canal not in CANAIS_TAXA:
        raise Recusa("Canal inválido.")
    ate = datetime.datetime.now(BRT).date()
    p = {"inicio": ate - datetime.timedelta(days=DIAS_VENDAS), "canal": canal}
    por_canal = await sql("SELECT canal, sum(unidades) AS vendidas FROM vendas WHERE dia >= %s GROUP BY 1", (p["inicio"],))
    lidos = {x["canal"]: x["vendidas"] for x in por_canal}
    linhas = await sql(TAXA + " ORDER BY t.devolvidas DESC, taxa DESC NULLS LAST, nome", p)
    return saida({"dias": DIAS_VENDAS, "canais": [{"canal": c, "vendidas": lidos.get(c, 0)} for c in CANAIS_TAXA],
                  "vendidas": lidos.get(canal, 0) if canal else sum(lidos.values()), "devolvidas": sum(x["devolvidas"] for x in linhas), "produtos": linhas})


def codigos_lidos(texto: str) -> list[str]:
    """Códigos possíveis numa leitura: o texto puro ou os campos do QR (o do Mercado Livre é JSON)."""
    texto = texto.strip()[:2000]
    achados = [texto]
    try:
        j = json.loads(texto)
        if isinstance(j, dict):
            achados += [str(v) for v in j.values() if isinstance(v, (str, int))]
    except ValueError:
        achados += re.findall(r"[A-Za-z0-9-]{8,}", texto)
    # pedido da Amazon digitado ou lido sem os traços
    achados += [f"{m[:3]}-{m[3:10]}-{m[10:]}" for m in re.findall(r"(?<!\d)70[0-9]\d{14}(?!\d)", texto)]
    return [a for a in dict.fromkeys(a.strip().upper().lstrip("#") for a in achados) if len(a) >= 6][:30]


async def api_buscar(req: Request):
    u = await usuario(req)
    texto = str((await corpo(req)).get("codigo") or "")
    cods = codigos_lidos(texto)
    if not cods:
        raise Recusa("Código curto demais. Digite o número do pedido inteiro.")
    achou = await procurar(cods)
    if achou.get("avulsa"):
        await guardar_leitura(u, achou["avulsa"]["codigo"])
    return saida(achou)


async def pedidos_do_rastreio(cods: list[str]) -> list[str]:
    """Pedido de um pacote que não foi entregue: o código da etiqueta é o do envio da venda, não o de uma devolução."""
    r = await sql("SELECT pedido FROM insucessos WHERE rastreio = ANY(%s) AND rastreio <> ''", (cods,))
    achados = [x["pedido"] for x in r]
    if not achados and canais.ml.configurado:
        for envio in [c for c in cods if re.fullmatch(r"4\d{10}", c)][:2]:
            e = await canais.talvez(canais.ml_get(f"/shipments/{envio}"))
            pedido = str((e or {}).get("order_id") or "")
            if pedido:
                v = await canais.talvez(canais.venda_ml(pedido))
                achados += [x for x in (pedido, (v or {}).get("carrinho")) if x]
    return achados


async def guardar_leitura(u: dict, codigo: str) -> None:
    """Código que não levou a nada: fica na tela Receber, e aparece sozinho quando o canal trouxer a devolução."""
    if re.fullmatch(r"(?=.*\d)[A-Z0-9-]{8,40}", codigo):
        await sql("INSERT INTO leituras (codigo, usuario_id) VALUES (%s, %s) ON CONFLICT (codigo) DO UPDATE SET em=now(), resolvida=false, usuario_id=EXCLUDED.usuario_id",
                  (codigo, u["id"]))


async def api_leituras(req: Request):
    await usuario(req)
    if req.method == "POST":
        await sql("UPDATE leituras SET resolvida=true WHERE codigo=%s", (str((await corpo(req)).get("codigo") or ""),))
    r = await sql("SELECT l.codigo, l.em, u.nome AS por, a.id, a.conferida, i.pedido FROM leituras l JOIN usuarios u ON u.id=l.usuario_id "
                  "LEFT JOIN insucessos i ON i.rastreio=l.codigo LEFT JOIN LATERAL (SELECT d.id, c.devolucao_id IS NOT NULL AS conferida FROM devolucoes d "
                  "LEFT JOIN conferencias c ON c.devolucao_id=d.id WHERE d.codigos @> ARRAY[l.codigo] OR d.pedido IN (l.codigo, i.pedido) ORDER BY d.manual DESC, d.criada_em DESC LIMIT 1) a ON true "
                  "WHERE NOT l.resolvida AND l.em > now() - interval '45 days' ORDER BY l.em DESC LIMIT 50")
    return saida({"leituras": [x for x in r if not x["conferida"]]})


async def procurar(cods: list[str]) -> dict:
    r = await sql(f"SELECT {COLUNAS} {JUNCAO} WHERE d.codigos && %s OR d.pedido = ANY(%s) ORDER BY d.criada_em DESC LIMIT 10", (cods, cods))
    if r:
        return {"devolucoes": r}
    pedidos = await pedidos_do_rastreio(cods)
    if pedidos:
        r = await sql(f"SELECT {COLUNAS} {JUNCAO} WHERE d.codigos && %s OR d.pedido = ANY(%s) ORDER BY d.criada_em DESC LIMIT 10", (pedidos, pedidos))
        if r:
            return {"devolucoes": r}
    # Não veio dos canais: tenta achar a venda no Olist pelo número do pedido (vale para qualquer canal).
    if not canais.olist.configurado:
        return {"devolucoes": [], "aviso": "Não achei nas devoluções lidas, e a busca de vendas no Olist ainda não está ligada."}
    amazon = [c for c in cods if re.fullmatch(r"70\d-\d{7}-\d{7}", c)]
    avulsa = {"codigo": (amazon or cods)[0][:200], "canais": CANAIS_AVULSOS}
    for cod in (pedidos or amazon or [c for c in cods if re.fullmatch(r"[A-Z0-9-]{8,40}", c)])[:3]:
        try:
            nota = await canais.nota_de_venda(cod)
        except CanalErro as e:
            log("busca olist", e)
            return {"devolucoes": [], "avulsa": avulsa, "aviso": "O Olist não respondeu agora. Tente de novo em instantes."}
        if nota:
            return {"devolucoes": [], "venda": {"pedido": cod, "canal": nota["canal"] or "Outro", "numero": nota["numero"],
                                                      "data": nota["data"], "valor": nota["valor"], "pecas": nota["pecas"], "nao_entregue": bool(pedidos)}}
    return {"devolucoes": [], "avulsa": avulsa, "aviso": "Não achei esse código nas devoluções nem nas vendas. Confira o número do pedido."}


MAX_ETIQUETA = 20 * 1024 * 1024
vez_da_leitura = asyncio.Semaphore(1)  # a leitura do texto usa bastante memória: uma por vez
PARECIDOS = str.maketrans("OQDILSBZG", "000115826")


def aplanar(texto: str) -> str:
    """Só letras e números, juntando os que a leitura de texto costuma trocar (O e 0, I e 1)."""
    return re.sub(r"[^A-Z0-9]", "", texto.upper()).translate(PARECIDOS)


def pedidos_no_texto(linhas: list[str]) -> list[str]:
    """Números com cara de pedido no texto impresso da etiqueta: Amazon, Shopee, Mercado Livre e TikTok."""
    achados = []
    for linha in linhas:
        t = re.sub(r"\s+", "", linha.upper())
        achados += [f"{a}-{b}-{c}" for a, b, c in re.findall(r"(?<!\d)(70\d)-?(\d{7})-?(\d{7})(?!\d)", t)]
        achados += [s for s in re.findall(r"(?<!\d)2\d[01]\d[0-3]\d[0-9A-Z]{8}(?![0-9A-Z])", t) if re.search(r"[A-Z]", s)]
        achados += re.findall(r"(?<!\d)(?:2000\d{12}|5\d{17})(?!\d)", t)
    return list(dict.fromkeys(achados))


async def ler_etiqueta(foto: bytes) -> dict:
    async with vez_da_leitura:
        p = await asyncio.create_subprocess_exec(sys.executable, str(BASE / "leitura.py"), stdin=asyncio.subprocess.PIPE,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            fora, erro = await asyncio.wait_for(p.communicate(foto), 45)
        except TimeoutError:
            raise Recusa("A leitura demorou demais. Tente uma foto mais de perto.", 504) from None
        finally:
            if p.returncode is None:
                p.kill()
                await p.wait()
    try:
        r = json.loads(fora)
    except ValueError:
        log("leitura da etiqueta falhou", p.returncode, erro.decode(errors="replace")[-300:])
        raise Recusa("Não consegui ler a foto agora. Digite o número do pedido.", 502) from None
    if r.get("erro"):
        raise Recusa("Envie uma foto (JPG ou PNG) da etiqueta.")
    return r


async def conferir_leitura():
    """Ao subir, lê o logo: o log mostra na hora se a leitura de foto funciona no servidor."""
    t0 = time.time()
    try:
        r = await ler_etiqueta((BASE / "static" / "logo.png").read_bytes())
        log(f"leitura de foto pronta: {r['linhas']} em {time.time() - t0:.1f}s")
    except Exception as e:  # noqa: BLE001
        log("leitura de foto com falha", type(e).__name__, str(e)[:200])


async def api_etiqueta(req: Request):
    """Lê a foto da etiqueta e procura a devolução. A foto e o texto lido, que têm dados do comprador, não são guardados."""
    u = await usuario(req)
    if not req.headers.get("x-devolucoes"):
        raise Recusa("Formato inválido.")
    foto = b""
    async for bloco in req.stream():
        foto += bloco
        if len(foto) > MAX_ETIQUETA:
            raise Recusa("Foto grande demais.", 413)
    r = await ler_etiqueta(foto)
    texto = "|".join(aplanar(x) for x in [*r["codigos"], *r["linhas"]])
    chaves = list(dict.fromkeys(re.findall(r"(?<!\d)\d{44}(?!\d)", "|".join(re.sub(r"[\s.]", "", x) for x in [*r["codigos"], *r["linhas"]]))))
    # primeiro o que já conhecemos: compara a etiqueta com os códigos de todas as devoluções
    achadas, lidos = {}, []
    for d in await sql("SELECT id, codigos, pedido, nota->>'chave' AS chave FROM devolucoes"):
        for c in dict.fromkeys([*d["codigos"], d["pedido"]]):
            if len(c) >= 9 and aplanar(c) in texto:
                achadas[d["id"]] = True
                lidos.append(c)
        if d["chave"] and d["chave"] in chaves:
            achadas[d["id"]] = True
    pedidos = pedidos_no_texto(r["linhas"])
    codigos = list(dict.fromkeys(c for x in r["codigos"] if len(x) <= 400 for c in codigos_lidos(x) if len(c) <= 60))
    mostrar = list(dict.fromkeys([*lidos, *pedidos, *codigos]))[:6]
    if achadas:
        return saida({"lidos": mostrar, "devolucoes": await sql(f"SELECT {COLUNAS} {JUNCAO} WHERE d.id = ANY(%s) ORDER BY d.criada_em DESC LIMIT 10", (list(achadas),))})
    for chave in chaves[:2]:
        pedido = await canais.talvez(canais.pedido_da_chave(chave)) if canais.olist.configurado else None
        if pedido:
            pedidos.insert(0, pedido)
            mostrar.insert(0, pedido)
    if not pedidos and not codigos:
        return saida({"lidos": [], "devolucoes": [], "aviso": "Não achei código nem pedido nesta foto. Chegue mais perto, com a etiqueta esticada e sem reflexo."})
    achou = await procurar(list(dict.fromkeys([*pedidos, *codigos])))
    if achou.get("avulsa"):
        await guardar_leitura(u, achou["avulsa"]["codigo"])
    return saida({"lidos": list(dict.fromkeys(mostrar)), **achou})


async def api_chegadas(req: Request):
    """Acompanhamento do que está voltando, na ordem do que precisa de atenção."""
    await usuario(req)
    p = req.query_params
    onde, args = "c.devolucao_id IS NULL AND NOT d.manual", []
    if p.get("canal"):
        onde += " AND d.canal=%s"
        args.append(p["canal"])
    linhas = await sql(f"SELECT {COLUNAS}, d.postar_ate, d.postada_em, d.previsao, d.entregue_em, d.movimento_em, d.movimento, "
                       f"coalesce({PARADA}, false) AS parada, CASE WHEN d.etapa='chegou' AND coalesce(d.entregue_em, d.canal_em) >= {INICIO_APP} THEN 'entregues' "
                       f"WHEN d.etapa='chegou' THEN 'antigas' WHEN d.postada_em IS NULL THEN 'postar' WHEN {ATRASADA} THEN 'atrasadas' ELSE 'caminho' END AS grupo "
                       f"{JUNCAO} WHERE {onde} AND d.etapa IN ('caminho', 'chegou') "
                       "ORDER BY CASE WHEN d.etapa='chegou' THEN coalesce(d.entregue_em, d.canal_em) END DESC, d.previsao NULLS LAST, d.criada_em", args)
    grupos = {g: [x for x in linhas if x["grupo"] == g] for g in ("entregues", "atrasadas", "caminho", "postar", "antigas")}
    armazem = await sql("SELECT count(*) AS n FROM devolucoes WHERE etapa='armazem' AND criada_em > now() - interval '30 days'", um=True)
    return saida({"grupos": grupos, "armazem": armazem["n"], "canais": await ligacoes(),
                  "por_canal": await sql("SELECT d.canal, count(*) AS n FROM devolucoes d LEFT JOIN conferencias c ON c.devolucao_id=d.id "
                                         "WHERE c.devolucao_id IS NULL AND NOT d.manual AND d.etapa IN ('caminho', 'chegou') GROUP BY 1 ORDER BY 2 DESC, 1")})


async def api_nova(req: Request):
    """Registra devolução que não veio dos canais, a partir da venda no Olist."""
    u = await usuario(req)
    b = await corpo(req)
    if b.get("codigo"):
        return await nova_avulsa(u, b)
    pedido = str(b.get("pedido") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9-]{6,40}", pedido):
        raise Recusa("Número de pedido inválido.")
    try:
        nota = await canais.nota_de_venda(pedido)
    except CanalErro:
        raise Recusa("O Olist não respondeu agora. Tente de novo em instantes.", 502) from None
    if not nota:
        raise Recusa("Não achei essa venda no Olist.", 404)
    # SAFE-T: 7 dias corridos a partir da entrega, então conta do recebimento
    r = await sql("INSERT INTO devolucoes (canal, chave, pedido, codigos, motivo, etapa, valor, prazo, criada_em, canal_em, itens, nota, manual) "
                  "VALUES (%s, %s, %s, %s, 'Motivo não veio do canal', 'chegou', %s, CASE WHEN %s THEN now() + interval '7 days' END, now(), now(), %s, %s, true) "
                  "ON CONFLICT (canal, chave) DO UPDATE SET sincronizada_em=now() RETURNING id",
                  (nota["canal"] or "Outro", f"pedido-{pedido}", pedido, [pedido], nota["valor"], nota["canal"] == AMAZON_PROPRIO,
                   Jsonb([{"nome": p["nome"], "sku": p["codigo"], "quantidade": p["quantidade"], "imagem": None} for p in nota["pecas"]]),
                   Jsonb(nota)), um=True)
    await evento(r["id"], u, "criada à mão")
    return saida({"id": r["id"]})


async def nova_avulsa(u: dict, b: dict) -> Response:
    """Pacote que ninguém reconheceu: guarda o código lido e as fotos para identificar depois."""
    cod, canal = str(b["codigo"]).strip().upper()[:200], b.get("canal")
    if len(cod) < 6 or canal not in CANAIS_AVULSOS:
        raise Recusa("Escolha o canal do pacote.")
    r = await sql("INSERT INTO devolucoes (canal, chave, pedido, codigos, motivo, etapa, prazo, criada_em, canal_em, manual) "
                  "VALUES (%s, %s, %s, %s, 'Pacote sem pedido identificado', 'chegou', CASE WHEN %s THEN now() + interval '7 days' END, now(), now(), true) "
                  "ON CONFLICT (canal, chave) DO UPDATE SET sincronizada_em=now() RETURNING id",
                  (canal, f"avulsa-{cod}", cod if re.fullmatch(r"70\d-\d{7}-\d{7}", cod) else "", codigos_lidos(cod), canal == AMAZON_PROPRIO), um=True)
    await evento(r["id"], u, "criada sem pedido", {"codigo": cod})
    return saida({"id": r["id"]})


async def evento(dev: int, u: dict, acao: str, detalhe=None):
    await sql("INSERT INTO eventos (devolucao_id, usuario_id, acao, detalhe) VALUES (%s, %s, %s, %s)", (dev, u["id"], acao, Jsonb(detalhe)))


async def achar(req: Request) -> dict:
    d = await sql("SELECT * FROM devolucoes WHERE id=%s", (req.path_params["id"],), um=True)
    if not d:
        raise Recusa("Devolução não encontrada.", 404)
    return d


def sugestao(d: dict, c: dict | None, ate: datetime.date | None = None) -> dict | None:
    """Próximo passo conforme o estado marcado (tabela do estudo)."""
    if not c:
        return None
    e = c["estado"]
    if d["canal"] == ONSITE:
        if c["registrada_em"]:
            return {"tipo": "aceitar", "texto": "Registrada no T-REX."}
        limite = f"A Amazon dá 7 dias a partir da chegada: até {ate:%d/%m}. "
        if e == "perfeito":
            return {"tipo": "registrar", "texto": "Registre agora no T-REX, da Amazon, e devolva o produto ao estoque Onsite. " + limite.strip()}
        return {"tipo": "registrar", "texto": f"Registre agora no T-REX com o estado real ({ESTADOS[e].lower()}). " + limite +
                                             "As fotos ficam guardadas aqui para pedir o reembolso ao Suporte ao Vendedor da Amazon."}
    culpa = CULPA_DE.get(c["causa"])
    if culpa == "pliar":
        return {"tipo": "aceitar", "texto": "Erro nosso: aceite a devolução e não conteste. O custo está na conta dos nossos erros."}
    if d["canal"] == AMAZON_PROPRIO and culpa in ("transporte", "cliente") or d["canal"] == AMAZON_PROPRIO and e in ("incompleto", "avariado", "trocado", "vazio"):
        return {"tipo": "contestar", "texto": "Se a Amazon já debitou o pedido, abra um SAFE-T com as fotos. São 7 dias corridos a partir da entrega ou do aviso de reembolso, o que vier primeiro."}
    if culpa == "transporte":
        return {"tipo": "contestar", "texto": "Avaria no transporte: conteste no site do canal com as fotos do pacote e do produto."}
    if culpa == "cliente" and e != "perfeito":
        return {"tipo": "contestar", "texto": "Erro do cliente: conteste no site do canal com as fotos e o vídeo da conferência."}
    if culpa == "cliente":
        return {"tipo": "contestar", "texto": "O motivo alegado pelo cliente não apareceu na conferência. Conteste no site do canal com as fotos."}
    if e == "errado":
        return {"tipo": "aceitar", "texto": "Falha nossa: aceite a devolução. A causa fica registrada para corrigir a separação."}
    if e in ("incompleto", "avariado", "trocado", "vazio"):
        return {"tipo": "contestar", "texto": "Conteste no canal com as fotos e o vídeo, se o problema não saiu daqui."}
    if d["grupo_motivo"] in ("avariado", "defeito", "faltando", "errado"):
        return {"tipo": "contestar", "texto": "O comprador alegou um problema que não apareceu na conferência. Conteste com as fotos."}
    if d["afeta_reputacao"]:
        return {"tipo": "contestar", "texto": "Produto perfeito, mas a reputação foi afetada. Peça ao Mercado Livre para retirar o impacto."}
    return {"tipo": "aceitar", "texto": "Nada a contestar."}


async def completar_comprado(d: dict) -> None:
    """Foto e variação do que foi vendido, lidas uma vez só. Se o canal demorar, a tela abre sem elas."""
    if d["comprado"] is not None or not d["pedido"]:
        return
    try:
        itens = await asyncio.wait_for(canais.comprado(d["canal"], d["pedido"]), 8)
    except (CanalErro, TimeoutError, KeyError):
        return
    # num pedido com vários produtos, mostra primeiro os que estão voltando
    voltam = {(i.get("sku") or "").lower() for i in d["itens"]}
    d["comprado"] = [i for i in itens if i["sku"].lower() in voltam] or itens
    await sql("UPDATE devolucoes SET comprado=%s WHERE id=%s", (Jsonb(d["comprado"]), d["id"]))


async def api_detalhe(req: Request):
    await usuario(req)
    d = await achar(req)
    await completar_comprado(d)
    if d["nota"] is None and d["pedido"] and canais.olist.configurado:
        nota = await canais.talvez(canais.nota_de_venda(d["pedido"], d["canal"] if d["canal"].startswith("Amazon") else ""))
        if nota:
            await sql("UPDATE devolucoes SET nota=%s WHERE id=%s", (Jsonb(nota), d["id"]))
            d["nota"] = nota
    c = await sql("SELECT c.*, u.nome AS conferida_por FROM conferencias c JOIN usuarios u ON u.id=c.usuario_id WHERE devolucao_id=%s", (d["id"],), um=True)
    m = await sql("SELECT id, mime FROM midias WHERE devolucao_id=%s ORDER BY criada_em", (d["id"],))
    res = await sql("SELECT r.contestacao, r.feito, r.recuperado, r.alterado_em, u.nome AS por FROM resultados r JOIN usuarios u ON u.id=r.usuario_id WHERE devolucao_id=%s", (d["id"],), um=True)
    nd = await sql(f"SELECT nd.* FROM devolucoes d {NOTA_DEVOLUCAO} WHERE d.id=%s AND nd.numero IS NOT NULL", (d["id"],), um=True)
    if nd:
        nd["situacao"] = canais.SITUACAO_NOTA.get(nd["situacao"], nd["situacao"])
    d.pop("codigos")
    registro = await registro_onsite(d) if d["canal"] == ONSITE else None
    em = await sql("SELECT estado, detalhe FROM emissoes WHERE devolucao_id=%s", (d["id"],), um=True)
    custo = custo_do_erro({**d, "destino": (c or {}).get("destino"), "recuperado": (res or {}).get("recuperado")}, await ler_custos()) if CULPA_DE.get(d["causa"]) == "pliar" else None
    fase = await sql(f"SELECT {FASE} AS fase, {ESTOQUE_ABERTO} AS estoque_aberto, en.estado, en.detalhe, en.em {JUNCAO_TUDO} WHERE d.id=%s", (d["id"],), um=True)
    impede = impede_estoque(d, c, res)
    estoque = {k: fase[k] for k in ("estado", "detalhe", "em")} | {
        "aberto": fase["estoque_aberto"], "impede": impede, "esperando": bool(not await lido_ate(PRIMEIRA_ENTRADA) and await sql("SELECT 1 FROM entradas WHERE estado='lancada' LIMIT 1", um=True))}
    return saida({"responsavel": (await donos()).get(fase["fase"]), "fechada": await travada(d) if c else "", "fase": fase["fase"], "estoque": estoque, "custo_erro": custo, "emissao": em, "devolucao": d, "conferencia": c, "midias": m, "sugestao": sugestao(d, c, registro and registro["ate"]), "registro": registro, "resultado": res, "nota_devolucao": nd,
                  "opcoes": {"contestacoes": CONTESTACOES, "estados": ESTADOS, "causas": CAUSAS, "culpas": CULPAS, "destinos": DESTINOS,
                               "lacres": LACRES, "embalagens": EMBALAGENS}})


async def registro_onsite(d: dict) -> dict:
    """Prazo e dados que o T-REX, da Amazon, pede para registrar a devolução do Onsite."""
    await completar_anuncios(d)
    x = await sql(f"SELECT {CHEGADA} AS chegou, {REGISTRAR_ATE} AS ate, {HOJE} AS hoje {JUNCAO} WHERE d.id=%s", (d["id"],), um=True)
    return {**x, "anuncios": d.pop("anuncios") or [], "rma": rma_onsite(d)}


async def completar_anuncios(d: dict):
    """Busca na Amazon, uma vez só, os ASINs do pedido."""
    if d["anuncios"] is None and canais.AMAZON_PEDIDO.fullmatch(d["pedido"] or "") and canais.amazon.configurado:
        d["anuncios"] = await canais.talvez(canais.anuncios_do_pedido(d["pedido"]))
        if d["anuncios"]:
            await sql("UPDATE devolucoes SET anuncios=%s WHERE id=%s", (Jsonb(d["anuncios"]), d["id"]))


def rma_onsite(d: dict) -> str:
    return d["rastreio"] or (d["chave"].removeprefix("avulsa-") if not d["pedido"] else "")


async def api_chegada(req: Request):
    """Corrige o dia em que o pacote do Onsite chegou, quando ele só foi bipado depois."""
    u = await usuario(req)
    d = await achar(req)
    if d["canal"] != ONSITE:
        raise Recusa("Só as devoluções do FBA Onsite usam a data de chegada.")
    hoje = datetime.datetime.now(BRT).date()
    try:
        dia = datetime.date.fromisoformat(str((await corpo(req)).get("dia")))
    except ValueError:
        raise Recusa("Data inválida.") from None
    if not hoje - datetime.timedelta(days=90) <= dia <= hoje:
        raise Recusa("A chegada precisa ser de hoje ou dos últimos 90 dias.")
    await sql("UPDATE devolucoes SET chegou_em=%s WHERE id=%s", (dia, d["id"]))
    await evento(d["id"], u, "data de chegada corrigida", {"dia": dia.isoformat()})
    return await api_detalhe(req)


async def travada(d: dict) -> str:
    """Com nota criada ou estoque lançado, mudar a conferência deixa o app diferente do Olist: só o administrador muda."""
    x = await sql("SELECT EXISTS (SELECT 1 FROM entradas WHERE devolucao_id=%s AND estado IN ('lancada', 'mao', 'incerta', 'andamento')) AS estoque, "
                  "EXISTS (SELECT 1 FROM emissoes WHERE devolucao_id=%s AND (nota_id IS NOT NULL OR estado IN ('andamento', 'incerta'))) AS nota", (d["id"], d["id"]), um=True)
    return "o estoque já foi lançado" if x["estoque"] else "a nota de devolução já foi criada" if x["nota"] else ""


async def api_conferir(req: Request):
    u = await usuario(req)
    d, b = await achar(req), await corpo(req)
    if not u["admin"] and await sql("SELECT 1 FROM conferencias WHERE devolucao_id=%s", (d["id"],), um=True) and (motivo := await travada(d)):
        raise Recusa(f"Esta conferência está fechada: {motivo}. Peça a um administrador para mudar.", 403)
    estado, causa, destino = b.get("estado"), b.get("causa"), b.get("destino")
    if estado not in ESTADOS:
        raise Recusa("Marque o estado do produto.")
    if causa not in CAUSAS or destino not in DESTINOS:
        raise Recusa("Marque a causa e o destino.")
    if estado != "perfeito" and not await sql("SELECT 1 FROM midias WHERE devolucao_id=%s LIMIT 1", (d["id"],), um=True):
        raise Recusa("Tire pelo menos uma foto do problema antes de concluir.")
    faltando = [{"codigo": str(f.get("codigo") or "")[:60], "nome": str(f.get("nome") or "")[:200],
                 "quantidade": max(0, min(999, int(float(f.get("quantidade") or 0))))}
                for f in (b.get("faltando") or [])[:50] if isinstance(f, dict)]
    obs = str(b.get("observacao") or "").strip()[:2000]
    lacre, embalagem = b.get("lacre") or "", b.get("embalagem") or ""
    if lacre not in ("", *LACRES) or embalagem not in ("", *EMBALAGENS):
        raise Recusa("Lacre ou embalagem inválidos.")
    await sql("INSERT INTO conferencias (devolucao_id, usuario_id, estado, causa, destino, faltando, observacao, lacre, embalagem) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
              "ON CONFLICT (devolucao_id) DO UPDATE SET estado=EXCLUDED.estado, causa=EXCLUDED.causa, destino=EXCLUDED.destino, "
              "faltando=EXCLUDED.faltando, observacao=EXCLUDED.observacao, lacre=EXCLUDED.lacre, embalagem=EXCLUDED.embalagem, alterada_em=now()",
              (d["id"], u["id"], estado, causa, destino, Jsonb(faltando), obs, lacre, embalagem))
    await marcar_causa(d, causa)
    await evento(d["id"], u, "conferida", {"lacre": lacre, "embalagem": embalagem, "estado": estado, "causa": causa, "destino": destino, "faltando": faltando, "observacao": obs})
    return await api_detalhe(req)


async def marcar_causa(d: dict, causa: str) -> None:
    """Guarda de quem foi o erro. Se foi da Pliar, já busca o que o canal cobrou e o custo do produto."""
    await sql("UPDATE devolucoes SET causa=%s WHERE id=%s", (causa, d["id"]))
    if CULPA_DE.get(causa) != "pliar":
        return
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(buscar_custos(d), 8)


async def buscar_custos(d: dict) -> None:
    if d["custo_em"] is None or d["custo_em"] < datetime.datetime.now(UTC) - datetime.timedelta(days=1):
        with contextlib.suppress(CanalErro):
            valor = await canais.custo_no_canal(d["canal"], d["pedido"], d["chave"])
            await sql("UPDATE devolucoes SET custo_canal=%s, custo_em=now() WHERE id=%s", (valor, d["id"]))
    for i in d["itens"]:
        if i.get("sku") and not await sql("SELECT 1 FROM custos WHERE produto=%s", (produto_do_custo(i),), um=True):
            valor = await canais.talvez(canais.custo_no_olist(i["sku"]))
            if valor:
                await sql("INSERT INTO custos (produto, custo, origem) VALUES (%s, %s, 'Olist') ON CONFLICT DO NOTHING", (produto_do_custo(i), valor))


async def ler_custos_dos_erros() -> None:
    """O débito do canal pode entrar dias depois: relê uma vez por dia, por dois meses."""
    for d in await sql(f"SELECT d.* FROM devolucoes d WHERE {CULPA_PLIAR} AND (d.custo_em IS NULL OR (d.custo_em < now() - interval '1 day' AND d.criada_em > now() - interval '60 days')) LIMIT 60"):
        await buscar_custos(d)
    sem = [x for x in await sql(PRODUTOS_CUSTO) if x["custo"] is None]
    log(f"custos: {len(sem)} produtos sem custo; os que mais voltam:", ", ".join(f"{x['sku'] or x['nome'][:40]} ({x['devolvidas']})" for x in sem[:12]))


def produto_do_custo(i: dict) -> str:
    return (i.get("sku") or i["nome"]).strip().lower()


async def ler_custos() -> dict[str, float]:
    return {x["produto"]: float(x["custo"]) for x in await sql("SELECT produto, custo FROM custos")}


def custo_do_erro(x: dict, custos: dict[str, float]) -> dict:
    """Quanto um erro nosso custou: frete e taxas do canal, mais o custo do produto que não volta à venda, menos o recuperado.

    O reembolso fica de fora: é a venda desfeita. O que o app não sabe vai em "falta" e não entra na soma."""
    falta, itens, produto = [], [], 0.0
    if x["custo_canal"] is None:
        falta.append("frete e taxas não informados pelo canal")
    for i in x["itens"]:
        k = produto_do_custo(i)
        n = (x["perdidos"] or {}).get(k)
        if n is None:
            n = {"venda": 0, "descarte": int(i["quantidade"]), "nada": int(i["quantidade"])}.get(x["destino"])
        itens.append({"produto": k, "nome": i["nome"], "quantidade": int(i["quantidade"]), "perdidas": n, "custo": custos.get(k)})
        if n and k in custos:
            produto += n * custos[k]
    if any(i["perdidas"] is None for i in itens) or not itens:
        falta.append("unidades perdidas não informadas")
    if any(i["perdidas"] and i["custo"] is None for i in itens):
        falta.append("custo do produto não informado")
    canal, recuperado = float(x["custo_canal"] or 0), float(x["compensado"] if x["recuperado"] is None else x["recuperado"])
    # None = não informado; só vale zero quando se sabe que nada se perdeu
    sem_custo = not itens or any(i["perdidas"] is None or (i["perdidas"] and i["custo"] is None) for i in itens)
    return {"canal": None if x["custo_canal"] is None else canal, "itens": itens, "produto": None if sem_custo and not produto else round(produto, 2), "recuperado": recuperado,
            "total": round(max(0.0, canal + produto - recuperado), 2), "falta": falta}


async def erros_nossos(onde: str, args) -> list[dict]:
    """Devoluções marcadas como erro da Pliar, com o custo de cada uma."""
    linhas, pedidos = await linhas_relatorio(f"WHERE {CULPA_PLIAR}{onde}", args, "coalesce(c.recebida_em, d.criada_em) DESC"), set()
    for x in linhas:
        # o extrato é do pedido: com duas devoluções do mesmo pedido, a cobrança conta uma vez só
        if x["canal"] == "Shopee" and x["pedido"] and x["custo_canal"] is not None:
            if x["pedido"] in pedidos:
                x["custo_erro"] = custo_do_erro({**x, "custo_canal": 0}, {i["produto"]: i["custo"] for i in x["custo_erro"]["itens"] if i["custo"] is not None})
            pedidos.add(x["pedido"])
    return linhas


# um produto por linha: o código vale para todos os canais. Primeiro os que travam a conta de um erro nosso, depois os que mais voltam
PRODUTOS_CUSTO = f"""
WITH p AS (
  SELECT lower(trim(coalesce(nullif(i->>'sku', ''), i->>'nome'))) AS produto, max(i->>'sku') AS sku, max(i->>'nome') AS nome, max(i->>'imagem') AS imagem,
    sum((i->>'quantidade')::numeric)::int AS devolvidas, count(*) FILTER (WHERE {CULPA_PLIAR}) AS erros
  FROM devolucoes d, jsonb_array_elements(d.itens) i WHERE d.situacao_canal NOT IN ('CANCELLED', 'cancelled') GROUP BY 1)
SELECT p.*, k.custo, k.origem, k.em, u.nome AS por FROM p LEFT JOIN custos k ON k.produto=p.produto LEFT JOIN usuarios u ON u.id=k.usuario_id
ORDER BY (k.custo IS NOT NULL), (p.erros > 0) DESC, p.devolvidas DESC, p.nome"""


async def guardar_custo(produto: str, valor: float, origem: str, u: dict) -> None:
    await sql("INSERT INTO custos (produto, custo, origem, usuario_id) VALUES (%s, %s, %s, %s) ON CONFLICT (produto) DO UPDATE SET custo=EXCLUDED.custo, "
              "origem=EXCLUDED.origem, usuario_id=EXCLUDED.usuario_id, em=now() WHERE custos.custo <> EXCLUDED.custo", (produto, valor, origem, u["id"]))


async def api_custos(req: Request):
    """Custo de compra de cada produto. O Olist está quase todo zerado, então a equipe digita uma vez por produto."""
    u = await usuario(req)
    if req.method == "POST":
        b = await corpo(req)
        produto = str(b.get("produto") or "").strip().lower()[:300]
        if not produto:
            raise Recusa("Produto inválido.")
        if str(b.get("custo") or "").strip():
            await guardar_custo(produto, ler_valor(str(b["custo"])), "Digitado", u)
        else:
            await sql("DELETE FROM custos WHERE produto=%s", (produto,))
    return saida({"produtos": await sql(PRODUTOS_CUSTO)})


async def api_erros(req: Request):
    """Relatório dos nossos erros: quanto custaram, por tipo de erro e por devolução."""
    await usuario(req)
    p = req.query_params
    dias = {"7": 7, "30": 30, "60": 60}.get(p.get("dias"), 30)
    linhas = await erros_nossos(" AND coalesce(c.recebida_em, d.criada_em) > now() - %s * interval '1 day'", [dias])
    tipos: dict[str, dict] = {}
    for x in linhas:
        t = tipos.setdefault(x["causa"], {"nome": CAUSAS[x["causa"]], "total": 0, "valor": 0.0})
        t["total"] += 1
        t["valor"] += x["custo_erro"]["total"]
    soma = {k: round(sum(x["custo_erro"][k] or 0 for x in linhas), 2) for k in ("canal", "produto", "recuperado", "total")}
    return saida({"dias": dias, **soma, "reembolso": round(sum(float(x["reembolso"]) for x in linhas), 2), "incompletas": sum(bool(x["custo_erro"]["falta"]) for x in linhas),
                  "tipos": sorted(tipos.values(), key=lambda t: -t["valor"]),
                  "erros": [{"id": x["id"], "canal": x["canal"], "pedido": x["pedido"], "produto": _itens(x["itens"]), "causa": CAUSAS[x["causa"]],
                             "foto": foto_da_linha(x),
                             "cobrado": x["custo_erro"]["canal"], "perda": x["custo_erro"]["produto"], "recuperado": x["custo_erro"]["recuperado"],
                             "total": x["custo_erro"]["total"], "falta": x["custo_erro"]["falta"]} for x in linhas]})


async def api_culpa(req: Request):
    """De quem foi o erro, para casos sem conferência, e o custo do produto perdido por erro nosso. Só anota: nada vai ao canal."""
    u = await usuario(req)
    d, b = await achar(req), await corpo(req)
    if "causa" in b:
        if b["causa"] not in CAUSAS:
            raise Recusa("Marque de quem foi o erro.")
        if not u["admin"] and b["causa"] != d["causa"] and (motivo := await travada(d)):
            raise Recusa(f"Esta conferência está fechada: {motivo}. Peça a um administrador para mudar.", 403)
        await marcar_causa(d, b["causa"])
        await sql("UPDATE conferencias SET causa=%s, alterada_em=now() WHERE devolucao_id=%s", (b["causa"], d["id"]))
    perdidos, novos = dict(d["perdidos"] or {}), {}
    for i in d["itens"]:
        k = produto_do_custo(i)
        x = next((x for x in b.get("itens") or [] if isinstance(x, dict) and x.get("produto") == k), None)
        if not x:
            continue
        if str(x.get("perdidas") or "0").isdigit() and x.get("perdidas") not in (None, ""):
            perdidos[k] = min(int(i["quantidade"]), int(x["perdidas"]))
        if str(x.get("custo") or "").strip():
            novos[k] = ler_valor(str(x["custo"]))
    for k, valor in novos.items():
        await guardar_custo(k, valor, "Digitado", u)
    if perdidos:
        await sql("UPDATE devolucoes SET perdidos=%s WHERE id=%s", (Jsonb(perdidos), d["id"]))
    await evento(d["id"], u, "de quem foi o erro", {"causa": b.get("causa") or d["causa"], "perdidos": perdidos, "custos": novos})
    return await api_detalhe(req)


async def api_registrar(req: Request):
    """Marca, só aqui no app, que a devolução já foi registrada no portal da Amazon."""
    u = await usuario(req)
    d, feito = await achar(req), bool((await corpo(req)).get("feito"))
    if d["canal"] != ONSITE:
        raise Recusa("Só as devoluções do FBA Onsite passam pelo T-REX.")
    r = await sql("UPDATE conferencias SET registrada_em=CASE WHEN %s THEN now() END WHERE devolucao_id=%s RETURNING devolucao_id", (feito, d["id"]), um=True)
    if not r:
        raise Recusa("Conclua a conferência antes.")
    await evento(d["id"], u, "registrada no T-REX" if feito else "registro no T-REX desfeito")
    return await api_detalhe(req)


def ler_valor(texto: str) -> float:
    """Lê 29,90, 29.90, 1.234,56 e 1.234 como a pessoa escreveria no Brasil."""
    t = texto.replace("R$", "").strip()
    if "," in t or re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,5}(\.\d{1,2})?", t):
        raise Recusa("Valor inválido. Escreva como 29,90.")
    return float(t)


async def api_resultado(req: Request):
    """O que foi feito com a devolução e se deu certo. Só registra: nada é enviado ao canal."""
    u = await usuario(req)
    d, b = await achar(req), await corpo(req)
    if b.get("contestacao") not in CONTESTACOES:
        raise Recusa("Marque se houve contestação.")
    recuperado = ler_valor(str(b.get("recuperado") or "0"))
    feito = str(b.get("feito") or "").strip()[:2000]
    await sql("INSERT INTO resultados (devolucao_id, usuario_id, contestacao, feito, recuperado) VALUES (%s,%s,%s,%s,%s) "
              "ON CONFLICT (devolucao_id) DO UPDATE SET usuario_id=EXCLUDED.usuario_id, contestacao=EXCLUDED.contestacao, "
              "feito=EXCLUDED.feito, recuperado=EXCLUDED.recuperado, alterado_em=now()", (d["id"], u["id"], b["contestacao"], feito, recuperado))
    motivo = str(b.get("motivo") or "").strip()[:200]
    if d["manual"] and motivo:
        await sql("UPDATE devolucoes SET motivo=%s WHERE id=%s", (motivo, d["id"]))
    await evento(d["id"], u, "resultado", {"contestacao": b["contestacao"], "feito": feito, "recuperado": recuperado})
    return await api_detalhe(req)


async def nota_possivel(d: dict) -> dict:
    """A nota só existe depois da conferência e com venda no Olist. Devolve a conferência."""
    c = await sql("SELECT estado, faltando FROM conferencias WHERE devolucao_id=%s", (d["id"],), um=True)
    if not c and d["confirmada_em"]:  # entrega antiga, confirmada em lote: volta tudo o que o canal devolveu
        c = {"estado": "", "faltando": []}
    if not c:
        raise Recusa("Conclua a conferência antes.")
    if c["estado"] == "vazio":
        raise Recusa("O pacote veio vazio: nenhuma mercadoria voltou, então não há o que lançar na nota de devolução.")
    if not (d["nota"] or {}).get("id"):
        raise Recusa("A nota de venda deste pedido não está no Olist. No FBA Classic, quem emite é a Amazon.")
    return c


def avisos_da_conferencia(r: dict, c: dict) -> dict:
    data = str(r["venda"]["data"] or "")[:10]
    if data and datetime.date.fromisoformat(data) < tres_meses_atras():
        r["impede"].append("A venda tem mais de 3 meses.")
    if c["estado"] in ("trocado", "errado"):
        r["avisos"].append("O produto que chegou não é o vendido, ou veio usado. Confira se esta nota deve mesmo ser emitida.")
    return r


async def chave_do_olist() -> str:
    """Vazio quando a chave que cria notas é aceita e é da mesma empresa das notas de venda; senão, o problema."""
    if not canais.OLIST_V2_TOKEN:
        return "Falta cadastrar a chave do Olist no Railway."
    try:
        r = await canais.conferir_chave_v2()
    except CanalErro:
        return "O Olist não respondeu agora. Tente de novo em instantes."
    if not r["aceita"]:
        log("chave v2 do Olist recusada:", r["motivo"], "|", canais.formato_da_chave())
        return "O Olist recusou a chave cadastrada no Railway."
    # o CNPJ de quem vende vai dentro da chave de cada nota de venda
    nosso = await sql("SELECT substr(nota->>'chave', 7, 14) AS cnpj, count(*) FROM devolucoes WHERE length(nota->>'chave')=44 GROUP BY 1 ORDER BY 2 DESC LIMIT 1", um=True)
    mesma = bool(nosso) and nosso["cnpj"] == r["cnpj"]
    log(f"chave v2 do Olist aceita: mesma empresa das vendas={mesma if nosso else 'sem nota para comparar'}")
    if nosso and not mesma:
        return "A chave do Olist cadastrada no Railway é de outra empresa."
    return ""


async def conferir_chave():
    with contextlib.suppress(Exception):
        log("formato da chave v2:", canais.formato_da_chave())
        for espera in (20, 60, 0):
            r = await chave_do_olist()
            log("chave v2 do Olist:", r or "pronta")
            if "não respondeu" not in r or not espera:
                return
            await asyncio.sleep(espera)


# espera nota: voltou para a Pliar, segundo o canal ou a conferência, e nenhuma nota de devolução foi criada
SEM_NENHUMA_NOTA = f"{FILTROS['sem_nota']} AND nd.numero IS NULL"


def tres_meses_atras() -> datetime.date:
    """Prazo que Nicolas deu em 29/12/2026: a nota de devolução só sai até 3 meses depois da venda."""
    hoje = datetime.datetime.now(BRT).date()
    ano, mes = (hoje.year, hoje.month - 3) if hoje.month > 3 else (hoje.year - 1, hoje.month + 9)
    return hoje.replace(year=ano, month=mes, day=min(hoje.day, calendar.monthrange(ano, mes)[1]))


async def preparar_nota(d: dict) -> dict:
    """Monta a nota de devolução para conferência e diz o que impede ou pede atenção. Não cria nada no Olist."""
    ml = await canais.talvez(canais.venda_ml(d["pedido"])) if d["canal"] == "Mercado Livre" and d["pedido"] else None
    if not (d["nota"] or {}).get("id"):
        d["nota"] = await canais.nota_de_venda(d["pedido"], d["canal"] if d["canal"].startswith("Amazon") else "") if d["pedido"] else None
        if ml and not (d["nota"] or {}).get("id") and ml["carrinho"]:
            d["nota"] = await canais.nota_de_venda(ml["carrinho"]) or d["nota"]
        if d["nota"]:
            await sql("UPDATE devolucoes SET nota=%s WHERE id=%s", (Jsonb(d["nota"]), d["id"]))
    if ml and ml["full"] and not (d["nota"] or {}).get("id"):
        return {"total": 0, "itens": [], "avisos": [], "impede": ["A venda saiu do Full e a nota dela não está no Olist."]}
    if not (d["nota"] or {}).get("id"):
        return {"total": 0, "itens": [], "avisos": [], "impede": ["A nota de venda deste pedido não está no Olist."]}
    r = canais.montar_devolucao(await canais.olist_sem_pressa(f"/notas/{d['nota']['id']}"), d["faltando"] or [])
    avisos_da_conferencia(r, d)
    if d["estado"]:
        return r
    if d["canal"] == "Mercado Livre" and (not ml or ml["pedidos"] > 1):
        r["avisos"].append("A venda foi num carrinho com mais de um pedido, e a nota de venda cobre todos. Confira o que voltou."
                           if ml else "O Mercado Livre não respondeu se a venda foi num carrinho. Confira se a nota é só deste pedido.")
    if not float(d["reembolso"]):
        r["avisos"].append("O canal não registrou reembolso ao comprador.")
    # sem conferência ninguém contou as peças: só segue direto se o canal diz que voltou o pedido inteiro
    vendidas = await canais.talvez(canais.comprado(d["canal"], d["pedido"]))
    if not vendidas:
        r["avisos"].append("O canal não disse quantas unidades foram vendidas. Confira se voltou o pedido inteiro.")
    elif sum(i["quantidade"] for i in vendidas) != sum(i["quantidade"] for i in d["itens"]):
        r["avisos"].append("Voltou só parte do pedido. Confira o pacote e marque as peças que faltam.")
    if await sql("SELECT 1 FROM devolucoes WHERE canal=%s AND pedido=%s AND id<>%s AND tipo<>'reclamacao' AND situacao_canal NOT IN ('CANCELLED', 'cancelled') LIMIT 1",
                 (d["canal"], d["pedido"], d["id"]), um=True):
        r["avisos"].append("O pedido tem mais de uma devolução. Faça uma nota só, com tudo o que voltou.")
    return r


async def preparar_notas() -> None:
    """Uma vez por dia por devolução, ou de novo depois da conferência. Devagar, para não disputar o Olist com a expedição."""
    fila = await sql(f"SELECT d.*, c.estado, c.faltando {JUNCAO_TUDO} LEFT JOIN preparos p ON p.devolucao_id=d.id WHERE {SEM_NENHUMA_NOTA} "
                     "AND (p.em IS NULL OR p.em < now() - interval '1 day' OR (d.canal='Mercado Livre' AND p.em < '2026-12-29 15:40+00') OR p.em < c.alterada_em) ORDER BY p.em NULLS FIRST, d.id LIMIT 400")
    for d in fila:
        try:
            r = await preparar_nota(d)
        except CanalErro as e:
            log("preparo de nota:", d["id"], e)
            continue
        await sql("INSERT INTO preparos (devolucao_id, total, cfop, impede, avisos) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (devolucao_id) DO UPDATE "
                  "SET total=EXCLUDED.total, cfop=EXCLUDED.cfop, impede=EXCLUDED.impede, avisos=EXCLUDED.avisos, em=now()",
                  (d["id"], r["total"], ", ".join(sorted({i["cfop"] for i in r["itens"]} - {""})), Jsonb(r["impede"]), Jsonb(r["avisos"])))
    if fila:
        notas = await ler_notas_pendentes()
        soma: dict[tuple, list] = {}
        motivos: dict[str, int] = {}
        for x in notas:
            g = soma.setdefault((x["grupo"], x["canal"]), [0, 0.0])
            g[0] += 1
            g[1] += float(x["total"] or x["valor"])
            for m in {*x["impede"], *x["avisos"]}:
                motivos[m] = motivos.get(m, 0) + 1
        log("notas pendentes:", ", ".join(f"{g} {c}={n} (R$ {v:.2f})" for (g, c), (n, v) in sorted(soma.items())))
        log("notas pendentes, motivos:", "; ".join(f"{n}x {m}" for m, n in sorted(motivos.items(), key=lambda p: -p[1])[:12]))


async def relatar_fora() -> None:
    """Quem ficou sem nota e por quê, em linhas curtas no log. Sem dados do comprador."""
    for x in await ler_notas_pendentes():
        if x["canal"] in ("Shopee", "Mercado Livre"):
            log(f"sem nota: {x['grupo']} | {x['canal']} | {x['pedido']} | {str(x['entregue_em'] or '')[:10]} | venda {x['nota_venda'] or ''} {x['nota_data'] or ''} | R$ {x['total'] or x['valor']} | "
                f"{(x['nd_numero'] or '')} | {' '.join([*x['impede'], *x['avisos']])}")
    for x in await sql("SELECT d.pedido, d.valor, p.total, e.nota_id FROM emissoes e JOIN devolucoes d ON d.id=e.devolucao_id JOIN preparos p ON p.devolucao_id=d.id "
                       "WHERE e.lote AND e.estado='transmitida' AND d.canal='Mercado Livre'"):
        v = await canais.talvez(canais.venda_ml(x["pedido"]))
        log(f"emitida ML: {x['pedido']} | canal R$ {x['valor']} | nota R$ {x['total']} | {'sem resposta' if not v else str(v['pedidos']) + ' pedidos no carrinho'}")


async def comparar_impostos() -> None:
    """Confere cada nota do app contra a nota de venda: chave referenciada, itens, ICMS e IPI. Só leitura; o resultado vai para o log."""
    for x in await sql("SELECT d.pedido, d.canal, d.nota->>'id' AS venda, d.nota->>'numero' AS venda_numero, e.nota_id, e.estado FROM emissoes e JOIN devolucoes d ON d.id=e.devolucao_id "
                       "WHERE e.nota_id IS NOT NULL ORDER BY e.nota_id"):
        quem = f"{x['canal']} | {x['pedido']} | venda {x['venda_numero']}"
        try:
            v = canais.impostos_do_xml((await canais.olist_sem_pressa(f"/notas/{x['venda']}/xml")).get("xmlNfe") or "")
            if x["estado"] != "transmitida":
                n = await canais.olist_sem_pressa(f"/notas/{x['nota_id']}")
                dif = [f"{nome} {float(n.get(c) or 0)} x {v[t]}" for nome, c, t in (("total", "valor", "vNF"), ("base ICMS", "baseIcms", "vBC"), ("ICMS", "valorIcms", "vICMS"), ("IPI", "valorIpi", "vIPI"))
                       if abs(float(n.get(c) or 0) - v[t]) > 0.005] + ([] if v["chave"] and v["chave"] in (n.get("observacoes") or "") else ["chave da venda"])
                log(f"fiscal pendente: {n.get('numero')} | {quem} | R$ {n.get('valor')} | situação {n.get('situacao')} | ICMS {n.get('valorIcms')} | IPI {n.get('valorIpi')} | {'; '.join(dif) or 'bate'}")
                continue
            n = canais.impostos_do_xml((await canais.olist_sem_pressa(f"/notas/{x['nota_id']}/xml")).get("xmlNfe") or "")
        except CanalErro as e:
            log(f"fiscal sem leitura: {x['nota_id']} | {quem} | {e}")
            continue
        dif = [f"{nome} {n[t]} x {v[t]}" for nome, t in (("total", "vNF"), ("base ICMS", "vBC"), ("ICMS", "vICMS"), ("IPI", "vIPI"), ("DIFAL", "vICMSUFDest"), ("PIS", "vPIS"), ("COFINS", "vCOFINS")) if n[t] != v[t]]
        dif += [f"itens {n['itens']} x {v['itens']}"] if n["itens"] != v["itens"] else []
        dif += [] if v["chave"] and n["refs"] == {v["chave"]} else ["chave da venda"]
        log(f"fiscal: {n['numero']} | {quem} | R$ {n['vNF']} | {n['hora']} | status {n['status']} | ICMS {n['vICMS']} | IPI {n['vIPI']} | {'; '.join(dif)[:700] or 'bate'}")
    log("fiscal: fim")


async def contar_consumidor() -> None:
    """Consumidor final e DIFAL nas notas do app e nas feitas à mão no Olist. Só leitura; só contagem vai para o log."""
    for grupo, onde, quantas in (("feitas à mão", "NOT IN", 40), ("do app", "IN", 200)):
        conta, exemplos = {}, {}
        for x in await sql(f"SELECT id, numero FROM notas_devolucao WHERE situacao IN ('6', '7') AND id {onde} (SELECT nota_id FROM emissoes WHERE nota_id IS NOT NULL) ORDER BY id DESC LIMIT %s", (quantas,)):
            try:
                xml = (await canais.olist_sem_pressa(f"/notas/{x['id']}/xml")).get("xmlNfe") or ""
            except CanalErro:
                continue
            final = re.search(r"<indFinal>(\d)<", xml)
            chave = f"consumidor final={ {'1': 'sim', '0': 'não'}.get(final[1] if final else '', '?')}, DIFAL {'maior que zero' if canais.impostos_do_xml(xml)['vICMSUFDest'] else 'zero'}"
            conta[chave] = conta.get(chave, 0) + 1
            exemplos.setdefault(chave, []).append(x["numero"])
        log(f"consumidor: notas {grupo}:", "; ".join(f"{k}: {n} (ex. {', '.join(exemplos[k][:4])})" for k, n in conta.items()) or "nenhuma")


emitindo: set[asyncio.Task] = set()


def ate_o_fim(f):
    """A nota que começou a ser criada termina, mesmo que o servidor esteja desligando para atualizar."""
    async def roda(*a):
        t = asyncio.ensure_future(f(*a))
        emitindo.add(t)
        t.add_done_callback(emitindo.discard)
        return await asyncio.shield(t)
    return roda


# Nicolas, 29/12/2026 14h08: "pode também autorizar as notas de devolução pendentes no tiny". Vale só para estas 22, do lote daquele dia.
AUTORIZAR: set[str] = set()  # parado em 29/12/2026, 14h25: Nicolas viu "consumidor final" nas notas. Só volta com novo ok dele.
AUTORIZAR_ATE = datetime.datetime(2026, 12, 30, 15, tzinfo=UTC)


@ate_o_fim
async def autorizar_pendente(x: dict) -> str:
    """Autoriza uma nota pendente se ela ainda é igual à venda: chave, itens, valores, ICMS e IPI."""
    n = await canais.olist_get(f"/notas/{x['nota_id']}", None, (3, 10))
    situacao = str(n.get("situacao"))
    if situacao not in ("1", "5"):
        await sql("UPDATE notas_devolucao SET situacao=%s WHERE id=%s", (situacao, x["nota_id"]))
        if situacao in ("6", "7"):
            await sql("UPDATE emissoes SET estado='transmitida', detalhe='', em=now() WHERE nota_id=%s", (x["nota_id"],))
        return f"já estava {canais.SITUACAO_NOTA.get(situacao, situacao)}"
    v = await canais.olist_get(f"/notas/{x['venda']}", None, (3, 10))
    fora = canais.diferencas(n, v, canais.montar_devolucao(v, []))
    fora += [nome for campo, nome in (("baseIcms", "base do ICMS"), ("valorIcms", "ICMS"), ("valorIpi", "IPI")) if abs(float(n.get(campo) or 0) - float(v.get(campo) or 0)) > 0.02]
    if fora:
        situacao, recusa = situacao, f"Diferente da venda em {', '.join(fora)}. Não autorizei."
    else:
        t = await canais.transmitir(x["nota_id"])
        situacao, recusa = t["situacao"], t["recusa"]
        await sql("UPDATE notas_devolucao SET situacao=%s WHERE id=%s", (situacao, x["nota_id"]))
    certo = situacao in ("6", "7")
    await sql("UPDATE emissoes SET estado=%s, detalhe=%s, em=now() WHERE nota_id=%s", ("transmitida" if certo else "conferir", "" if certo else f"A nota {x['numero']} não foi autorizada: {recusa or 'sem resposta da Sefaz'}", x["nota_id"]))
    u = await sql("SELECT id, nome FROM usuarios WHERE admin AND ativo ORDER BY id LIMIT 1", um=True)
    await evento(x["devolucao_id"], u, "nota autorizada a pedido do Nicolas" if certo else "nota não autorizada", {"numero": x["numero"], "situacao": situacao, "detalhe": recusa})
    return f"{canais.SITUACAO_NOTA.get(situacao, situacao)} {recusa}"


async def autorizar_pedidas() -> None:
    if datetime.datetime.now(UTC) > AUTORIZAR_ATE:
        return
    # quem foi recusada por outro motivo espera uma pessoa; a de Origem é tentada de novo depois de corrigida no Olist
    fila = await sql("SELECT e.devolucao_id, e.nota_id, n.numero, d.nota->>'id' AS venda FROM emissoes e JOIN notas_devolucao n ON n.id=e.nota_id JOIN devolucoes d ON d.id=e.devolucao_id "
                     "WHERE n.numero = ANY(%s) AND n.situacao IN ('1', '4', '5', '9') AND (e.detalhe NOT LIKE 'A nota % não foi autorizada:%' OR e.detalhe ~* 'origem|429|sem resposta') ORDER BY n.numero".replace("A nota % não foi autorizada:%", "A nota %% não foi autorizada:%%"), (list(AUTORIZAR),))
    log(f"autorizar: {len(fila)} notas")
    for x in fila:
        try:
            log(f"autorizar: nota {x['numero']}:", await autorizar_pendente(x))
        except CanalErro as e:
            log(f"autorizar: nota {x['numero']} fica para depois:", str(e)[:200])
        await asyncio.sleep(PAUSA_LOTE)


PRIMEIRA_ENTRADA = "entrada no estoque conferida"


def impede_estoque(d: dict, c: dict | None, r: dict | None) -> str:
    """Por que o produto não entra sozinho no estoque; vazio quando pode entrar."""
    if not c:
        return "Falta conferir o pacote."
    if c["estado"] != "perfeito":
        return f"O produto foi marcado como {ESTADOS[c['estado']].lower()}."
    if c["destino"] != "venda":
        return f"O destino marcado não é a venda: {DESTINOS[c['destino']].lower()}."
    if any(f.get("quantidade") for f in c["faltando"] or []):
        return "Há peças marcadas como faltando."
    if r and r["contestacao"] != "nao":
        return "Há uma contestação nesta devolução."
    if d["causa"] not in ("desistiu", "anuncio"):
        return f"A causa marcada pede que alguém confira: {CAUSAS.get(d['causa'], 'sem causa').lower()}."
    return ""


@ate_o_fim
async def dar_entrada(d: dict, nota_id: int) -> str:
    """Uma entrada por nota, registrada antes da chamada. Sem resposta clara fica incerta e o app não repete."""
    v, n = await canais.olist_get(f"/notas/{d['nota']['id']}", None, (3, 10)), await canais.olist_get(f"/notas/{nota_id}", None, (3, 10))
    if str(n.get("situacao")) not in ("6", "7"):
        return "nota ainda não autorizada"
    fora = [x for x in canais.diferencas(n, v, canais.montar_devolucao(v, [])) if x in ("itens, preços ou CFOP", "tipo", "finalidade")]
    itens = n.get("itens") or []
    um = itens[0] if len(itens) == 1 else {}
    antes = await canais.saldo_geral(um.get("idProduto"))
    estado, detalhe = "andamento", ""
    if fora:
        estado, detalhe = "erro", f"A nota ficou diferente da venda em {', '.join(fora)}. Confira as quantidades e lance no Olist."
    if not await sql("INSERT INTO entradas (devolucao_id, nota_id, estado, detalhe) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING nota_id", (d["id"], nota_id, estado, detalhe), um=True):
        return "já registrada"
    if not fora:
        try:
            recusa = await canais.lancar_estoque(nota_id)
            estado, detalhe = ("erro", f"O Olist recusou a entrada: {recusa}") if recusa else ("lancada", "")
            depois = await canais.saldo_geral(um.get("idProduto")) if estado == "lancada" and antes is not None else None
            if depois is not None:
                detalhe = f"{um.get('codigo')}: saldo do depósito Geral foi de {antes:g} para {depois:g}."
        except canais.SemResposta:
            estado, detalhe = "incerta", "O Olist não respondeu e a entrada pode ter sido feita. Confira o estoque da nota no Olist."
        except CanalErro:  # limite de consultas: o Olist nem recebeu o pedido
            await sql("DELETE FROM entradas WHERE nota_id=%s", (nota_id,))
            return "limite do Olist, tenta depois"
        await sql("UPDATE entradas SET estado=%s, detalhe=%s, em=now() WHERE nota_id=%s", (estado, detalhe, nota_id))
    u = await sql("SELECT id, nome FROM usuarios WHERE admin AND ativo ORDER BY id LIMIT 1", um=True)
    await evento(d["id"], u, "entrada no estoque pelo app", {"nota": nota_id, "estado": estado, "detalhe": detalhe})
    return estado


async def entrar_no_estoque() -> None:
    # o servidor caiu no meio: não dá para saber se o Olist lançou
    await sql("UPDATE entradas SET estado='incerta', detalhe='A entrada parou no meio e pode ter sido feita. Confira o estoque da nota no Olist.' WHERE estado='andamento' AND em < now() - interval '10 minutes'")
    fila = await sql(f"SELECT d.*, e.nota_id AS nota_dev {JUNCAO_TUDO} JOIN emissoes e ON e.devolucao_id=d.id WHERE {ESTOQUE_ABERTO} AND {SEM_IMPEDIMENTO} AND en.devolucao_id IS NULL AND e.nota_id IS NOT NULL ORDER BY c.recebida_em")
    for d in fila:
        # a primeira entrada é conferida por uma pessoa no Olist antes das outras
        feitas = await sql("SELECT count(*) AS n, count(*) FILTER (WHERE estado='incerta') AS incertas, count(*) FILTER (WHERE estado='incerta' AND em > now() - interval '1 hour') AS agora "
                           "FROM entradas WHERE estado IN ('lancada', 'incerta')", um=True)
        # uma entrada em dúvida espera sozinha; o app só para por uma hora depois dela, ou de vez quando já são três
        if feitas["agora"] or feitas["incertas"] >= 3 or feitas["n"] and not await lido_ate(PRIMEIRA_ENTRADA):
            log(f"estoque: {len(fila)} esperando a conferência de uma entrada anterior")
            return
        nota_id = d.pop("nota_dev")
        try:
            log(f"estoque: devolução {d['id']}, nota {nota_id}:", await dar_entrada(d, nota_id))
        except CanalErro as e:
            log(f"estoque: devolução {d['id']} fica para depois:", e)


async def api_estoque(req: Request):
    """Conferência da primeira entrada (administrador) e devoluções em que alguém resolveu o estoque direto no Olist."""
    u = await usuario(req)
    b = await corpo(req)
    if b.get("primeira"):
        if not u["admin"]:
            raise Recusa("Só o administrador libera as próximas entradas.", 403)
        if not await sql("SELECT 1 FROM entradas WHERE estado='lancada' LIMIT 1", um=True):
            raise Recusa("Ainda não houve nenhuma entrada.")
        await marcar_lido(PRIMEIRA_ENTRADA, datetime.datetime.now(UTC))
        return saida({"ok": True})
    d = await sql("SELECT e.nota_id, d.id FROM devolucoes d JOIN emissoes e ON e.devolucao_id=d.id WHERE d.id=%s AND e.nota_id IS NOT NULL", (int(b.get("id") or 0),), um=True)
    if not d:
        raise Recusa("Esta devolução não tem nota feita pelo app.")
    feito = await sql("INSERT INTO entradas (devolucao_id, nota_id, usuario_id, estado) VALUES (%s, %s, %s, 'mao') ON CONFLICT (devolucao_id) DO UPDATE "
                      "SET estado='mao', usuario_id=EXCLUDED.usuario_id, em=now() WHERE entradas.estado IN ('erro', 'incerta') RETURNING nota_id", (d["id"], d["nota_id"], u["id"]), um=True)
    if not feito:
        raise Recusa("O estoque desta devolução já está resolvido.", 409)
    await evento(d["id"], u, "estoque resolvido no Olist", {"nota": d["nota_id"]})
    return saida({"ok": True})


async def ciclo_preparo() -> None:
    await asyncio.sleep(ESPERA_PREPARO)  # depois da primeira leitura dos canais e das notas já emitidas
    for vez in itertools.count():
        try:
            await autorizar_pedidas()
            await entrar_no_estoque()
            await preparar_notas()
            await emitir_lote()
            if vez % 12 == 0:
                await relatar_fora()
        except Exception as e:  # noqa: BLE001
            log(f"falha preparar_notas: {type(e).__name__}: {str(e)[:300]}")
        await asyncio.sleep(INTERVALO)


async def ler_notas_pendentes() -> list[dict]:
    """grupo: criada (existe no Olist sem autorização), lendo, impedida, conferir (tem aviso), espera (chegada recente ou não confirmada) ou pronta."""
    linhas = await sql("SELECT d.id, d.canal, d.pedido, d.itens, d.comprado, d.valor, coalesce(d.entregue_em, d.canal_em) AS entregue_em, d.nota->>'numero' AS nota_venda, d.nota->>'data' AS nota_data, "
                       f"c.estado, c.recebida_em, nd.numero AS nd_numero, nd.situacao AS nd_situacao, p.total, p.cfop, p.impede, p.avisos, e.estado AS emissao, e.detalhe AS emissao_detalhe, coalesce({LOTE_ENTREGUES}, false) AS liberada "
                       f"{JUNCAO_TUDO} LEFT JOIN emissoes e ON e.devolucao_id=d.id LEFT JOIN preparos p ON p.devolucao_id=d.id WHERE {FILTROS['sem_nota']} ORDER BY coalesce(d.entregue_em, d.canal_em), d.id")
    for x in linhas:
        x["impede"], x["avisos"] = x["impede"] or [], x["avisos"] or []
        x["grupo"] = ("criada" if x["nd_numero"] else "lendo" if x["total"] is None else "impedida" if x["impede"] else "conferir" if x["avisos"] or x["emissao"] in ("erro", "conferir", "incerta")
                      else "pronta" if x["liberada"] or x["estado"] else "espera")
        if x["emissao_detalhe"]:
            x["avisos"].append(x["emissao_detalhe"])
    return linhas


async def api_notas(req: Request):
    """Todas as notas de devolução que faltam, já montadas para conferência."""
    await usuario(req)
    return saida({"notas": [{**{k: v for k, v in x.items() if k not in ("itens", "comprado", "nd_situacao")}, "produto": _itens(x["itens"]), "foto": foto_da_linha(x),
                             "nd_situacao": canais.SITUACAO_NOTA.get(x["nd_situacao"], x["nd_situacao"])} for x in await ler_notas_pendentes()]})


async def api_nota(req: Request):
    """Nota de devolução preenchida a partir da venda, só para conferir. Nada é criado no Olist."""
    await usuario(req)
    d = await achar(req)
    c = await nota_possivel(d)
    try:
        r = await canais.rascunho_devolucao(d["nota"]["id"], c["faltando"])
    except CanalErro:
        raise Recusa("O Olist não respondeu agora. Tente de novo em instantes.", 502) from None
    return saida({**avisos_da_conferencia(r, c), "falta": await chave_do_olist()})


async def api_transmitir(req: Request):
    """Cria a nota de devolução no Olist e transmite à Sefaz. Só com a conferência feita e a confirmação de uma pessoa na tela."""
    u = await usuario(req)
    d, b = await achar(req), await corpo(req)
    if b.get("confirmo") is not True:
        raise Recusa("Confirme a nota antes de transmitir.")
    await emitir_nota(d, u, b.get("total"), b.get("ciente") is True)
    return await api_detalhe(req)


# Nicolas, 29/12/2026: não autorizar na Sefaz. A nota fica pendente no Olist para ele conferir e transmitir por lá.
TRANSMITIR = os.environ.get("TRANSMITIR_NOTAS") == "1"


@ate_o_fim
async def emitir_nota(d: dict, u: dict, total: float, ciente: bool) -> dict:
    """Cria, confere e transmite. Devolve a nota como ficou; qualquer problema vira Recusa e fica anotado na emissão."""
    c = await nota_possivel(d)
    problema = await chave_do_olist()
    if problema:
        raise Recusa(problema, 409)
    antes = await sql("SELECT nota_id FROM emissoes WHERE devolucao_id=%s", (d["id"],), um=True)
    nd = await sql(f"SELECT nd.numero FROM devolucoes d {NOTA_DEVOLUCAO} WHERE d.id=%s AND nd.numero IS NOT NULL", (d["id"],), um=True)
    if nd and not (antes and antes["nota_id"]):
        raise Recusa(f"Este pedido já tem a nota de devolução {nd['numero']}.", 409)
    # uma emissão por devolução de cada vez; a que travou libera depois de 5 minutos
    vaga = await sql("INSERT INTO emissoes (devolucao_id, usuario_id, estado) VALUES (%s, %s, 'andamento') ON CONFLICT (devolucao_id) DO UPDATE "
                     "SET estado='andamento', usuario_id=EXCLUDED.usuario_id, em=now() WHERE emissoes.estado NOT IN ('andamento', 'transmitida', 'pendente') "
                     "OR (emissoes.estado='andamento' AND emissoes.em < now() - interval '5 minutes') RETURNING nota_id", (d["id"], u["id"]), um=True)
    if not vaga:
        raise Recusa("Esta nota já foi criada ou está sendo criada agora.", 409)

    async def parar(estado: str, detalhe: str, codigo: int = 409):
        await sql("UPDATE emissoes SET estado=%s, detalhe=%s, em=now() WHERE devolucao_id=%s", (estado, detalhe, d["id"]))
        await evento(d["id"], u, "nota de devolução parou", {"detalhe": detalhe})
        raise Recusa(detalhe, codigo)

    async def guardar(n: dict):
        await sql("INSERT INTO notas_devolucao (id, numero, situacao, emitida_em, valor, venda_chave, pedido) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                  "ON CONFLICT (id) DO UPDATE SET numero=EXCLUDED.numero, situacao=EXCLUDED.situacao",
                  (id_nota, str(n.get("numero") or ""), str(n.get("situacao") or "1"), datetime.datetime.now(BRT).date(), r["total"], r["venda"]["chave"], d["pedido"]))

    id_nota = vaga["nota_id"]
    try:
        v = await canais.olist_get(f"/notas/{d['nota']['id']}", None, (3, 10))
        r = avisos_da_conferencia(canais.montar_devolucao(v, c["faltando"]), c)
        if r["impede"]:
            await parar("erro", r["impede"][0])
        if total != r["total"]:
            await parar("erro", "O valor da nota mudou. Abra a nota de novo e confira.")
        if r["avisos"] and not ciente:
            await parar("erro", "Leia os avisos da nota e marque que está de acordo.")
        if not id_nota:
            ja = await canais.achar_devolucao(r["venda"]["chave"], r["total"])
            if ja:  # feita à mão no Olist, ou por este app numa tentativa que ficou sem resposta
                id_nota = ja["id"]
                await guardar(ja)
                if str(ja.get("situacao")) != "1":
                    await sql("UPDATE emissoes SET estado='transmitida', nota_id=%s, detalhe='', em=now() WHERE devolucao_id=%s", (id_nota, d["id"]))
                    return {"numero": str(ja.get("numero") or ""), "situacao": str(ja.get("situacao"))}
            else:
                id_nota = await canais.criar_devolucao(v, r)
                await evento(d["id"], u, "nota de devolução criada", {"nota": id_nota, "valor": r["total"]})
            await sql("UPDATE emissoes SET nota_id=%s WHERE devolucao_id=%s", (id_nota, d["id"]))
        n = await canais.olist_get(f"/notas/{id_nota}", None, (3, 10))
        await guardar(n)
        if str(n.get("situacao")) == "3":
            await sql("UPDATE emissoes SET nota_id=NULL WHERE devolucao_id=%s", (d["id"],))
            await parar("erro", f"A nota {n.get('numero')} foi cancelada no Olist. Toque de novo para criar outra.")
        if str(n.get("situacao")) in ("1", "5"):
            fora = canais.diferencas(n, v, r)
            if fora:
                await parar("conferir", f"A nota {n.get('numero')} foi criada, mas NÃO foi transmitida: ficou diferente do conferido em {', '.join(fora)}. Confira no Olist.")
            if not TRANSMITIR:
                await sql("UPDATE emissoes SET estado='pendente', detalhe='', em=now() WHERE devolucao_id=%s", (d["id"],))
                return {"numero": str(n.get("numero") or ""), "situacao": str(n.get("situacao"))}
            t = await canais.transmitir(id_nota)
            await guardar(t)
        else:
            t = {"numero": str(n.get("numero") or ""), "situacao": str(n.get("situacao")), "recusa": ""}
        if t["situacao"] in ("1", "5", "10"):
            await parar("conferir", f"A nota {t['numero']} foi criada, mas não foi autorizada"
                                    f"{': ' + t['recusa'] if t['recusa'] else ''}. Veja o motivo no Olist.")
    except canais.SemResposta:
        await parar("incerta", "O Olist não respondeu, e a nota pode ter sido criada. Espere um minuto e toque de novo: o app procura a nota antes de criar outra.", 502)
    except CanalErro as e:
        await parar("conferir" if id_nota else "erro", f"O Olist não concluiu: {str(e)[:200]}. {'A nota foi criada; toque de novo para transmitir.' if id_nota else 'Nenhuma nota foi criada.'}", 502)
    await sql("UPDATE emissoes SET estado='transmitida', detalhe='', em=now() WHERE devolucao_id=%s", (d["id"],))
    await evento(d["id"], u, "nota de devolução transmitida", {"nota": id_nota, "numero": t["numero"], "situacao": t["situacao"]})
    return t


# Lote autorizado por Nicolas em 29/12/2026, com o contador de acordo: Shopee e Mercado Livre, pacote entregue até 21/12,
# venda de no máximo 3 meses e sem nada mais a contestar. Só entra nota sem nenhum aviso. LOTE_MAXIMO = quantas emitir ao todo.
LOTE_MAXIMO = 400
PAUSA_LOTE = int(os.environ.get("PAUSA_LOTE", "12"))  # o limite de consultas do Olist é dividido com a expedição
SEM_VEZ = "'O Olist não concluiu: erro 429%%'"  # o Olist pediu para esperar: a única falha que o lote tenta de novo sozinho
LOTE_ENTREGUES = ("d.canal IN ('Shopee', 'Mercado Livre') AND d.etapa='chegou' AND d.tipo <> 'reclamacao' AND NOT d.manual "
                  "AND coalesce(d.entregue_em, d.canal_em) < timestamptz '2026-12-22 00:00-03' AND (d.prazo IS NULL OR d.prazo < now()) "
                  f"AND (d.compensar_ate IS NULL OR d.compensar_ate < now()) AND NOT coalesce({CONTESTAR}, false) AND coalesce(r.contestacao, '') <> 'aberta'")
VENDA_RECENTE = f"(d.nota->>'data')::date >= {HOJE} - interval '3 months'"


async def emitir_lote() -> None:
    if not await lido_ate(NOTAS_LIDAS):
        return  # sem o histórico completo de notas não dá para garantir que não haja repetida
    ja = await sql("SELECT count(*) AS n, count(*) FILTER (WHERE lote AND estado='incerta') AS incertas, "
                   f"count(*) FILTER (WHERE lote AND estado IN ('erro', 'conferir') AND detalhe NOT LIKE {SEM_VEZ}) AS paradas FROM emissoes WHERE lote OR estado='andamento'", (), um=True)
    feitas = ja["n"]
    if feitas >= LOTE_MAXIMO or ja["incertas"] or ja["paradas"] >= 12:
        log(f"lote de notas: não segue, {feitas} feitas, {ja['incertas']} sem resposta, {ja['paradas']} paradas")
        return
    u = await sql("SELECT id, nome FROM usuarios WHERE admin AND ativo ORDER BY id LIMIT 1", um=True)
    fila = await sql(f"SELECT d.id, p.total {JUNCAO_TUDO} JOIN preparos p ON p.devolucao_id=d.id LEFT JOIN emissoes e ON e.devolucao_id=d.id "
                     f"WHERE {FILTROS['sem_nota']} AND {LOTE_ENTREGUES} AND {VENDA_RECENTE} AND ((e.devolucao_id IS NULL AND nd.numero IS NULL) "
                     f"OR (e.lote AND e.estado IN ('erro', 'conferir') AND e.detalhe LIKE {SEM_VEZ}) "
                     "OR (e.estado='andamento' AND e.em < now() - interval '6 minutes')) "
                     "AND p.impede='[]' AND p.avisos='[]' AND p.total > 0 ORDER BY coalesce(d.entregue_em, d.canal_em), d.id LIMIT %s", (LOTE_MAXIMO - feitas,))
    falhas = 0
    for x in fila:
        d = await sql("UPDATE devolucoes SET confirmada_em=coalesce(confirmada_em, now()) WHERE id=%s RETURNING *", (x["id"],), um=True)
        await evento(d["id"], u, "entrega confirmada em lote, para a nota de devolução", {})
        try:
            t = await emitir_nota(d, u, float(x["total"]), False)
            falhas = 0
            log(f"lote de notas: devolução {d['id']} nota {t['numero']} situação {canais.SITUACAO_NOTA.get(t['situacao'], t['situacao'])}")
        except Recusa as e:
            falhas += "erro 429" not in str(e)
            log(f"lote de notas: devolução {d['id']} parou:", str(e)[:300])
        finally:
            await sql("UPDATE emissoes SET lote=true WHERE devolucao_id=%s", (d["id"],))
        e = await sql("SELECT estado FROM emissoes WHERE devolucao_id=%s", (d["id"],), um=True)
        # nota incerta, ou três recusas seguidas: para tudo até alguém olhar
        if (e or {}).get("estado") == "incerta" or falhas >= 3:
            log("lote de notas: interrompido")
            break
        await asyncio.sleep(PAUSA_LOTE)
    if fila:
        log("lote de notas:", ", ".join(f"{x['canal']} {x['estado']}={x['n']} (R$ {x['v']})" for x in await sql(
            "SELECT d.canal, e.estado, count(*) AS n, sum(p.total) AS v FROM emissoes e JOIN devolucoes d ON d.id=e.devolucao_id JOIN preparos p ON p.devolucao_id=d.id WHERE e.lote GROUP BY 1, 2 ORDER BY 1, 2")))


def tipo_real(inicio: bytes) -> str | None:
    if inicio.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if inicio.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if inicio[:4] == b"RIFF" and inicio[8:12] == b"WEBP":
        return "image/webp"
    if inicio[4:8] == b"ftyp" and inicio[8:12] in (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"):
        return "image/heic"
    if inicio[4:8] == b"ftyp":
        return "video/quicktime" if inicio[8:12] == b"qt  " else "video/mp4"
    if inicio.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    return None


def heic_para_jpg(arquivo: Path) -> None:
    import pillow_heif
    from PIL import Image, ImageOps
    pillow_heif.register_heif_opener()
    with Image.open(arquivo) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((2400, 2400))
        img.save(arquivo, "JPEG", quality=85)


async def api_midia(req: Request):
    """Recebe uma foto ou vídeo no corpo do pedido e grava no volume."""
    u = await usuario(req)
    d = await achar(req)
    if not req.headers.get("x-devolucoes"):
        raise Recusa("Formato inválido.")
    ident = uuid.uuid4()
    pasta = MIDIA_DIR / str(d["id"])
    pasta.mkdir(parents=True, exist_ok=True)
    parcial, tamanho, inicio = pasta / f"{ident}.parcial", 0, b""
    try:
        with parcial.open("wb") as f:
            async for bloco in req.stream():
                tamanho += len(bloco)
                if tamanho > MAX_MIDIA:
                    raise Recusa("Arquivo grande demais. O limite é 150 MB.", 413)
                if len(inicio) < 16:
                    inicio += bloco[:16]
                f.write(bloco)
        mime = tipo_real(inicio)
        if not mime:
            raise Recusa("Envie foto (JPG, PNG) ou vídeo (MP4, MOV).")
        if mime == "image/heic":  # foto do iPhone que o aparelho não converteu: vira JPG, que abre em qualquer tela
            try:
                await asyncio.to_thread(heic_para_jpg, parcial)
            except Exception as e:  # noqa: BLE001
                log("foto HEIC não convertida:", type(e).__name__)
                raise Recusa("Não consegui ler esta foto do iPhone. Tire outra pelo botão de foto do app.") from None
            mime, tamanho = "image/jpeg", parcial.stat().st_size
        nome = f"{ident}{TIPOS_MIDIA[mime]}"
        parcial.rename(pasta / nome)
    finally:
        parcial.unlink(missing_ok=True)
    await sql("INSERT INTO midias (id, devolucao_id, usuario_id, arquivo, mime, tamanho) VALUES (%s,%s,%s,%s,%s,%s)",
              (ident, d["id"], u["id"], f"{d['id']}/{nome}", mime, tamanho))
    await evento(d["id"], u, "mídia", {"id": str(ident)})
    return saida({"id": ident, "mime": mime})


async def ver_midia(req: Request):
    await usuario(req)
    m = await sql("SELECT arquivo, mime FROM midias WHERE id=%s", (req.path_params["id"],), um=True)
    if not m or not (MIDIA_DIR / m["arquivo"]).exists():
        raise Recusa("Arquivo não encontrado.", 404)
    return FileResponse(MIDIA_DIR / m["arquivo"], media_type=m["mime"], headers={"Cache-Control": "private, max-age=86400"})


POR_PAGINA = 24
ACENTOS = ("áàâãéêíóôõúüç", "aaaaeeiooouuc")


async def api_fotos(req: Request):
    """Base de imagens: devoluções com foto ou vídeo, por estado, canal, produto e período."""
    await usuario(req)
    p = req.query_params
    onde, args = ["EXISTS (SELECT 1 FROM midias m WHERE m.devolucao_id=d.id)"], []
    estado = p.get("estado", "problema")
    if estado == "problema":
        onde.append("c.estado <> 'perfeito'")
    elif estado in ESTADOS:
        onde.append("c.estado = %s")
        args.append(estado)
    elif estado != "todas":
        raise Recusa("Filtro inválido.")
    if p.get("canal"):
        onde.append("d.canal = %s")
        args.append(p["canal"])
    if p.get("dias", "").isdigit():
        onde.append("coalesce(c.recebida_em, d.criada_em) > now() - %s * interval '1 day'")
        args.append(min(3650, int(p["dias"])))
    busca, mais = condicao_busca(p.get("q", ""))
    args += mais
    pagina = min(1000, int(p["pagina"])) if p.get("pagina", "").isdigit() else 0
    filtro = f"{JUNCAO} WHERE {' AND '.join(onde)}{busca}"
    linhas = await sql(
        f"SELECT {COLUNAS}, c.observacao, (SELECT json_agg(json_build_object('id', m.id, 'mime', m.mime) ORDER BY m.criada_em) "
        f"FROM midias m WHERE m.devolucao_id=d.id) AS midias {filtro} ORDER BY coalesce(c.recebida_em, d.criada_em) DESC, d.id DESC LIMIT %s OFFSET %s",
        (*args, POR_PAGINA, pagina * POR_PAGINA))
    total = await sql(f"SELECT count(*) AS n {filtro}", args, um=True)
    usados = await sql("SELECT DISTINCT d.canal FROM devolucoes d JOIN midias m ON m.devolucao_id=d.id ORDER BY 1")
    return saida({"devolucoes": linhas, "total": total["n"], "tem_mais": (pagina + 1) * POR_PAGINA < total["n"],
                  "canais": [x["canal"] for x in usados], "estados": ESTADOS})


async def api_resumo(req: Request):
    await usuario(req)
    dias = max(1, min(365, int(req.query_params.get("dias", "30")) if req.query_params.get("dias", "30").isdigit() else 30))
    onde = "WHERE d.criada_em > now() - %s * interval '1 day' AND d.situacao_canal NOT IN ('CANCELLED','cancelled')"
    async def grupo(expr, extra="", junta=""):
        return await sql(f"SELECT {expr} AS nome, count(*) AS total, sum(d.valor) AS valor {JUNCAO} {junta} {onde} {extra} GROUP BY 1 ORDER BY 2 DESC LIMIT 12", (dias,))
    return saida({
        "dias": dias, "total": (await sql(f"SELECT count(*) AS n {JUNCAO} {onde}", (dias,), um=True))["n"],
        "canal": await grupo("d.canal"), "motivo": await grupo("d.motivo"),
        "produto": await grupo("coalesce(d.itens->0->>'nome', 'Sem produto')"),
        "causa": [{**g, "nome": CAUSAS.get(g["nome"], g["nome"])} for g in await grupo("d.causa", "AND d.causa <> ''")],
    })


def pendencias(x: dict) -> str:
    """O que ainda falta fazer numa devolução já conferida."""
    if not x["estado"]:
        return ("Conferir" + (f", Registrar no T-REX até {x['registrar_ate']:%d/%m}" if x["registrar_ate"] else "")) if x["etapa"] == "chegou" else ""
    falta = []
    if x["canal"] == ONSITE and not x["registrada_em"]:
        falta.append(f"Registrar no T-REX até {x['registrar_ate']:%d/%m}")
    if x["estado"] != "vazio" and (x["nota"] or {}).get("id"):
        if not x["nd_numero"]:
            falta.append("Emitir nota de devolução")
        elif x["nd_situacao"] in ("1", "5"):
            falta.append("Autorizar nota de devolução")
    if not x["contestacao"]:
        falta.append("Contestar no canal" if CULPA_DE.get(x["causa"]) in ("transporte", "cliente") else "Registrar resultado")
    elif x["contestacao"] == "aberta":
        falta.append("Aguardar contestação")
    return ", ".join(falta) or "Nada"


def _dia(v):
    return v.astimezone(BRT).replace(tzinfo=None) if v else None


def _itens(itens) -> str:
    return ", ".join(f"{i['quantidade']:g}x {i['nome']}" for i in itens or [])


DEU_CERTO = {"nao": "Não contestada", "aberta": "Aguardando", "ganha": "Sim", "perdida": "Não"}
DATA, REAL = "dd/mm/yyyy", "R$ #,##0.00"
# a planilha e a lista na tela saem daqui: (chave, nome, largura na planilha, formato, valor)
RELATORIO = [
    ("canal", "Canal", 20, None, lambda x: x["canal"]), ("pedido", "Pedido", 24, None, lambda x: x["pedido"]),
    ("aberta", "Aberta em", 12, DATA, lambda x: _dia(x["criada_em"])), ("produtos", "Produtos", 50, None, lambda x: _itens(x["itens"])),
    ("valor", "Valor da devolução", 14, REAL, lambda x: float(x["valor"])),
    ("motivo", "Motivo", 28, None, lambda x: x["motivo"]), ("texto", "Texto do comprador", 45, None, lambda x: x["texto_comprador"]),
    ("onde", "Onde está", 24, None, lambda x: ETAPAS.get(x["etapa"], x["etapa"])), ("prazo", "Prazo", 12, DATA, lambda x: _dia(x["prazo"])),
    ("previsao", "Previsão de chegada", 12, DATA, lambda x: _dia(x["previsao"])), ("entregue", "Entregue em", 12, DATA, lambda x: _dia(x["entregue_em"])),
    ("recebida", "Recebida em", 12, DATA, lambda x: _dia(x["recebida_em"])), ("por", "Conferida por", 16, None, lambda x: x["por"]),
    ("estado", "Como chegou", 26, None, lambda x: ESTADOS.get(x["estado"])), ("culpa", "De quem foi o erro", 16, None, lambda x: NOME_CULPA.get(CULPA_DE.get(x["causa"]))),
    ("causa", "Causa real", 28, None, lambda x: CAUSAS.get(x["causa"])), ("custo", "Custo do nosso erro", 14, REAL, lambda x: x["custo_erro"] and x["custo_erro"]["total"]),
    ("custo_falta", "Falta para fechar o custo", 30, None, lambda x: x["custo_erro"] and ", ".join(x["custo_erro"]["falta"])),
    ("faltando", "Peças faltando", 30, None, lambda x: _itens(x["faltando"])), ("destino", "Destino do produto", 20, None, lambda x: DESTINOS.get(x["destino"])),
    ("observacao", "Observação", 40, None, lambda x: x["observacao"]), ("fotos", "Fotos e vídeos", 10, "0", lambda x: x["fotos"]),
    ("tipo", "Tipo", 24, None, lambda x: TIPOS.get(x["tipo"], TIPOS["devolucao"])), ("caso", "Reclamação", 14, None, lambda x: CASOS.get(x["caso"])),
    ("decisao", "Decisão do canal", 28, None, lambda x: DECISOES.get(x["decisao"])),
    ("reembolso", "Reembolso ao comprador", 14, REAL, lambda x: float(x["reembolso"]) or None), ("reembolso_em", "Reembolso em", 12, DATA, lambda x: _dia(x["reembolso_em"])),
    ("pago_por", "Quem pagou o reembolso", 18, None, lambda x: PAGOU.get(x["pago_por"])), ("compensado", "Compensação do canal", 14, REAL, lambda x: float(x["compensado"]) or None),
    ("feito", "O que foi feito", 45, None, lambda x: x["feito"]), ("contestacao", "Contestação", 32, None, lambda x: CONTESTACOES.get(x["contestacao"])),
    ("deu_certo", "Deu certo?", 16, None, lambda x: DEU_CERTO.get(x["contestacao"])),
    ("recuperado", "Valor recuperado", 14, REAL, lambda x: float(x["recuperado"]) if x["contestacao"] else None),
    ("nota_venda", "Nota de venda", 12, None, lambda x: (x["nota"] or {}).get("numero")), ("nota_devolucao", "Nota de devolução", 12, None, lambda x: x["nd_numero"]),
    ("nota_situacao", "Situação da nota de devolução", 18, None, lambda x: canais.SITUACAO_NOTA.get(x["nd_situacao"])),
    ("nota_em", "Nota de devolução em", 12, DATA, lambda x: x["nd_em"]),
    ("registrada", "Registrada no T-REX", 14, DATA, lambda x: _dia(x["registrada_em"])),
    ("registrar_ate", "Registrar no T-REX até", 14, DATA, lambda x: x["registrar_ate"]), ("falta", "O que falta", 45, None, pendencias),
    ("rastreio", "Rastreio", 24, None, lambda x: x["rastreio"]),
]


def por_celula(aba, linha, coluna, valor, formato=None):
    cel = aba.cell(linha, coluna)
    if isinstance(valor, str):
        # texto do comprador que começa com = viraria fórmula; caracteres de controle quebram o arquivo
        cel.value = ILLEGAL_CHARACTERS_RE.sub("", valor)[:32000] or None
        if cel.value:
            cel.data_type = "s"
    else:
        cel.value = valor
    if formato:
        cel.number_format = formato


def cabecalho(aba, nomes, larguras):
    for k, (nome, larg) in enumerate(zip(nomes, larguras), 1):
        cel = aba.cell(1, k, nome)
        cel.font, cel.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="3E4166")
        cel.alignment = Alignment(wrap_text=True, vertical="center")
        aba.column_dimensions[get_column_letter(k)].width = larg
    aba.row_dimensions[1].height = 32


def montar_excel(linhas: list[dict]) -> bytes:
    real, colunas = REAL, [c[1:] for c in RELATORIO]
    livro = Workbook()
    aba = livro.active
    aba.title = "Devoluções"

    cabecalho(aba, [c[0] for c in colunas], [c[1] for c in colunas])
    for i, x in enumerate(linhas, 2):
        for k, (_, _, formato, valor) in enumerate(colunas, 1):
            por_celula(aba, i, k, valor(x), formato)
    aba.freeze_panes = "C2"
    aba.auto_filter.ref = f"A1:{get_column_letter(len(colunas))}{len(linhas) + 1}"

    resumo = livro.create_sheet("Resumo por motivo")
    cabecalho(resumo, ["Motivo", "Devoluções", "Valor das devoluções", "Conferidas", "Contestações que deram certo", "Valor recuperado"], [40, 13, 18, 13, 18, 18])
    grupos: dict[str, list] = {}
    for x in linhas:
        g = grupos.setdefault(x["motivo"] or "Sem motivo", [0, 0.0, 0, 0, 0.0])
        g[0] += 1
        g[1] += float(x["valor"])
        g[2] += bool(x["estado"])
        g[3] += x["contestacao"] == "ganha"
        g[4] += float(x["recuperado"] or 0)
    for i, (motivo, g) in enumerate(sorted(grupos.items(), key=lambda p: -p[1][0]), 2):
        for k, (valor, formato) in enumerate(zip([motivo, *g], [None, "0", real, "0", "0", real]), 1):
            por_celula(resumo, i, k, valor, formato)
    resumo.freeze_panes = "A2"
    s = io.BytesIO()
    livro.save(s)
    return s.getvalue()


MES = "date_trunc('month', now() AT TIME ZONE 'America/Sao_Paulo')"
PERIODOS = {**{str(n): f"d.criada_em > now() - interval '{n} days'" for n in (7, 30, 60, 90)},
            "mes": f"d.criada_em >= {MES} AT TIME ZONE 'America/Sao_Paulo'",
            "passado": f"d.criada_em >= ({MES} - interval '1 month') AT TIME ZONE 'America/Sao_Paulo' AND d.criada_em < {MES} AT TIME ZONE 'America/Sao_Paulo'",
            "tudo": "true"}
ORDENS = {"recentes": "d.criada_em DESC NULLS LAST", "antigas": "d.criada_em ASC NULLS LAST", "valor": "d.valor DESC"}
LINHAS_RELATORIO = 50


def filtro_relatorio(p) -> tuple[str, list, str]:
    """Os mesmos filtros valem para a lista na tela e para a planilha dela."""
    periodo, situacao, ordem = p.get("periodo", "30"), p.get("situacao", "todas"), p.get("ordem", "recentes")
    if periodo not in PERIODOS or situacao not in FILTROS or ordem not in ORDENS:
        raise Recusa("Filtro inválido.")
    onde = f"WHERE {PERIODOS[periodo]} AND {FILTROS[situacao]} AND d.situacao_canal NOT IN ('CANCELLED', 'cancelled')"
    args = []
    for nome, campo in (("canal", "d.canal"), ("motivo", "d.motivo"), ("tipo", "coalesce(nullif(d.tipo, ''), 'devolucao')")):
        if p.get(nome):
            onde += f" AND {campo} = %s"
            args.append(p[nome])
    busca, mais = condicao_busca(p.get("q", ""))
    return onde + busca, args + mais, ORDENS[ordem]


RECLAMACOES = {
    "responder": f"({FILTROS['compensar']} OR (d.tipo='reclamacao' AND d.caso='aberto' AND {FILTROS['responder']}))",
    "analise": f"d.tipo='reclamacao' AND d.caso='aberto' AND NOT coalesce({FILTROS['responder']}, false)",
    "encerradas": "d.tipo='reclamacao' AND d.caso='encerrado'",
}


async def api_reclamacoes(req: Request):
    """Reclamações que não trazem o produto de volta, e as que têm prazo para pedir compensação."""
    u = await usuario(req)
    p = req.query_params
    grupo = p.get("grupo", "responder")
    if grupo not in RECLAMACOES:
        raise Recusa("Filtro inválido.")
    busca, args = condicao_busca(p.get("q", ""))
    if p.get("canal"):
        busca += " AND d.canal = %s"
        args.append(p["canal"])
    ordem = "coalesce(d.compensar_ate, d.prazo)" if grupo == "responder" else "d.criada_em DESC" if grupo == "analise" else "d.decidida_em DESC NULLS LAST"
    return saida({"usuario": {"nome": u["nome"], "admin": u["admin"]},
                  "contagem": await sql("SELECT " + ", ".join(f"count(*) FILTER (WHERE {w}) AS {k}" for k, w in RECLAMACOES.items()) + f" {JUNCAO_TUDO} WHERE true{busca}", args, um=True),
                  "devolucoes": await sql(f"SELECT {COLUNAS}, r.contestacao {JUNCAO_TUDO} WHERE {RECLAMACOES[grupo]}{busca} ORDER BY {ordem}, d.id LIMIT 200", args)})


async def api_reembolsos(req: Request):
    """Dinheiro que voltou para o comprador: quanto foi, quem pagou e quanto o canal compensou."""
    u = await usuario(req)
    p = req.query_params
    periodo, pagou = p.get("periodo", "30"), p.get("pagou", "")
    if periodo not in PERIODOS or pagou and pagou not in PAGOU:
        raise Recusa("Filtro inválido.")
    busca, args = condicao_busca(p.get("q", ""))
    onde = f"WHERE d.reembolso > 0 AND {PERIODOS[periodo].replace('d.criada_em', 'd.reembolso_em')}{busca}"
    if p.get("canal"):
        onde += " AND d.canal = %s"
        args.append(p["canal"])
    soma = await sql("SELECT count(*) AS total, coalesce(sum(d.reembolso), 0) AS valor, coalesce(sum(d.compensado), 0) AS compensado, "
                     + ", ".join(f"coalesce(sum(d.reembolso) FILTER (WHERE d.pago_por='{k}'), 0) AS {k}" for k in PAGOU) + f" {JUNCAO_TUDO} {onde}", args, um=True)
    if pagou:
        onde += " AND d.pago_por = %s"
        args.append(pagou)
    pagina = min(1000, int(p["pagina"])) if p.get("pagina", "").isdigit() else 0
    n = await sql(f"SELECT count(*) AS n {JUNCAO_TUDO} {onde}", args, um=True)
    return saida({**soma, "usuario": {"nome": u["nome"], "admin": u["admin"]}, "mostrando": n["n"], "tem_mais": (pagina + 1) * LINHAS_RELATORIO < n["n"],
                  "devolucoes": await sql(f"SELECT {COLUNAS}, r.contestacao {JUNCAO_TUDO} {onde} ORDER BY d.reembolso_em DESC, d.id DESC "
                                          f"LIMIT {LINHAS_RELATORIO} OFFSET {pagina * LINHAS_RELATORIO}", args)})


async def linhas_relatorio(onde: str = "", args=(), ordem: str = "d.criada_em DESC", corte: str = "") -> list[dict]:
    linhas = await sql(f"SELECT d.*, c.estado, c.destino, c.faltando, c.observacao, c.lacre, c.embalagem, c.recebida_em, c.registrada_em, {REGISTRAR_ATE} AS registrar_ate, u.nome AS por, "
                     f"r.contestacao, r.feito, r.recuperado, nd.numero AS nd_numero, nd.situacao AS nd_situacao, nd.emitida_em AS nd_em, "
                     f"(SELECT count(*) FROM midias m WHERE m.devolucao_id=d.id) AS fotos {JUNCAO_TUDO} {onde} ORDER BY {ordem}, d.id DESC {corte}", args)
    custos = await ler_custos()
    for x in linhas:
        x["custo_erro"] = custo_do_erro(x, custos) if CULPA_DE.get(x["causa"]) == "pliar" else None
    return linhas


async def api_relatorio(req: Request):
    """Relatório em lista: uma devolução por linha, com os mesmos campos da planilha."""
    await usuario(req)
    p = req.query_params
    onde, args, ordem = filtro_relatorio(p)
    pagina = min(1000, int(p["pagina"])) if p.get("pagina", "").isdigit() else 0
    soma = await sql(f"SELECT count(*) AS total, coalesce(sum(d.valor), 0) AS valor, coalesce(sum(r.recuperado), 0) AS recuperado {JUNCAO_TUDO} {onde}", args, um=True)
    linhas = await linhas_relatorio(onde, args, ordem, f"LIMIT {LINHAS_RELATORIO} OFFSET {pagina * LINHAS_RELATORIO}")
    return saida({**soma, "tem_mais": (pagina + 1) * LINHAS_RELATORIO < soma["total"],
                  "colunas": [{"id": c[0], "nome": c[1], "tipo": {DATA: "data", REAL: "valor"}.get(c[3], "texto")} for c in RELATORIO],
                  "linhas": [{"id": x["id"], **{c[0]: c[4](x) for c in RELATORIO}} for x in linhas],
                  "canais": [x["canal"] for x in await sql("SELECT DISTINCT canal FROM devolucoes ORDER BY 1")],
                  "motivos": [x["motivo"] for x in await sql("SELECT motivo FROM devolucoes WHERE motivo <> '' GROUP BY 1 ORDER BY count(*) DESC, 1")]})


async def api_excel(req: Request):
    """Sem filtro, a base inteira; com filtro, a mesma lista da tela."""
    await usuario(req)
    linhas = await linhas_relatorio(*filtro_relatorio(req.query_params)) if req.query_params else await linhas_relatorio()
    nome = f"devolucoes-{datetime.datetime.now(BRT):%Y-%m-%d}.xlsx"
    return Response(await asyncio.to_thread(montar_excel, linhas), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"', "Cache-Control": "no-store"})


# na ordem em que o T-REX pergunta, segundo o manual da Amazon (ComoProcessar_T-rex.pdf)
TREX = [("Registrar até", 13), ("Prazo", 30), ("Pronto para registrar?", 24), ("ID do armazém", 11), ("Estação", 10), ("Número do pedido", 23),
        ("RMA ou rastreio", 24), ("ASIN", 14), ("Produto", 45), ("Quantidade", 11), ("Problema relatado pelo cliente", 28), ("Como chegou", 28), ("Lacre", 16),
        ("Embalagem", 22), ("Peças faltando", 28), ("Observação", 36), ("Código para finalizar", 12), ("Chegou em", 12), ("Conferida por", 16)]
DIAS_ENTRE_PASSADAS = 7


def linhas_trex(linhas: list[dict], hoje: datetime.date) -> list[list]:
    """Uma linha por produto a registrar, do prazo mais curto para o mais longo."""
    saem = []
    for x in linhas:
        ate = x["registrar_ate"]
        sobra = (ate - hoje).days
        prazo = (f"Venceu há {-sobra} {'dia' if sobra == -1 else 'dias'}" if sobra < 0 else "Vence hoje" if sobra == 0
                 else f"Vence em {sobra} {'dia' if sobra == 1 else 'dias'}" + (", antes da próxima passada" if sobra < DIAS_ENTRE_PASSADAS else ""))
        anuncios = x["anuncios"] or [{"asin": "", "nome": _itens(x["itens"]), "quantidade": None}]
        falta = [t for t, sim in (("conferir o pacote", not x["estado"]), ("achar o pedido", not x["pedido"]), ("ASIN", x["pedido"] and not x["anuncios"]),
                                  ("ver qual produto voltou", len(anuncios) > 1)) if sim]
        for a in anuncios:
            saem.append([ate, prazo, "Falta " + ", ".join(falta) if falta else "Sim", "SFLK", "ws-01", x["pedido"], rma_onsite(x), a["asin"], a["nome"], a["quantidade"],
                         x["texto_comprador"] or "Sem comentários", ESTADOS.get(x["estado"]), LACRES.get(x["lacre"]), EMBALAGENS.get(x["embalagem"]),
                         _itens(x["faltando"]), x["observacao"], "ts123", ate - datetime.timedelta(days=7), x["por"]])
    return saem


def montar_trex(linhas: list[list]) -> bytes:
    livro = Workbook()
    aba = livro.active
    aba.title = "T-REX"
    cabecalho(aba, [c[0] for c in TREX], [c[1] for c in TREX])
    cores = {"Venceu": "F6C9C5", "Vence hoje": "F6C9C5", "antes da próxima": "FDF1DA"}
    for i, x in enumerate(linhas, 2):
        for k, valor in enumerate(x, 1):
            por_celula(aba, i, k, valor, DATA if isinstance(valor, datetime.date) else None)
            aba.cell(i, k).alignment = Alignment(wrap_text=True, vertical="top")
        cor = next((c for t, c in cores.items() if t in x[1]), None)
        if cor:
            aba.cell(i, 1).fill = aba.cell(i, 2).fill = PatternFill("solid", fgColor=cor)
    aba.freeze_panes = "C2"
    aba.auto_filter.ref = f"A1:{get_column_letter(len(TREX))}{len(linhas) + 1}"
    aba.page_setup.orientation, aba.page_setup.fitToHeight, aba.sheet_properties.pageSetUpPr = "landscape", 0, PageSetupProperties(fitToPage=True)
    s = io.BytesIO()
    livro.save(s)
    return s.getvalue()


async def api_trex(req: Request):
    """Planilha para passar as devoluções do Onsite para o T-REX."""
    await usuario(req)
    linhas = await linhas_relatorio(f"WHERE {FILTROS['registrar']}", (), f"{REGISTRAR_ATE}")
    for x in [x for x in linhas if x["anuncios"] is None][:40]:
        await completar_anuncios(x)
    hoje = datetime.datetime.now(BRT).date()
    return Response(await asyncio.to_thread(montar_trex, linhas_trex(linhas, hoje)), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="t-rex-{hoje}.xlsx"', "Cache-Control": "no-store"})


async def api_trex_feito(req: Request):
    """Marca de uma vez, só aqui no app, as devoluções que a equipe já passou para o T-REX."""
    u = await usuario(req)
    ids = [i for i in (await corpo(req)).get("ids") or [] if type(i) is int][:300]
    feitas = await sql(f"UPDATE conferencias c SET registrada_em=now() FROM devolucoes d WHERE d.id=c.devolucao_id AND d.canal='{ONSITE}' "
                       "AND c.registrada_em IS NULL AND d.id = ANY(%s) RETURNING d.id", (ids,))
    for x in feitas:
        await evento(x["id"], u, "registrada no T-REX", {"em_lote": True})
    return saida({"feitas": len(feitas)})


async def saude(req: Request):
    await sql("SELECT 1")
    return JSONResponse({"ok": True, "versao": "1", "canais": {c.nome: c.configurado for c in (canais.shopee, canais.ml, canais.amazon, canais.tiktok, canais.shein, canais.olist)}})


async def pagina(req: Request):
    return FileResponse(BASE / "static" / "index.html", headers={"Cache-Control": "no-cache"})


async def recusa(req: Request, e: Recusa):
    return JSONResponse({"erro": e.msg}, e.codigo)


async def falha(req: Request, e: Exception):
    log("erro", req.url.path, type(e).__name__, str(e)[:300])
    return JSONResponse({"erro": "Algo falhou aqui. Tente de novo."}, 500)


class Cabecalhos:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def envia(m):
            if m["type"] == "http.response.start":
                m["headers"] = list(m["headers"]) + [
                    (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY"),
                    (b"content-security-policy", b"default-src 'self'; img-src 'self' https: blob: data:; media-src 'self' blob:; "
                                                 b"style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")]
            await send(m)
        await self.app(scope, receive, envia if scope["type"] == "http" else send)


async def segundo_administrador() -> None:
    """Pedido do Nicolas em 29/12/2026: Thiago02 com o mesmo acesso que ele. Roda uma vez só; depois vale o que for marcado em Conta."""
    feito = "Thiago02 administrador"
    if await lido_ate(feito):
        return
    r = await sql("UPDATE usuarios SET admin=true WHERE nome='Thiago02' AND ativo RETURNING id", um=True)
    if r:
        await marcar_lido(feito, datetime.datetime.now(UTC))
        log("equipe: Thiago02 agora é administrador")
    else:
        log("equipe: não existe Thiago02 ativo; usuários:", ", ".join(f"{x['nome']} (admin={x['admin']}, ativo={x['ativo']})" for x in await sql("SELECT nome, admin, ativo FROM usuarios ORDER BY id")))


@contextlib.asynccontextmanager
async def vida(app):
    MIDIA_DIR.mkdir(parents=True, exist_ok=True)
    await pool.open(wait=True, timeout=60)
    async with pool.connection() as con:
        await con.execute(ESQUEMA)
    await sql("DELETE FROM sessoes WHERE expira < now()")
    await segundo_administrador()
    leitura, chave = asyncio.create_task(conferir_leitura()), asyncio.create_task(conferir_chave())
    tarefas = [asyncio.create_task(ciclo(canais.shopee, sincronizar_shopee)),
               asyncio.create_task(ciclo(canais.ml, sincronizar_ml)),
               asyncio.create_task(ciclo(canais.amazon, sincronizar_amazon, INTERVALO * 4)),
               asyncio.create_task(ciclo(canais.tiktok, sincronizar_tiktok)),
               asyncio.create_task(ciclo(canais.shein, sincronizar_shein)),
               asyncio.create_task(auditar()), asyncio.create_task(ciclo_vendas()), asyncio.create_task(ciclo_preparo()), asyncio.create_task(ciclo_aviso()),
               asyncio.create_task(ciclo(canais.olist, sincronizar_olist))] if SINCRONIZAR else []
    try:
        yield
    finally:
        for t in [*tarefas, leitura, chave]:
            t.cancel()
        if emitindo:
            log(f"desligando: esperando {len(emitindo)} nota(s) terminar")
            await asyncio.wait(emitindo, timeout=40)
        await pool.close()


app = Starlette(lifespan=vida, exception_handlers={Recusa: recusa, Exception: falha}, routes=[
    Route("/", pagina), Route("/saude", saude),
    Route("/api/entrar", api_entrar, methods=["POST"]), Route("/api/primeiro", api_primeiro, methods=["POST"]),
    Route("/api/sair", api_sair, methods=["POST"]), Route("/api/equipe", api_equipe, methods=["GET", "POST"]),
    Route("/api/painel", api_painel), Route("/api/alerta", api_alerta), Route("/api/aviso", api_aviso), Route("/api/responsaveis", api_responsaveis, methods=["POST"]), Route("/api/amazon", api_amazon), Route("/api/perdidas", api_perdidas, methods=["GET", "POST"]), Route("/api/taxa", api_taxa), Route("/api/devolucoes", api_lista), Route("/api/buscar", api_buscar, methods=["POST"]), Route("/api/estoque", api_estoque, methods=["POST"]), Route("/api/leituras", api_leituras, methods=["GET", "POST"]), Route("/api/nova", api_nova, methods=["POST"]),
    Route("/api/devolucoes/{id:int}", api_detalhe), Route("/api/devolucoes/{id:int}/conferir", api_conferir, methods=["POST"]),
    Route("/api/devolucoes/{id:int}/registrar", api_registrar, methods=["POST"]), Route("/api/devolucoes/{id:int}/chegada", api_chegada, methods=["POST"]), Route("/api/fotos", api_fotos),
    Route("/api/devolucoes/{id:int}/resultado", api_resultado, methods=["POST"]), Route("/api/devolucoes/{id:int}/nota", api_nota),
    Route("/api/devolucoes/{id:int}/nota/transmitir", api_transmitir, methods=["POST"]), Route("/api/etiqueta", api_etiqueta, methods=["POST"]), Route("/api/chegadas", api_chegadas),
    Route("/api/devolucoes/{id:int}/midia", api_midia, methods=["POST"]), Route("/midia/{id:uuid}", ver_midia),
    Route("/api/resumo", api_resumo), Route("/api/notas", api_notas), Route("/api/erros", api_erros), Route("/api/custos", api_custos, methods=["GET", "POST"]), Route("/api/devolucoes/{id:int}/culpa", api_culpa, methods=["POST"]), Route("/api/relatorio", api_relatorio),
    Route("/api/reclamacoes", api_reclamacoes), Route("/api/reembolsos", api_reembolsos), Route("/api/devolucoes.xlsx", api_excel),
    Route("/api/t-rex.xlsx", api_trex), Route("/api/t-rex", api_trex_feito, methods=["POST"]),
    Mount("/static", StaticFiles(directory=BASE / "static")),
])
app.add_middleware(Cabecalhos)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), access_log=False)
