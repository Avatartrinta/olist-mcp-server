"""Central de Devoluções da PLIAR: receber devoluções pelo celular ou computador.

Etapa 1: lê as devoluções dos canais (só leitura), identifica o pacote pela
etiqueta, registra a conferência com fotos e guarda tudo no Postgres.
"""

from __future__ import annotations

import asyncio
import contextlib
import csv
import datetime
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path

import uvicorn
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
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
DIAS_HISTORICO = int(os.environ.get("DIAS_HISTORICO", "60"))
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
    "anuncio": "Anúncio confuso", "transporte": "Transporte", "comprador": "Comprador", "nao_sei": "Ainda não sei",
}
ONSITE, AMAZON_PROPRIO = "Amazon FBA Onsite", "Amazon envio próprio"
CANAIS_AVULSOS = [ONSITE, AMAZON_PROPRIO, "Shopee", "Mercado Livre", "TikTok Shop", "Shein", "Magalu", "Outro"]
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
CREATE INDEX IF NOT EXISTS devolucoes_codigos ON devolucoes USING gin (codigos);
CREATE INDEX IF NOT EXISTS devolucoes_pedido ON devolucoes (pedido);
CREATE TABLE IF NOT EXISTS conferencias (
  devolucao_id int PRIMARY KEY REFERENCES devolucoes(id), usuario_id int NOT NULL REFERENCES usuarios(id),
  estado text NOT NULL, causa text NOT NULL, destino text NOT NULL,
  faltando jsonb NOT NULL DEFAULT '[]', observacao text NOT NULL DEFAULT '',
  recebida_em timestamptz NOT NULL DEFAULT now(), alterada_em timestamptz NOT NULL DEFAULT now());
ALTER TABLE conferencias ADD COLUMN IF NOT EXISTS registrada_em timestamptz;
CREATE TABLE IF NOT EXISTS midias (
  id uuid PRIMARY KEY, devolucao_id int NOT NULL REFERENCES devolucoes(id), usuario_id int NOT NULL REFERENCES usuarios(id),
  arquivo text NOT NULL, mime text NOT NULL, tamanho bigint NOT NULL, criada_em timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS midias_devolucao ON midias (devolucao_id);
CREATE TABLE IF NOT EXISTS eventos (
  id bigserial PRIMARY KEY, devolucao_id int REFERENCES devolucoes(id), usuario_id int REFERENCES usuarios(id),
  acao text NOT NULL, detalhe jsonb, em timestamptz NOT NULL DEFAULT now());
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


async def sincronizar_shopee() -> int:
    agora = int(time.time())
    ini, n = agora - DIAS_HISTORICO * 86400, 0
    entregues = {r["chave"] for r in await sql("SELECT chave FROM devolucoes WHERE canal='Shopee' AND etapa='chegou'")}
    while ini < agora:
        fim = min(ini + 14 * 86400, agora)
        pagina = 0
        while pagina < 40:
            r = await canais.shopee_get("/api/v2/returns/get_return_list", {
                "page_no": pagina, "page_size": 50, "create_time_from": ini, "create_time_to": fim})
            for x in r.get("return") or []:
                chave = str(x["return_sn"])
                entregue = chave in entregues
                d = canais.normaliza_shopee(x, entregue)
                if d["etapa"] == "caminho" and d["rastreio"]:
                    t = await canais.talvez(canais.shopee_get("/api/v2/returns/get_reverse_tracking_info", {"return_sn": chave}))
                    if t is None and await sql("SELECT 1 FROM devolucoes WHERE canal='Shopee' AND chave=%s", (chave,), um=True):
                        continue
                    if (t or {}).get("reverse_logistics_status") == "LOGISTICS_DELIVERY_DONE":
                        d = canais.normaliza_shopee(x, True)
                await gravar(d)
                n += 1
            if not r.get("more"):
                break
            pagina += 1
        ini = fim
    return n


async def complemento(caminho: str) -> tuple[dict | None, bool]:
    """Dado extra do Mercado Livre. O segundo valor diz se dá para confiar: falha passageira faz ler de novo no próximo ciclo."""
    try:
        return await canais.ml_get(caminho), True
    except CanalErro as e:
        return None, str(e) in ("erro 400", "erro 403", "erro 404")


async def sincronizar_ml() -> int:
    corte = datetime.datetime.now(UTC) - datetime.timedelta(days=DIAS_HISTORICO)
    vistos = {r["chave"]: r for r in await sql("SELECT chave, canal_em, etapa, completa FROM devolucoes WHERE canal='Mercado Livre'")}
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
                if antes and antes["completa"] and antes["canal_em"] == canais.ts(c["last_updated"]) and antes["etapa"] not in ("caminho", "armazem", "responder"):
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
                await gravar(canais.normaliza_ml(c, retorno, detalhe, pedido, reputacao), completa=ok1 and ok2 and ok3)
                n += 1
            if len(dados) < 50 or canais.ts(dados[-1]["last_updated"]) < corte:
                break
    return n


async def testar_olist() -> int:
    """O Olist só é consultado na hora da busca; esta leitura mostra na tela se a ligação caiu."""
    return len((await canais.olist_get("/notas", {"limit": 1})).get("itens") or [])


async def ciclo(cliente: canais.ClienteMCP, funcao):
    """Repete a leitura de um canal; erro fica visível na tela e no log."""
    while True:
        if cliente.configurado:
            t0 = time.time()
            try:
                n = await funcao()
                await sql("INSERT INTO sincronizacao (canal, ultimo_ok, erro) VALUES (%s, now(), NULL) "
                          "ON CONFLICT (canal) DO UPDATE SET ultimo_ok=now(), erro=NULL, em=now()", (cliente.nome,))
                etapas = await sql("SELECT etapa, count(*) AS n, count(*) FILTER (WHERE prazo > now()) AS no_prazo, count(*) FILTER (WHERE NOT completa) AS parciais "
                                   "FROM devolucoes WHERE canal=%s GROUP BY 1 ORDER BY 1", (cliente.nome,))
                log(f"sincronizou {cliente.nome}: {n} em {time.time() - t0:.0f}s",
                    ", ".join(f"{e['etapa']}={e['n']} ({e['no_prazo']} no prazo, {e['parciais']} parciais)" for e in etapas))
            except Exception as e:  # noqa: BLE001
                msg = str(e) if isinstance(e, CanalErro) else f"erro interno ({type(e).__name__})"
                log(f"falha {cliente.nome}: {type(e).__name__}: {str(e)[:300]}")
                with contextlib.suppress(Exception):
                    await sql("INSERT INTO sincronizacao (canal, erro) VALUES (%s, %s) "
                              "ON CONFLICT (canal) DO UPDATE SET erro=EXCLUDED.erro, em=now()", (cliente.nome, msg))
        await asyncio.sleep(INTERVALO)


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


def freio(chave: str) -> None:
    agora = time.time()
    falhas[chave] = [t for t in falhas.get(chave, []) if agora - t < 900]
    if len(falhas[chave]) >= 8:
        raise Recusa("Muitas tentativas. Espere 15 minutos.", 429)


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
    if not 6 <= len(senha) <= 100:
        raise Recusa("A senha precisa de pelo menos 6 caracteres.")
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
    freio(nome)
    u = await sql("SELECT * FROM usuarios WHERE lower(nome)=%s AND ativo", (nome,), um=True)
    if not u or not await asyncio.to_thread(confere_senha, str(d.get("senha") or ""), u["senha"]):
        falhas[nome].append(time.time())
        raise Recusa("Nome ou senha não conferem.", 401)
    falhas.pop(nome, None)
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


async def api_equipe(req: Request):
    u = await usuario(req)
    if not u["admin"]:
        raise Recusa("Só o administrador mexe na equipe.", 403)
    if req.method == "POST":
        d = await corpo(req)
        if d.get("id"):
            if int(d["id"]) == u["id"]:
                raise Recusa("Você não pode desativar o próprio acesso.")
            await sql("UPDATE usuarios SET ativo=%s WHERE id=%s", (bool(d.get("ativo")), int(d["id"])))
        else:
            nome, senha = nome_senha(d)
            r = await sql("INSERT INTO usuarios (nome, senha) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING id",
                          (nome, cifra(senha)), um=True)
            if not r:
                raise Recusa("Já existe alguém com esse nome.")
    return saida({"equipe": await sql("SELECT id, nome, admin, ativo FROM usuarios ORDER BY ativo DESC, nome")})


# ---------- devoluções ----------

VENCIDA = "(d.prazo < now() OR (d.prazo IS NULL AND d.etapa='chegou' AND d.canal_em < now() - interval '10 days'))"
FILTROS = {
    "conferir": f"c.devolucao_id IS NULL AND d.etapa='chegou' AND NOT coalesce({VENCIDA}, false)",
    "responder": "c.devolucao_id IS NULL AND d.etapa='responder' AND d.prazo > now()",
    "analise": "c.devolucao_id IS NULL AND d.etapa='analise'",
    "caminho": "c.devolucao_id IS NULL AND d.etapa='caminho'",
    "vencidas": f"c.devolucao_id IS NULL AND d.etapa='chegou' AND coalesce({VENCIDA}, false)",
    "registrar": f"d.canal='{ONSITE}' AND c.devolucao_id IS NOT NULL AND c.registrada_em IS NULL",
    "conferidas": "c.devolucao_id IS NOT NULL",
}
JUNCAO = "FROM devolucoes d LEFT JOIN conferencias c ON c.devolucao_id=d.id LEFT JOIN usuarios u ON u.id=c.usuario_id"
COLUNAS = ("d.id, d.canal, d.pedido, d.rastreio, d.grupo_motivo, d.motivo, d.texto_comprador, d.etapa, d.valor, d.prazo, "
           "d.afeta_reputacao, d.criada_em, d.itens, d.manual, c.estado, c.recebida_em, u.nome AS conferida_por")


def saida(d, codigo: int = 200) -> Response:
    def conv(v):
        if isinstance(v, datetime.datetime):
            return v.isoformat()
        return str(v) if isinstance(v, uuid.UUID) else float(v)
    return Response(json.dumps(d, default=conv, ensure_ascii=False), codigo, media_type="application/json")


async def api_lista(req: Request):
    u = await usuario(req)
    contagem = await sql("SELECT " + ", ".join(f"count(*) FILTER (WHERE {w}) AS {k}" for k, w in FILTROS.items()) + " " + JUNCAO, um=True)
    filtro = req.query_params.get("filtro", "conferir")
    if filtro not in FILTROS:
        raise Recusa("Filtro inválido.")
    ordem = "c.recebida_em DESC" if filtro == "conferidas" else "d.prazo DESC NULLS LAST" if filtro == "vencidas" else "d.prazo ASC NULLS LAST, d.criada_em"
    sinc = await sql("SELECT canal, ultimo_ok, erro FROM sincronizacao")
    por = {s["canal"]: s for s in sinc}
    canais_ = [{"canal": c.nome, "ligado": c.configurado, "ultimo_ok": por.get(c.nome, {}).get("ultimo_ok"),
                "erro": por.get(c.nome, {}).get("erro")} for c in (canais.shopee, canais.ml, canais.olist)]
    return saida({"usuario": {"nome": u["nome"], "admin": u["admin"]}, "contagem": contagem, "canais": canais_,
                  "devolucoes": await sql(f"SELECT {COLUNAS} {JUNCAO} WHERE {FILTROS[filtro]} ORDER BY {ordem} LIMIT 300")})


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
    r = await sql(f"SELECT {COLUNAS} {JUNCAO} WHERE d.codigos && %s OR d.pedido = ANY(%s) ORDER BY d.criada_em DESC LIMIT 10", (cods, cods))
    if r:
        return saida({"devolucoes": r})
    # Não veio dos canais: tenta achar a venda no Olist pelo número do pedido (vale para qualquer canal).
    if not canais.olist.configurado:
        return saida({"devolucoes": [], "aviso": "Não achei nas devoluções lidas, e a busca de vendas no Olist ainda não está ligada."})
    amazon = [c for c in cods if re.fullmatch(r"70\d-\d{7}-\d{7}", c)]
    avulsa = {"codigo": (amazon or cods)[0][:200], "canais": CANAIS_AVULSOS}
    for cod in (amazon or [c for c in cods if re.fullmatch(r"[A-Z0-9-]{8,40}", c)])[:3]:
        try:
            nota = await canais.nota_de_venda(cod)
        except CanalErro as e:
            log("busca olist", e)
            return saida({"devolucoes": [], "avulsa": avulsa, "aviso": "O Olist não respondeu agora. Tente de novo em instantes."})
        if nota:
            return saida({"devolucoes": [], "venda": {"pedido": cod, "canal": nota["canal"] or "Outro", "numero": nota["numero"],
                                                      "data": nota["data"], "valor": nota["valor"], "pecas": nota["pecas"]}})
    return saida({"devolucoes": [], "avulsa": avulsa, "aviso": "Não achei esse código nas devoluções nem nas vendas. Confira o número do pedido."})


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


def sugestao(d: dict, c: dict | None) -> dict | None:
    """Próximo passo conforme o estado marcado (tabela do estudo)."""
    if not c:
        return None
    e = c["estado"]
    if d["canal"] == ONSITE:
        if c["registrada_em"]:
            return {"tipo": "aceitar", "texto": "Registrada no C Return."}
        if e == "perfeito":
            return {"tipo": "registrar", "texto": "Registre agora no C Return, da Amazon, e devolva o produto ao estoque Onsite."}
        return {"tipo": "registrar", "texto": f"Registre agora no C Return com o estado real ({ESTADOS[e].lower()}). "
                                             "As fotos ficam guardadas aqui para pedir o reembolso ao Suporte ao Vendedor da Amazon."}
    if d["canal"] == AMAZON_PROPRIO and e in ("incompleto", "avariado", "trocado", "vazio"):
        return {"tipo": "contestar", "texto": "Se a Amazon já debitou o pedido, abra um SAFE-T com as fotos. São 7 dias corridos a partir da entrega ou do aviso de reembolso, o que vier primeiro."}
    if e == "errado":
        return {"tipo": "aceitar", "texto": "Falha nossa: aceite a devolução. A causa fica registrada para corrigir a separação."}
    if e in ("incompleto", "avariado", "trocado", "vazio"):
        return {"tipo": "contestar", "texto": "Conteste no canal com as fotos e o vídeo, se o problema não saiu daqui."}
    if d["grupo_motivo"] in ("avariado", "defeito", "faltando", "errado"):
        return {"tipo": "contestar", "texto": "O comprador alegou um problema que não apareceu na conferência. Conteste com as fotos."}
    if d["afeta_reputacao"]:
        return {"tipo": "contestar", "texto": "Produto perfeito, mas a reputação foi afetada. Peça ao Mercado Livre para retirar o impacto."}
    return {"tipo": "aceitar", "texto": "Nada a contestar. Falta emitir a nota de devolução no Olist."}


async def api_detalhe(req: Request):
    await usuario(req)
    d = await achar(req)
    if d["nota"] is None and d["pedido"] and canais.olist.configurado:
        nota = await canais.talvez(canais.nota_de_venda(d["pedido"]))
        if nota:
            await sql("UPDATE devolucoes SET nota=%s WHERE id=%s", (Jsonb(nota), d["id"]))
            d["nota"] = nota
    c = await sql("SELECT c.*, u.nome AS conferida_por FROM conferencias c JOIN usuarios u ON u.id=c.usuario_id WHERE devolucao_id=%s", (d["id"],), um=True)
    m = await sql("SELECT id, mime FROM midias WHERE devolucao_id=%s ORDER BY criada_em", (d["id"],))
    d.pop("codigos")
    return saida({"devolucao": d, "conferencia": c, "midias": m, "sugestao": sugestao(d, c),
                  "opcoes": {"estados": ESTADOS, "causas": CAUSAS, "destinos": DESTINOS}})


async def api_conferir(req: Request):
    u = await usuario(req)
    d, b = await achar(req), await corpo(req)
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
    await sql("INSERT INTO conferencias (devolucao_id, usuario_id, estado, causa, destino, faltando, observacao) VALUES (%s,%s,%s,%s,%s,%s,%s) "
              "ON CONFLICT (devolucao_id) DO UPDATE SET estado=EXCLUDED.estado, causa=EXCLUDED.causa, destino=EXCLUDED.destino, "
              "faltando=EXCLUDED.faltando, observacao=EXCLUDED.observacao, alterada_em=now()",
              (d["id"], u["id"], estado, causa, destino, Jsonb(faltando), obs))
    await evento(d["id"], u, "conferida", {"estado": estado, "causa": causa, "destino": destino, "faltando": faltando, "observacao": obs})
    return await api_detalhe(req)


async def api_registrar(req: Request):
    """Marca, só aqui no app, que a devolução já foi registrada no portal da Amazon."""
    u = await usuario(req)
    d, feito = await achar(req), bool((await corpo(req)).get("feito"))
    if d["canal"] != ONSITE:
        raise Recusa("Só as devoluções do FBA Onsite passam pelo C Return.")
    r = await sql("UPDATE conferencias SET registrada_em=CASE WHEN %s THEN now() END WHERE devolucao_id=%s RETURNING devolucao_id", (feito, d["id"]), um=True)
    if not r:
        raise Recusa("Conclua a conferência antes.")
    await evento(d["id"], u, "registrada no C Return" if feito else "registro no C Return desfeito")
    return await api_detalhe(req)


def tipo_real(inicio: bytes) -> str | None:
    if inicio.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if inicio.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if inicio[:4] == b"RIFF" and inicio[8:12] == b"WEBP":
        return "image/webp"
    if inicio[4:8] == b"ftyp":
        return "video/quicktime" if inicio[8:12] == b"qt  " else "video/mp4"
    if inicio.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    return None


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
    for palavra in p.get("q", "").split()[:6]:
        onde.append(f"translate(lower(concat_ws(' ', d.pedido, array_to_string(d.codigos, ' '), d.itens::text, d.nota->>'pecas', c.observacao)), '{ACENTOS[0]}', '{ACENTOS[1]}') LIKE %s")
        palavra = palavra[:60].lower().translate(str.maketrans(*ACENTOS))
        args.append("%" + re.sub(r"([\\%_])", r"\\\1", palavra) + "%")
    pagina = min(1000, int(p["pagina"])) if p.get("pagina", "").isdigit() else 0
    filtro = f"{JUNCAO} WHERE {' AND '.join(onde)}"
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
        "causa": [{**g, "nome": CAUSAS.get(g["nome"], g["nome"])} for g in await grupo("c.causa", "AND c.causa IS NOT NULL")],
    })


async def api_csv(req: Request):
    await usuario(req)
    linhas = await sql(f"SELECT d.*, c.estado, c.causa, c.destino, c.faltando, c.observacao, c.recebida_em, c.registrada_em, u.nome AS por, "
                       f"(SELECT count(*) FROM midias m WHERE m.devolucao_id=d.id) AS fotos {JUNCAO} ORDER BY d.criada_em DESC")
    s = io.StringIO()
    w = csv.writer(s, delimiter=";")
    w.writerow(["Canal", "Pedido", "Rastreio", "Aberta em", "Motivo", "Texto do comprador", "Produtos", "Valor", "Situação no canal", "Prazo",
                "Nota de venda", "Recebida em", "Conferida por", "Estado", "Causa", "Destino", "Peças faltando", "Observação", "Fotos e vídeos", "Registrada no C Return"])
    brt = datetime.timezone(datetime.timedelta(hours=-3))
    dt = lambda v: v.astimezone(brt).strftime("%d/%m/%Y %H:%M") if v else ""  # noqa: E731
    # texto de comprador que começa com = + - @ viraria fórmula no Excel
    seguro = lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@\t" and v else v  # noqa: E731
    for x in linhas:
        w.writerow([seguro(v) for v in [
            x["canal"], x["pedido"], x["rastreio"], dt(x["criada_em"]), x["motivo"], x["texto_comprador"],
            ", ".join(f"{i['quantidade']}x {i['nome']}" for i in x["itens"]), str(x["valor"]).replace(".", ","), x["situacao_canal"], dt(x["prazo"]),
            (x["nota"] or {}).get("numero", ""), dt(x["recebida_em"]), x["por"] or "", ESTADOS.get(x["estado"], ""), CAUSAS.get(x["causa"], ""),
            DESTINOS.get(x["destino"], ""), ", ".join(f"{i['quantidade']}x {i['nome']}" for i in x["faltando"] or []), x["observacao"] or "", x["fotos"], dt(x["registrada_em"])]])
    return Response("\ufeff" + s.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="devolucoes.csv"'})


async def saude(req: Request):
    await sql("SELECT 1")
    return JSONResponse({"ok": True, "versao": "1", "canais": {c.nome: c.configurado for c in (canais.shopee, canais.ml, canais.olist)}})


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


@contextlib.asynccontextmanager
async def vida(app):
    MIDIA_DIR.mkdir(parents=True, exist_ok=True)
    await pool.open(wait=True, timeout=60)
    async with pool.connection() as con:
        await con.execute(ESQUEMA)
    await sql("DELETE FROM sessoes WHERE expira < now()")
    tarefas = [asyncio.create_task(ciclo(canais.shopee, sincronizar_shopee)),
               asyncio.create_task(ciclo(canais.ml, sincronizar_ml)),
               asyncio.create_task(ciclo(canais.olist, testar_olist))] if SINCRONIZAR else []
    try:
        yield
    finally:
        for t in tarefas:
            t.cancel()
        await pool.close()


app = Starlette(lifespan=vida, exception_handlers={Recusa: recusa, Exception: falha}, routes=[
    Route("/", pagina), Route("/saude", saude),
    Route("/api/entrar", api_entrar, methods=["POST"]), Route("/api/primeiro", api_primeiro, methods=["POST"]),
    Route("/api/sair", api_sair, methods=["POST"]), Route("/api/equipe", api_equipe, methods=["GET", "POST"]),
    Route("/api/devolucoes", api_lista), Route("/api/buscar", api_buscar, methods=["POST"]), Route("/api/nova", api_nova, methods=["POST"]),
    Route("/api/devolucoes/{id:int}", api_detalhe), Route("/api/devolucoes/{id:int}/conferir", api_conferir, methods=["POST"]),
    Route("/api/devolucoes/{id:int}/registrar", api_registrar, methods=["POST"]), Route("/api/fotos", api_fotos),
    Route("/api/devolucoes/{id:int}/midia", api_midia, methods=["POST"]), Route("/midia/{id:uuid}", ver_midia),
    Route("/api/resumo", api_resumo), Route("/api/devolucoes.csv", api_csv),
    Mount("/static", StaticFiles(directory=BASE / "static")),
])
app.add_middleware(Cabecalhos)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), access_log=False)
