"""Leitura das contas (Shopee, Mercado Livre, Amazon e Olist) pelos servidores MCP da PLIAR.

Só lê: nenhuma função daqui altera nada nos marketplaces nem no Olist. A única escrita é pedir à Amazon que gere um relatório.
"""

from __future__ import annotations

import asyncio
import csv
import datetime
import gzip
import io
import html
import json
import os
import re

import httpx

UTC = datetime.timezone.utc
BRT = datetime.timezone(datetime.timedelta(hours=-3))


class CanalErro(Exception):
    pass


def limpar_token(v: str) -> str:
    """Tira o que costuma vir junto ao colar do painel: espaços, aspas ou o nome da variável."""
    return re.sub(r"^MCP_(SECRET|TOKEN)\s*=", "", v.strip()).strip().strip("\"'")


class ClienteMCP:
    """Chama ferramentas de um servidor MCP em HTTP com token Bearer."""

    def __init__(self, nome: str, url: str, token: str):
        self.nome, self.url, self.token = nome, url, limpar_token(token)
        self.sessao: str | None = None
        self.iniciado = False
        self.trava = asyncio.Lock()
        self.http = httpx.AsyncClient(timeout=90)

    @property
    def configurado(self) -> bool:
        return bool(self.url and self.token)

    async def _post(self, corpo: dict) -> httpx.Response:
        cab = {"Authorization": f"Bearer {self.token}", "Accept": "application/json, text/event-stream"}
        if self.sessao:
            cab["Mcp-Session-Id"] = self.sessao
        return await self.http.post(self.url, json=corpo, headers=cab)

    async def _iniciar(self) -> None:
        self.sessao = None
        r = await self._post({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "devolucoes", "version": "1"}}})
        if r.status_code == 401:
            # pistas para achar o erro sem mostrar o token
            print(f"{self.nome}: 401, token com {len(self.token)} caracteres, servidor diz {r.text[:120]!r}, "
                  f"autenticação {r.headers.get('www-authenticate', '')[:160]!r}", flush=True)
            raise CanalErro("token recusado")
        if r.status_code >= 400:
            raise CanalErro(f"servidor respondeu {r.status_code} ao iniciar")
        self.sessao = r.headers.get("mcp-session-id")
        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.iniciado = True

    @staticmethod
    def _ler(texto: str) -> dict:
        if texto.lstrip().startswith("{"):
            return json.loads(texto)
        for linha in texto.splitlines():
            if linha.startswith("data:"):
                d = json.loads(linha[5:])
                if "result" in d or "error" in d:
                    return d
        raise CanalErro("resposta vazia")

    async def ferramenta(self, nome: str, argumentos: dict, uma_vez: bool = False) -> dict:
        if not self.configurado:
            raise CanalErro("sem token")
        try:
            async with self.trava:
                for tentativa in range(3):
                    if not self.iniciado:
                        await self._iniciar()
                    r = await self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                          "params": {"name": nome, "arguments": argumentos}})
                    if r.status_code in (400, 404) and tentativa == 0:  # sessão expirou no servidor
                        self.iniciado = False
                        continue
                    if r.status_code in (429, 502, 503) and tentativa < 2 and not uma_vez:
                        await asyncio.sleep(3 * (tentativa + 1))
                        continue
                    break
            if r.status_code == 401:
                raise CanalErro("token recusado")
            if r.status_code != 200:
                raise CanalErro(f"servidor respondeu {r.status_code}")
            d = self._ler(r.text)
            if d.get("error"):
                raise CanalErro(str(d["error"].get("message"))[:200])
            res = d.get("result") or {}
            texto = "".join(c.get("text", "") for c in res.get("content") or [])
            if res.get("isError"):
                raise CanalErro(texto[:200])
            return json.loads(texto)
        except httpx.HTTPError as e:
            raise CanalErro(f"sem conexão ({type(e).__name__})") from e
        except json.JSONDecodeError as e:
            raise CanalErro("resposta ilegível") from e


shopee = ClienteMCP("Shopee", os.environ.get("SHOPEE_MCP_URL", "https://shopee-mcp-production-eb61.up.railway.app/mcp"),
                    os.environ.get("SHOPEE_MCP_TOKEN", ""))
ml = ClienteMCP("Mercado Livre", os.environ.get("ML_MCP_URL", "https://avatartrinta-ml-api-pliar-production.up.railway.app/mcp"),
                os.environ.get("ML_MCP_TOKEN", ""))
olist = ClienteMCP("Olist", os.environ.get("OLIST_MCP_URL", "https://olist-mcp-server-production.up.railway.app/mcp"),
                   os.environ.get("OLIST_MCP_TOKEN", ""))


amazon = ClienteMCP("Amazon", os.environ.get("AMAZON_MCP_URL", "https://sp-api-mcp-server-production.up.railway.app/mcp"),
                    os.environ.get("AMAZON_MCP_TOKEN", ""))


tiktok = ClienteMCP("TikTok Shop", os.environ.get("TIKTOK_MCP_URL", "https://tiktokshop-mcp-production.up.railway.app/mcp"),
                    os.environ.get("TIKTOK_MCP_TOKEN", ""))


shein = ClienteMCP("Shein", os.environ.get("SHEIN_MCP_URL", "https://shein-mcp-production.up.railway.app/mcp"),
                   os.environ.get("SHEIN_MCP_TOKEN", ""))


async def shopee_get(caminho: str, params: dict) -> dict:
    d = await shopee.ferramenta("chamar_api", {"path": caminho, "metodo": "GET", "params": params})
    if d.get("error"):
        raise CanalErro(f"{d.get('error')}: {d.get('message')}"[:200])
    return d.get("response") or {}


PAUSA_ML = float(os.environ.get("PAUSA_ML", "0.2"))
ESPERAS_ML = (4, 12, 30, None) if PAUSA_ML else (0.1, None)


async def ml_get(caminho: str, params: dict | None = None) -> dict | list:
    for espera in ESPERAS_ML:
        await asyncio.sleep(PAUSA_ML)  # a primeira leitura faz centenas de consultas seguidas
        d = await ml.ferramenta("chamar_api_ml", {"metodo": "GET", "caminho": caminho, "params": params or {}})
        if not (isinstance(d, dict) and d.get("erro")):
            return d
        if d["erro"] != 429 or espera is None:
            break
        await asyncio.sleep(espera)
    raise CanalErro(f"erro {d['erro']}")


async def olist_get(caminho: str, params: dict | None = None, esperas: tuple[int, ...] = (2,)) -> dict:
    """GET no Olist. O limite de consultas é da conta inteira, dividido com o checkout de kits: no 429, espera e tenta de novo."""
    for espera in (*esperas, None):
        d = await olist.ferramenta("chamar_api_tiny", {"metodo": "GET", "caminho": caminho, "params": params or {}})
        if not (isinstance(d, dict) and d.get("erro")):
            return d
        if d.get("status") != 429 or espera is None:
            raise CanalErro(f"erro {d.get('status') or d['erro']}" + (f" em {caminho.split('/')[1]}: {str(d.get('detalhe') or '')[:200]}" if d.get("status") == 400 else ""))
        await asyncio.sleep(espera)


async def olist_sem_pressa(caminho: str, params: dict | None = None) -> dict:
    """Leitura de fundo: devagar, para não tomar a vez de quem está bipando pedido."""
    await asyncio.sleep(1.5)
    return await olist_get(caminho, params, (20, 60))


PAUSA_AMAZON = float(os.environ.get("PAUSA_AMAZON", "2.1"))  # a Amazon aceita um pedido financeiro a cada 2 segundos


async def amazon_get(caminho: str, params: dict) -> dict:
    d = await amazon.ferramenta("chamar_api_sp", {"method": "GET", "path": caminho, "query": params})
    if not isinstance(d, dict) or d.get("errors") or d.get("erro") or d.get("error"):
        raise CanalErro(f"a Amazon recusou {caminho.split('/')[1]}: {str(d)[:150]}")
    return d.get("payload") or d


async def tiktok_get(caminho: str, params: dict | None = None, filtro: dict | None = None) -> dict:
    """Leitura no TikTok. As buscas dele são POST com o filtro no corpo, mas nada é alterado."""
    if filtro is not None and not caminho.endswith("/search"):
        raise CanalErro("o app só lê o TikTok")
    d = await tiktok.ferramenta("chamar_api", {"method": "GET" if filtro is None else "POST", "path": caminho, "query": params or {},
                                               **({} if filtro is None else {"body": filtro})})
    if not isinstance(d, dict) or d.get("code") != 0:
        raise CanalErro(f"o TikTok recusou {caminho.split('/')[-1]}: {str(d.get('message') if isinstance(d, dict) else d)[:150]}")
    return d.get("data") or {}


async def buscar_tiktok(tipo: str, lista: str, desde: int) -> list[dict]:
    """Todas as devoluções (returns) ou cancelamentos (cancellations) criados desde a data."""
    achados, pagina = [], ""
    for _ in range(100):
        d = await tiktok_get(f"/return_refund/202309/{tipo}/search", {"page_size": 50, "sort_field": "create_time", "sort_order": "DESC",
                                                                      **({"page_token": pagina} if pagina else {})}, {"create_time_ge": desde})
        novos = d.get(lista) or []
        achados += novos
        pagina = d.get("next_page_token") or ""
        if not pagina or len(novos) < 50:  # vem marcador mesmo na última página
            return achados
    raise CanalErro("lista do TikTok longa demais")


async def itens_tiktok(pedidos: list[str]) -> dict[str, list[dict]]:
    """Produtos vendidos em cada pedido, com o SKU da Pliar. Os dados do comprador são descartados."""
    achados = {}
    for i in range(0, len(pedidos), 20):
        d = await tiktok_get("/order/202309/orders", {"ids": ",".join(pedidos[i:i + 20])})
        for o in d.get("orders") or []:
            achados[str(o["id"])] = [{"sku_id": str(x.get("sku_id") or ""), "sku": x.get("seller_sku") or "", "nome": x.get("product_name") or "",
                                      "variacao": x.get("sku_name") or "", "imagem": x.get("sku_image") or None} for x in o.get("line_items") or []]
    return achados


LEITURAS_SHEIN = {"/open-api/after-sales-order/list", "/open-api/after-sales-order/details", "/open-api/return-order/details"}
PEQUIM = datetime.timezone(datetime.timedelta(hours=8))  # a Shein recebe e devolve os horários em UTC+8


async def shein_ler(caminho: str, corpo: dict) -> dict | list:
    if caminho not in LEITURAS_SHEIN:
        raise CanalErro("o app só lê a Shein")
    d = await shein.ferramenta("chamar_api", {"path": caminho, "metodo": "POST", "body": corpo})
    if not isinstance(d, dict) or str(d.get("code")) != "0":
        raise CanalErro(f"a Shein recusou {caminho.split('/')[-2]}: {str(d.get('msg') if isinstance(d, dict) else d)[:150]}")
    return d.get("info") or {}


async def casos_shein(desde: datetime.datetime, atualizados: bool) -> dict[str, datetime.datetime]:
    """Número e última mudança dos pedidos de pós-venda. A Shein aceita no máximo 48 horas por consulta."""
    achados, ini, agora = {}, desde, datetime.datetime.now(UTC)
    while ini < agora:
        fim = min(ini + datetime.timedelta(hours=47), agora)
        for pagina in range(1, 50):
            d = await shein_ler("/open-api/after-sales-order/list", {
                "queryType": 2 if atualizados else 1, "startTime": ini.astimezone(PEQUIM).strftime("%Y-%m-%d %H:%M:%S"),
                "endTime": fim.astimezone(PEQUIM).strftime("%Y-%m-%d %H:%M:%S"), "page": pagina, "pageSize": 30})
            novos = d.get("list") or []
            achados.update({x["aftersalesOrderNo"]: hora_shein(x.get("updateTime")) for x in novos})
            if len(novos) < 30:
                break
        ini = fim
        await asyncio.sleep(PAUSA_ML)
    return achados


async def detalhes_shein(casos: list[str]) -> tuple[list[dict], dict[str, dict]]:
    """Pós-venda e, quando o produto volta, a devolução dele."""
    achados, devolucoes = [], {}
    for i in range(0, len(casos), 10):
        achados += await shein_ler("/open-api/after-sales-order/details", {"aftersalesOrderNos": casos[i:i + 10]}) or []
    numeros = [x["returnOrderNo"] for x in achados if x.get("returnOrderNo")]
    for i in range(0, len(numeros), 30):
        devolucoes.update({x["returnOrderNo"]: x for x in await shein_ler("/open-api/return-order/details", {"returnOrderNoList": numeros[i:i + 30]}) or []})
    return achados, devolucoes


def juntar_unidades(linhas: list[dict]) -> list[dict]:
    """O TikTok manda uma linha por unidade."""
    juntas: dict[tuple, dict] = {}
    for x in linhas:
        k = (x["sku"], x["nome"], x.get("variacao"))
        if k in juntas:
            juntas[k]["quantidade"] += 1
        else:
            juntas[k] = {**x, "quantidade": 1}
    return list(juntas.values())


MARKETPLACE_BR = "A2Q3Y263D00KWC"
AMAZON_PEDIDO = re.compile(r"70\d-\d{7}-\d{7}")


async def anuncios_do_pedido(pedido: str) -> list[dict]:
    """ASIN, SKU e quantidade de cada produto do pedido. Os dados do comprador são descartados."""
    d = await amazon_get(f"/orders/v0/orders/{pedido}/orderItems", {})
    return [{"asin": i["ASIN"], "sku": i.get("SellerSKU") or "", "nome": i.get("Title") or "", "quantidade": i.get("QuantityOrdered") or 1}
            for i in d.get("OrderItems") or [] if i.get("ASIN")]


def foto_ml(url: str | None) -> str | None:
    """A miniatura vem sem https e pequena: troca pelo endereço seguro, no tamanho de tela."""
    return re.sub(r"-I\.(jpg|webp)$", r"-O.\1", url.replace("http://", "https://", 1)) if url else None


async def foto_do_anuncio(item: str) -> str | None:
    d = await talvez(ml_get(f"/items/{item}", {"attributes": "id,thumbnail"}))
    return foto_ml((d or {}).get("thumbnail"))


def variacao_ml(item: dict) -> str:
    return ", ".join(f"{a['name']}: {a['value_name']}" for a in item.get("variation_attributes") or [] if a.get("name") and a.get("value_name"))


async def comprado(canal: str, pedido: str) -> list[dict]:
    """O que foi vendido no pedido, com foto e variação, para comparar com o que chegou. Os dados do comprador são descartados."""
    if canal == "Mercado Livre":
        d = await ml_get(f"/orders/{pedido}")
        return [{"sku": i["item"].get("seller_sku") or "", "nome": i["item"].get("title") or "", "variacao": variacao_ml(i["item"]),
                 "quantidade": i.get("quantity") or 1, "imagem": await foto_do_anuncio(i["item"]["id"])} for i in d.get("order_items") or []]
    if canal == "Shopee":
        d = await shopee_get("/api/v2/order/get_order_detail", {"order_sn_list": pedido, "response_optional_fields": "item_list"})
        return [{"sku": i.get("model_sku") or i.get("item_sku") or "", "nome": i.get("item_name") or "", "variacao": i.get("model_name") or "",
                 "quantidade": i.get("model_quantity_purchased") or 1, "imagem": ((i.get("image_info") or {}).get("image_url") or "").removesuffix("_tn") or None}
                for o in d.get("order_list") or [] for i in o.get("item_list") or []]
    if canal == tiktok.nome:
        return [{k: x[k] for k in ("sku", "nome", "variacao", "quantidade", "imagem")} for x in juntar_unidades((await itens_tiktok([pedido])).get(pedido) or [])]
    if canal.startswith("Amazon") and AMAZON_PEDIDO.fullmatch(pedido):
        return [{"sku": i["sku"], "nome": i["nome"], "variacao": "", "quantidade": i["quantidade"], "imagem": await talvez(foto_amazon(i["asin"]))}
                for i in await anuncios_do_pedido(pedido)]
    return []


async def foto_amazon(asin: str) -> str | None:
    d = await amazon_get(f"/catalog/2022-04-01/items/{asin}", {"marketplaceIds": MARKETPLACE_BR, "includedData": "images"})
    fotos = [i for m in d.get("images") or [] for i in m.get("images") or [] if i.get("variant") == "MAIN" and i.get("link")]
    return min(fotos, key=lambda i: abs((i.get("width") or 0) - 500))["link"] if fotos else None


# ---------- vendas: o denominador da taxa de devolução ----------

def dia_da_venda(v: datetime.datetime) -> datetime.date:
    return v.astimezone(BRT).date()


async def pedidos_ml(filtros: dict) -> list[dict]:
    """Todos os pedidos do filtro. A resposta traz o apelido do comprador, que não sai daqui."""
    eu, achados = await ml_get("/users/me", {"attributes": "id"}), []
    for pagina in range(200):
        r = await ml_get("/orders/search", {"seller": eu["id"], "sort": "date_asc", "limit": 50, "offset": pagina * 50, **filtros})
        achados += r.get("results") or []
        if len(achados) >= (r.get("paging") or {}).get("total", 0) or not r.get("results"):
            break
    return achados


async def vendas_ml(inicio: datetime.date) -> list[dict]:
    linhas = []
    for o in await pedidos_ml({"order.date_created.from": f"{inicio}T00:00:00.000-03:00"}):
        # a venda devolvida pode virar "cancelada" e continua contando; sai a que nem chegou a ser paga ou foi cancelada antes de ir
        pago = any(p.get("date_approved") for p in o.get("payments") or [])
        if not pago or (o.get("cancel_detail") or {}).get("group") in ("buyer", "seller", "internal", "fraud"):
            continue
        for i in o.get("order_items") or []:
            linhas.append({"dia": dia_da_venda(ts(o["date_created"])), "sku": i["item"].get("seller_sku") or "", "nome": i["item"].get("title") or "", "unidades": i.get("quantity") or 1})
    return linhas


async def vendas_shopee(inicio: datetime.date) -> list[dict]:
    linhas, fim = [], int(datetime.datetime.now(UTC).timestamp())
    de = int(datetime.datetime.combine(inicio, datetime.time(), BRT).timestamp())
    while de < fim:
        ate, cursor, numeros = min(de + 15 * 86400 - 1, fim), "", []
        for _ in range(300):
            r = await shopee_get("/api/v2/order/get_order_list", {"time_range_field": "create_time", "time_from": de, "time_to": ate, "page_size": 100, "cursor": cursor})
            numeros += [o["order_sn"] for o in r.get("order_list") or []]
            cursor = r.get("next_cursor") or ""
            if not r.get("more") or not cursor:
                break
        for i in range(0, len(numeros), 50):
            r = await shopee_get("/api/v2/order/get_order_detail", {"order_sn_list": ",".join(numeros[i:i + 50]), "response_optional_fields": "item_list"})
            for o in r.get("order_list") or []:
                if o.get("order_status") in ("UNPAID", "CANCELLED", "IN_CANCEL"):
                    continue
                linhas += [{"dia": dia_da_venda(ts(o["create_time"])), "sku": x.get("model_sku") or x.get("item_sku") or "", "nome": x.get("item_name") or "",
                            "unidades": x.get("model_quantity_purchased") or 1} for x in o.get("item_list") or []]
        de = ate + 1
    return linhas


RELATORIO_VENDAS = "GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL"


def vendas_amazon(linhas: list[dict]) -> list[dict]:
    return [{"dia": dia_da_venda(ts(x["purchase-date"])), "sku": x.get("sku") or "", "nome": x.get("product-name") or "", "unidades": int(x["quantity"])}
            for x in linhas if x.get("purchase-date") and x.get("order-status") != "Cancelled" and x.get("item-status") != "Cancelled" and (x.get("quantity") or "").isdigit() and int(x["quantity"])]


PERDAS = {"lost": "Perdida", "stolen": "Roubada", "damaged": "Danificada"}


async def perdidas_ml(inicio: datetime.date) -> list[dict]:
    """Vendas que o Mercado Livre deu como perdidas, roubadas ou danificadas no caminho até o comprador."""
    achadas = []
    for tipo in PERDAS:
        for o in await pedidos_ml({"shipping.substatus": tipo, "order.date_created.from": f"{inicio}T00:00:00.000-03:00"}):
            pagamentos, item = o.get("payments") or [], (o.get("order_items") or [{}])[0]
            achadas.append({"pedido": str(o["id"]), "tipo": tipo, "vendida_em": ts(o["date_created"]), "nome": (item.get("item") or {}).get("title") or "",
                            "sku": (item.get("item") or {}).get("seller_sku") or "", "quantidade": item.get("quantity") or 1, "anuncio": (item.get("item") or {}).get("id") or "",
                            "valor": o.get("total_amount") or 0, "reembolso": sum(float(p.get("transaction_amount_refunded") or 0) for p in pagamentos),
                            "coberta": any(p.get("status_detail") == "bpp_covered" for p in pagamentos)})
    return achadas


ORIGEM_AMAZON = {"RefundEventList": "", "GuaranteeClaimEventList": "Garantia de A a Z", "ChargebackEventList": "Compra contestada no cartão"}


async def reembolsos_amazon(desde: datetime.datetime) -> list[dict]:
    """Reembolsos lançados no extrato desde a data."""
    for tamanho in (100, 30, 10):
        try:
            return await _reembolsos_amazon(desde, tamanho)
        except CanalErro as e:
            if str(e) != "resposta ilegível" or tamanho == 10:  # resposta grande demais chega cortada
                raise
    return []


async def _reembolsos_amazon(desde: datetime.datetime, tamanho: int) -> list[dict]:
    achados: list[dict] = []
    params = {"PostedAfter": desde.strftime("%Y-%m-%dT%H:%M:%SZ"), "MaxResultsPerPage": str(tamanho)}
    for _ in range(2000):
        d = await amazon_get("/finances/v0/financialEvents", params)
        eventos = d.get("FinancialEvents") or {}
        for lista in ORIGEM_AMAZON:
            for ev in eventos.get(lista) or []:
                if ev.get("AmazonOrderId") and ev.get("PostedDate"):
                    achados.append({**ev, "origem": ORIGEM_AMAZON[lista]})
        if not d.get("NextToken"):
            return achados
        params = {"NextToken": d["NextToken"], "MaxResultsPerPage": str(tamanho)}
        await asyncio.sleep(PAUSA_AMAZON)
    raise CanalErro("extrato longo demais")


def tem_imposto(linhas: list[dict] | None) -> bool:
    return any(c.get("ChargeType") == "Tax" and float((c.get("ChargeAmount") or {}).get("CurrencyAmount") or 0) for c in linhas or [])


def falta_a_venda(ev: dict) -> bool:
    """O reembolso sem imposto não diz o canal: no Classic ele às vezes vem zerado também. Quem diz é a venda."""
    return bool(ev.get("SellerOrderId")) and any(not tem_imposto(i.get("ItemChargeAdjustmentList")) for i in ev.get("ShipmentItemAdjustmentList") or [])


async def skus_classic(pedido: str) -> list[str] | None:
    """Produtos do pedido vendidos pelo Classic, o único em que a venda separa o imposto. None = a venda não está no extrato."""
    d = await amazon_get(f"/finances/v0/orders/{pedido}/financialEvents", {})
    itens = [i for ev in (d.get("FinancialEvents") or {}).get("ShipmentEventList") or [] for i in ev.get("ShipmentItemList") or []]
    return sorted({i.get("SellerSKU") or "" for i in itens if tem_imposto(i.get("ItemChargeList"))}) if itens else None


def canal_do_reembolso(ev: dict, item: dict, classic=()) -> str:
    """No extrato, a venda com logística da Amazon traz SellerOrderId. classic = produtos do pedido vendidos pelo Classic."""
    if not ev.get("SellerOrderId"):
        return "Amazon envio próprio"
    return "Amazon FBA Classic" if tem_imposto(item.get("ItemChargeAdjustmentList")) or (item.get("SellerSKU") or "") in classic else "Amazon FBA Onsite"


def somar_reembolso(achados: dict, ev: dict, classic=()) -> None:
    """valor = o que voltou ao comprador; debito = o que saiu da Pliar, já com as tarifas que a Amazon devolveu."""
    def soma(linhas, campo):
        return sum(float((x.get(campo) or {}).get("CurrencyAmount") or 0) for x in linhas or [])
    for i in ev.get("ShipmentItemAdjustmentList") or []:
        # um mesmo pedido pode misturar Onsite e Classic
        r = achados.setdefault((ev["AmazonOrderId"], ev["PostedDate"], canal_do_reembolso(ev, i, classic)), {"valor": 0.0, "debito": 0.0, "itens": {}, "origem": ""})
        r["origem"] = ev.get("origem") or r["origem"]
        voltou = -soma(i.get("ItemChargeAdjustmentList"), "ChargeAmount") - soma(i.get("PromotionAdjustmentList"), "PromotionAmount")
        r["valor"] = round(r["valor"] + voltou, 2)
        r["debito"] = round(r["debito"] + voltou - soma(i.get("ItemFeeAdjustmentList"), "FeeAmount"), 2)
        sku = i.get("SellerSKU") or ""
        r["itens"][sku] = r["itens"].get(sku, 0) + int(i.get("QuantityShipped") or 0)


RELATORIO_CLASSIC = "GET_FBA_FULFILLMENT_CUSTOMER_RETURNS_DATA"
RELATORIO_AVALIACOES, RELATORIO_SAUDE = "GET_SELLER_FEEDBACK_DATA", "GET_V2_SELLER_PERFORMANCE_REPORT"
RELATORIO_PROPRIO = "GET_FLAT_FILE_RETURNS_DATA_BY_RETURN_DATE"


async def relatorio_amazon(tipo: str, depois_de: datetime.datetime | None, dias: int, ler=None) -> tuple[datetime.datetime, list[dict]] | None:
    """Relatório pronto mais novo que ainda não foi lido. Se nenhum foi pedido hoje, pede um, que fica para a próxima leitura.
    dias = 0 para o relatório que é um retrato do momento e não tem período."""
    agora = datetime.datetime.now(UTC)
    r = await amazon.ferramenta("listar_relatorios", {"tipos": [tipo]})
    if not isinstance(r, dict) or not isinstance(r.get("reports"), list):
        raise CanalErro("a Amazon não devolveu a lista de relatórios")
    # só servem os que cobrem o último mês; alguém pode ter pedido um menor
    pedidos = sorted((x for x in r["reports"] if ts(x["dataEndTime"]) - ts(x["dataStartTime"]) >= datetime.timedelta(days=min(dias, 28))),
                     key=lambda x: x["createdTime"], reverse=True)
    if not pedidos or ts(pedidos[0]["createdTime"]) < agora - datetime.timedelta(hours=20):
        await amazon.ferramenta("criar_relatorio", {"tipo": tipo, **({"data_inicio": (agora - datetime.timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                                      "data_fim": agora.strftime("%Y-%m-%dT%H:%M:%SZ")} if dias else {})})
    pronto = next((x for x in pedidos if x.get("processingStatus") == "DONE" and x.get("reportDocumentId")), None)
    if not pronto or (depois_de and ts(pronto["createdTime"]) <= depois_de):
        return None
    d = await amazon_get(f"/reports/2021-06-30/documents/{pronto['reportDocumentId']}", {})
    try:
        a = await amazon.http.get(d["url"])
    except (KeyError, httpx.HTTPError) as e:
        raise CanalErro(f"relatório não baixou ({type(e).__name__})") from e
    if a.status_code != 200:
        raise CanalErro(f"relatório não baixou ({a.status_code})")
    return ts(pronto["createdTime"]), (ler or linhas_amazon)(gzip.decompress(a.content) if d.get("compressionAlgorithm") == "GZIP" else a.content)


def linhas_amazon(bruto: bytes) -> list[dict]:
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("cp1252", "replace")
    return [{k: (v or "").strip() for k, v in linha.items() if k} for linha in csv.DictReader(io.StringIO(texto, newline=""), delimiter="\t", quoting=csv.QUOTE_NONE)]


def avaliacoes_amazon(bruto: bytes) -> list[dict]:
    """Avaliações do vendedor. O cabeçalho vem no idioma da conta, então vale a ordem das colunas; o e-mail fica de fora."""
    achadas = []
    for linha in linhas_amazon(bruto):
        v = list(linha.values())
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", v[0]) if len(v) >= 5 else None
        if m and v[1].isdigit() and AMAZON_PEDIDO.fullmatch(v[4]):
            achadas.append({"em": datetime.date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), int(m[2]), int(m[1])), "estrelas": int(v[1]), "texto": v[2], "pedido": v[4]})
    return achadas


def saude_amazon(bruto: bytes) -> list[dict]:
    """Situação da conta e pedidos com defeito (garantia de A a Z, compra contestada no cartão e avaliação negativa). Só a contagem: a Amazon não diz os pedidos."""
    d = json.loads(bruto.decode("utf-8-sig"))
    conta = next((x.get("status") for x in d.get("accountStatuses") or [] if x.get("marketplaceId") == MARKETPLACE_BR), "")
    m = next((x for x in d.get("performanceMetrics") or [] if x.get("marketplaceId") == MARKETPLACE_BR), {})
    linhas = []
    for tipo, nome in (("mfn", "Envio próprio"), ("afn", "FBA (Onsite e Classic)")):
        x = (m.get("orderDefectRate") or {}).get(tipo)
        if x:
            linhas.append({"nome": nome, "conta": conta, "garantia": x["claims"]["count"], "cartao": x["chargebacks"]["count"], "negativas": x["negativeFeedback"]["count"],
                           "com_defeito": x["orderWithDefects"]["count"], "pedidos": x["orderCount"], "taxa": x["rate"], "limite": x["targetValue"],
                           "de": x["reportingDateRange"]["reportingDateFrom"][:10], "ate": x["reportingDateRange"]["reportingDateTo"][:10]})
    return linhas


MESES = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def dia_amazon(v: str) -> datetime.datetime | None:
    """Data do relatório de envio próprio, como 14-Dec-2026."""
    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", v or "")
    return datetime.datetime(int(m[3]), MESES[m[2].title()], int(m[1]), 15, tzinfo=UTC) if m and m[2].title() in MESES else None


# ---------- normalização ----------

MOTIVO_AMAZON = {
    "UNWANTED_ITEM": ("arrependimento", "Arrependimento"), "NO_REASON_GIVEN": ("arrependimento", "Arrependimento"),
    "ORDERED_WRONG_ITEM": ("arrependimento", "Comprou errado"), "MISORDERED": ("arrependimento", "Comprou errado"),
    "FOUND_BETTER_PRICE": ("arrependimento", "Achou preço melhor"), "UNAUTHORIZED_PURCHASE": ("outro", "Compra não autorizada"),
    "SWITCHEROO": ("errado", "Recebeu item errado"), "NOT_AS_DESCRIBED": ("errado", "Diferente do anúncio"),
    "DEFECTIVE": ("defeito", "Produto com defeito"), "QUALITY_UNACCEPTABLE": ("defeito", "Qualidade abaixo do esperado"),
    "NOT_COMPATIBLE": ("arrependimento", "Não serviu"), "MISSING_PARTS": ("faltando", "Item ou peça faltando"),
    "DAMAGED_BY_FC": ("avariado", "Chegou avariado"), "DAMAGED_BY_CARRIER": ("avariado", "Chegou avariado"),
    "MISSED_ESTIMATED_DELIVERY": ("nao_recebido", "Chegou atrasado"), "NEVER_ARRIVED": ("nao_recebido", "Não recebeu o pedido"),
}


def motivo_amazon(codigo: str) -> tuple[str, str]:
    codigo = codigo.upper().removeprefix("CR-").removeprefix("AMZ-PG-")
    if codigo.startswith("UNDELIVERABLE"):
        return "nao_recebido", "Não foi entregue"
    return MOTIVO_AMAZON.get(codigo, ("outro", codigo.replace("_", " ").capitalize() or "Motivo não veio do canal"))


MOTIVO_SHOPEE = {
    "CHANGE_MIND": ("arrependimento", "Arrependimento"),
    "NOT_RECEIPT": ("nao_recebido", "Não recebeu o pedido"),
    "ITEM_MISSING": ("faltando", "Item ou peça faltando"),
    "WRONG_ITEM": ("errado", "Recebeu item errado"),
    "DAMAGED_OTHERS": ("avariado", "Chegou avariado"),
    "FUNCTIONAL_DMG": ("defeito", "Produto com defeito"),
}
MOTIVO_ML = {
    "PDD9939": ("arrependimento", "Arrependimento"),
    "PDD9944": ("errado", "Diferente do anúncio"),
    "PDD9946": ("avariado", "Chegou quebrado"),
    "PDD9952": ("faltando", "Faltam peças ou acessórios"),
    "PDD9947": ("avariado", "Embalagem danificada"),
}


def hora_shein(v: str | None) -> datetime.datetime | None:
    return datetime.datetime.fromisoformat(v.replace(" ", "T")).replace(tzinfo=PEQUIM) if v else None


# a Shein manda o motivo em inglês por extenso; a ordem importa
MOTIVO_SHEIN = (
    ("missing", ("faltando", "Item ou peça faltando")), ("not received", ("nao_recebido", "Não recebeu o pedido")), ("lost", ("nao_recebido", "Pacote perdido no transporte")),
    ("not match", ("errado", "Diferente do anúncio")), ("wrong", ("errado", "Recebeu item errado")), ("damaged packag", ("avariado", "Embalagem danificada")),
    ("damage", ("avariado", "Chegou avariado")), ("broken", ("avariado", "Chegou avariado")), ("quality", ("defeito", "Produto com defeito")), ("defect", ("defeito", "Produto com defeito")),
    ("late", ("nao_recebido", "Chegou atrasado")), ("size", ("arrependimento", "Não serviu")), ("fit", ("arrependimento", "Não serviu")), ("need", ("arrependimento", "Arrependimento")),
    ("like", ("arrependimento", "Arrependimento")), ("mind", ("arrependimento", "Arrependimento")), ("want", ("arrependimento", "Arrependimento")),
)
ETAPA_SHEIN = {1: "responder", 14: "responder", 15: "responder", 2: "analise", 3: "analise", 7: "analise", 10: "analise", 16: "analise",
               4: "caminho", 5: "caminho", 8: "caminho", 6: "chegou", 11: "sem_retorno", 13: "sem_retorno"}


def normaliza_shein(x: dict, dev: dict) -> dict:
    """Pós-venda da Shein. dev = a devolução ligada a ele, vazia quando é só reembolso."""
    situacao, volta = x.get("aftersalesOrderSubStatus"), bool(x.get("returnOrderNo"))
    envios = x.get("returnLogisticsInfo") or []
    codigos = [str(e.get("expressNo") or "") for e in envios] + [str(dev.get("platformExpressNo") or ""), str(dev.get("memberExpressNo") or "")]
    rastreio = next((c for c in codigos if c), "")
    assinado = any(e.get("returnPackageStatus") == 4 for e in envios) or bool(dev.get("sellerSignedTime"))
    if situacao in (11, 13):
        etapa = "sem_retorno"
    elif volta and dev.get("receiveType") == 2:
        etapa = "armazem"
    elif volta and assinado:
        etapa = "chegou"
    elif situacao in (9, 12):
        etapa = "reembolsada" if volta and rastreio and not any(e.get("returnPackageStatus") == 5 for e in envios) else "sem_retorno"
    else:
        etapa = ETAPA_SHEIN.get(situacao, "analise")
    prazo = hora_shein(x.get({14: "reissueEtaTime", 15: "uploadExpressEtaTime"}.get(situacao, "etaTime"))) if etapa == "responder" else None
    bens, devolvidos = x.get("goodsList") or [], dev.get("returnGoodsInfoList") or []
    razao = next((r.get("reason") or "" for g in bens for r in g.get("aftersalesReasonList") or []), "")
    grupo, motivo = next((m for parte, m in MOTIVO_SHEIN if parte in razao.lower()), ("outro", razao or "Outro motivo"))
    pedido, pedida = str(x.get("orderNo") or ""), x.get("applyInfo") or {}
    # o motivo em português vem com o grupo e o detalhe colados: "...da páginaO material..."
    em_portugues = next((re.sub(r"(?<=[a-zà-ú])(?=[A-ZÀ-Ú])", ". ", r.get("reason") or "") for g in devolvidos for r in g.get("returnReasonList") or [] if r.get("language") == "PT"), "")
    fotos = [i.get("link") for g in devolvidos for i in g.get("returnImageList") or [] if i.get("type") == 1] + [i.get("url") for i in pedida.get("buyerEvidences") or [] if i.get("type") == 1]
    fotos = ["https:" + u if u.startswith("//") else u for u in fotos if u]
    preco = sum(float(g.get("sellerCurrencyPrice") or 0) - float(g.get("sellerCurrencyStoreCouponPrice") or 0) - float(g.get("sellerCurrencyPromotionPrice") or 0) for g in devolvidos)
    return {
        "canal": shein.nome, "chave": x["aftersalesOrderNo"], "pedido": pedido,
        "codigos": [c.upper() for c in dict.fromkeys([*codigos, x.get("returnOrderNo") or "", x["aftersalesOrderNo"], pedido]) if c],
        "rastreio": rastreio, "grupo_motivo": grupo, "motivo": motivo, "texto_comprador": pedida.get("buyerRemark") or em_portugues,
        "situacao_canal": str(situacao or ""), "etapa": etapa, "valor": round(preco or float((x.get("costSummary") or {}).get("totalGoodsSettlePrice") or 0), 2),
        "prazo": prazo, "afeta_reputacao": None, "criada_em": hora_shein(x.get("requestTime")),
        "canal_em": hora_shein(dev.get("lastUpdateTime")) or hora_shein(x.get("requestTime")), "fotos_comprador": [u for u in dict.fromkeys(fotos) if u.startswith("https://")],
        "itens": [{k: i[k] for k in ("nome", "sku", "quantidade", "imagem")} for i in juntar_unidades(
            [{"nome": g.get("goodsTitle") or "", "sku": g.get("skuSn") or "", "imagem": g.get("goodsThumb")} for g in bens])],
    }


def caso_shein(x: dict, d: dict) -> dict:
    situacao, plano = x.get("aftersalesOrderSubStatus"), x.get("aftersalesResolutionPlan")
    fim, pago = situacao in (9, 11, 12, 13), situacao in (9, 12) and plano in (1, 2)
    return {"tipo": "reembolso" if d["etapa"] == "reembolsada" else "devolucao" if x.get("returnOrderNo") else "reclamacao",
            "caso": "encerrado" if fim else "aberto", "decisao": "comprador" if pago else "pliar" if fim and plano == 3 else "sem" if fim else "",
            "decidida_em": d["canal_em"] if fim else None, "reembolso": d["valor"] if pago else 0,
            "pago_por": "pliar" if pago and float((x.get("costSummary") or {}).get("totalGoodsSettlePrice") or 0) > 0 else None}


def recurso_shein(x: dict) -> datetime.datetime | None:
    """Até quando a Pliar pode recorrer do frete da devolução."""
    return hora_shein(x.get("freightAppealDeadline")) if x.get("freightAppealEligibility") == 1 else None


# o TikTok escreve o motivo com o momento do pedido na frente: ecom_order_delivered_refund_reason_missing_product
MOTIVO_TIKTOK = (
    ("package_lost", ("nao_recebido", "Pacote perdido no transporte")), ("package_dam", ("avariado", "Pacote danificado no transporte")),
    ("package_", ("nao_recebido", "Pacote não entregue")),
    ("missing", ("faltando", "Item ou peça faltando")), ("wrong", ("errado", "Recebeu item errado")),
    ("not_match", ("errado", "Diferente do anúncio")), ("damaged", ("avariado", "Chegou avariado")), ("defective", ("defeito", "Produto com defeito")),
    ("not_received", ("nao_recebido", "Não recebeu o pedido")), ("not_arrive", ("nao_recebido", "Chegou atrasado")), ("too_late", ("nao_recebido", "Chegou atrasado")),
    ("no_need", ("arrependimento", "Arrependimento")), ("no_longer_needed", ("arrependimento", "Arrependimento")), ("mistake", ("arrependimento", "Comprou errado")),
)


def motivo_tiktok(codigo: str, texto: str) -> tuple[str, str]:
    fim = codigo.split("reason_")[-1]
    return next((m for parte, m in MOTIVO_TIKTOK if parte in fim), ("outro", texto or "Outro motivo"))


def total_tiktok(x: dict) -> float:
    return float((x.get("refund_amount") or {}).get("refund_total") or 0)


def normaliza_tiktok(x: dict, registros: list[dict], vendidos: list[dict]) -> dict:
    """Devolução ou reembolso do TikTok. registros = histórico do caso; vendidos = itens do pedido, de onde vem o SKU."""
    situacao, volta = x.get("return_status") or "", x.get("return_type") != "REFUND"
    grupo, motivo = motivo_tiktok(x.get("return_reason") or "", x.get("return_reason_text") or "")
    rastreio, acoes = x.get("return_tracking_number") or "", x.get("seller_next_action_response") or []
    prazo = min((ts(a["deadline"]) for a in acoes if a.get("deadline")), default=None)
    if "CANCEL" in situacao or "REJECT" in situacao and not acoes:
        etapa, prazo = "sem_retorno", None
    elif "COMPLETE" in situacao or "SUCCESS" in situacao:
        # o TikTok só diz que o pacote foi entregue quando o prazo de conferir vence sem resposta
        entregue = any("DELIVERED" in (r.get("event") or "") for r in registros)
        etapa, prazo = "chegou" if entregue else "reembolsada" if volta and rastreio else "sem_retorno", None
    elif volta and ("SHIP" in situacao or rastreio):
        etapa = "caminho"
    elif acoes:
        etapa = "responder"
    else:
        etapa, prazo = "analise", None
    sku = {i["sku_id"]: i["sku"] for i in vendidos}
    pedido = str(x.get("order_id") or "")
    fotos = [i["url"] for r in registros if r.get("role") == "BUYER" for i in r.get("images") or [] if str(i.get("url")).startswith("https://")]
    return {
        "canal": tiktok.nome, "chave": str(x["return_id"]), "pedido": pedido, "codigos": [c for c in (rastreio.upper(), str(x["return_id"]), pedido) if c],
        "rastreio": rastreio, "grupo_motivo": grupo, "motivo": motivo,
        "texto_comprador": " / ".join(dict.fromkeys(r["note"].strip() for r in registros if r.get("role") == "BUYER" and (r.get("note") or "").strip())),
        "situacao_canal": situacao, "etapa": etapa, "valor": total_tiktok(x), "prazo": prazo, "afeta_reputacao": None,
        "criada_em": ts(x.get("create_time")), "canal_em": ts(x.get("update_time")), "fotos_comprador": list(dict.fromkeys(fotos)),
        "itens": [{k: i[k] for k in ("nome", "sku", "quantidade", "imagem")} for i in juntar_unidades(
            [{"nome": " ".join(p for p in (i.get("product_name"), "" if i.get("sku_name") in (None, "Padrão") else f"({i['sku_name']})") if p),
              "sku": sku.get(str(i.get("sku_id")), ""), "imagem": (i.get("product_image") or {}).get("url")} for i in x.get("return_line_items") or []])],
    }


def caso_tiktok(x: dict, etapa: str, registros: list[dict]) -> dict:
    situacao = x.get("return_status") or x.get("cancel_status") or ""
    pago = "COMPLETE" in situacao or "SUCCESS" in situacao
    fim = pago or etapa == "sem_retorno"
    volta = x.get("return_type") not in (None, "REFUND") and not (pago and etapa == "sem_retorno")
    return {"tipo": "reembolso" if etapa == "reembolsada" else "devolucao" if volta else "reclamacao",
            "caso": "encerrado" if fim else "aberto", "decisao": "comprador" if pago else "sem" if fim else "",
            "decidida_em": ts(x.get("update_time")) if fim else None,
            # no reembolso rápido o comprador recebe assim que posta, com o caso ainda aberto
            "reembolso": total_tiktok(x) if pago or any(r.get("event") == "REFUND_SUCCESS" for r in registros) else 0}


def cancelamento_tiktok(x: dict) -> dict:
    """Cancelamento com a mesma cara da devolução, para usar o mesmo caminho."""
    return {**x, "return_id": x["cancel_id"], "return_type": "REFUND", "return_status": x.get("cancel_status"), "return_reason": x.get("cancel_reason"),
            "return_reason_text": x.get("cancel_reason_text"), "return_line_items": x.get("cancel_line_items")}


SEM_RESPOSTA = "Reembolso aprovado sozinho: ninguém respondeu no prazo"


def percurso_tiktok(registros: list[dict]) -> dict:
    ultimo = registros[-1] if registros else {}
    vencido = any("APPLICATION_TIMEOUT" in (r.get("event") or "") for r in registros)
    # sem data de movimento: o TikTok não informa os passos do transporte, e o app acharia que o pacote está parado
    return {"postada_em": next((ts(r["create_time"]) for r in registros if r.get("event") == "BUYER_SHIPPED"), None), "previsao": None, "entregue_em": None,
            "movimento_em": None, "movimento": SEM_RESPOSTA if vencido else ultimo.get("description") or ""}


def contas_tiktok(extrato: dict) -> dict:
    """Quanto da venda foi desfeito para a Pliar e quanto o TikTok ajustou a favor dela."""
    linhas = extrato.get("statement_transactions") or []
    return {"debito": round(-sum(min(0.0, float(t.get("gross_sales_refund_amount") or 0)) for t in linhas), 2),
            "compensado": round(sum(max(0.0, float(t.get("adjustment_amount") or 0)) for t in linhas), 2)}


def ts(v) -> datetime.datetime | None:
    if not v:
        return None
    if isinstance(v, (int, float)):
        return datetime.datetime.fromtimestamp(v, UTC)
    return datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))


def normaliza_shopee(x: dict, entregue: bool = False) -> dict:
    grupo, motivo = MOTIVO_SHOPEE.get(x.get("reason") or "", ("outro", x.get("reason") or "Outro"))
    situacao = x.get("status") or ""
    rastreio = x.get("tracking_number") or ""
    # return_solution 1 = só reembolso, o produto não volta
    volta = bool(x.get("needs_logistics")) and x.get("return_solution") != 1
    prazo = ts(x.get("return_seller_due_date"))
    if situacao == "REQUESTED" and grupo == "nao_recebido":
        # quem decide é a Shopee: a tela não tem resposta do vendedor, e o due_date não é prazo da PLIAR
        etapa, prazo = "analise", None
    elif situacao == "REQUESTED" and not (volta and (rastreio or prazo)):
        # com o pacote já voltando, o due_date é só a janela para oferecer acordo: vale o prazo de conferir e contestar
        etapa, prazo = "responder", ts(x.get("due_date"))
    elif situacao == "CANCELLED" or not volta:
        etapa, prazo = "sem_retorno", None
    elif entregue:
        etapa = "chegou"
    else:
        etapa = "caminho"
    return {
        "canal": "Shopee", "chave": str(x["return_sn"]), "pedido": str(x.get("order_sn") or ""),
        "codigos": [c for c in (rastreio, str(x["return_sn"]), str(x.get("order_sn") or "")) if c],
        "rastreio": rastreio, "grupo_motivo": grupo, "motivo": motivo,
        "texto_comprador": x.get("text_reason") or "", "situacao_canal": situacao,
        "valor": x.get("refund_amount") or 0, "prazo": prazo, "etapa": etapa,
        "afeta_reputacao": None, "criada_em": ts(x.get("create_time")), "canal_em": ts(x.get("update_time")),
        "itens": [{"nome": i.get("name"), "sku": i.get("variation_sku") or i.get("item_sku") or "",
                   "quantidade": i.get("amount") or 1, "imagem": (i.get("images") or [None])[0]}
                  for i in x.get("item") or []],
        "fotos_comprador": [u for u in x.get("image") or [] if str(u).startswith("https://")],
    }


def acoes_vendedor(c: dict) -> list[dict]:
    return [a for p in c.get("players") or [] if p.get("role") == "respondent" for a in p.get("available_actions") or []]


def normaliza_ml(c: dict, retorno: dict | None, detalhe: dict | None, pedido: dict | None, reputacao: dict | None) -> dict:
    rid = c.get("reason_id") or ""
    grupo, motivo = MOTIVO_ML.get(rid, ("nao_recebido", "Não recebeu o pedido") if rid.startswith("PNR") else ("outro", "Outro motivo"))
    acoes = acoes_vendedor(c)
    prazo_rev = next((a.get("due_date") for a in acoes if a.get("action") == "return_review_ok"), None)
    prazo_out = min((a["due_date"] for a in acoes if a.get("due_date") and a.get("mandatory")), default=None)
    envios = [s for s in (retorno or {}).get("shipments") or []]
    para_ca = [s for s in envios if (s.get("destination") or {}).get("name") == "seller_address"]
    situacao = (retorno or {}).get("status") or c.get("status") or ""
    prazo = None
    if para_ca:
        entregue = any(s.get("status") == "delivered" for s in para_ca)
        morto = situacao in ("cancelled", "expired", "failed", "not_delivered")
        etapa = "chegou" if entregue else "sem_retorno" if morto else "caminho"
        prazo = ts(prazo_rev) if entregue else None
    elif envios:
        etapa = "armazem"
    elif c.get("status") == "opened" and prazo_out:
        etapa, prazo = "responder", ts(prazo_out)
    else:
        etapa = "sem_retorno"
    pedido = pedido or {}
    num = str(pedido.get("id") or c.get("resource_id") or "")
    codigos = [num, str(c["id"]), str(pedido.get("pack_id") or ""), str((pedido.get("shipping") or {}).get("id") or "")]
    for s in envios:
        codigos += [str(s.get("shipment_id") or ""), s.get("tracking_number") or ""]
    return {
        "canal": "Mercado Livre", "chave": str(c["id"]), "pedido": num,
        "codigos": [x for x in dict.fromkeys(codigos) if x],
        "rastreio": next((s.get("tracking_number") for s in envios if s.get("tracking_number")), "") or "",
        "grupo_motivo": grupo, "motivo": motivo, "texto_comprador": (detalhe or {}).get("problem") or "",
        "situacao_canal": situacao, "valor": pedido.get("total_amount") or 0, "prazo": prazo, "etapa": etapa,
        "afeta_reputacao": {"affected": True, "not_affected": False}.get((reputacao or {}).get("affects_reputation")),
        "criada_em": ts(c.get("date_created")), "canal_em": ts(c.get("last_updated")),
        "itens": [{"nome": (i.get("item") or {}).get("title"), "sku": (i.get("item") or {}).get("seller_sku") or "",
                   "quantidade": i.get("quantity") or 1, "imagem": None} for i in pedido.get("order_items") or []],
        "fotos_comprador": [],
    }


def caso_shopee(x: dict) -> dict:
    """A reclamação por trás da devolução: se ainda está aberta, como terminou e quanto voltou para o comprador."""
    situacao = x.get("status") or ""
    pago = situacao in ("ACCEPTED", "COMPLETED")
    fim = pago or situacao in ("CANCELLED", "CLOSED")
    return {"tipo": "devolucao" if x.get("needs_logistics") and x.get("return_solution") != 1 else "reclamacao",
            "caso": "encerrado" if fim else "aberto", "decisao": "comprador" if pago else "sem" if fim else "",
            "decidida_em": ts(x.get("update_time")) if fim else None, "reembolso": x.get("refund_amount") or 0 if pago else 0}


def contas_shopee(renda: dict) -> dict:
    """Quanto do reembolso saiu da Pliar e quanto a Shopee compensou, pelo extrato do pedido."""
    ajustes = [float(a.get("amount") or 0) for a in renda.get("order_adjustment") or []]
    debito = -min(0.0, float(renda.get("seller_return_refund") or 0)) - sum(a for a in ajustes if a < 0)
    return {"debito": round(debito, 2), "compensado": round(max(float(renda.get("seller_lost_compensation") or 0), sum(a for a in ajustes if a > 0)), 2)}


async def custo_no_canal(canal: str, pedido: str, chave: str) -> float | None:
    """Fretes e taxas que o canal cobrou da Pliar numa venda devolvida. None quando o canal não informa por aqui."""
    if canal == shein.nome:
        contas = next((x.get("costSummary") for x in await shein_ler("/open-api/after-sales-order/details", {"aftersalesOrderNos": [chave]}) or []), None) if shein.configurado else None
        return round(max(0.0, sum(float(contas.get(c) or 0) for c in ("totalReturnPerformance", "totalReturnExpense")) - float(contas.get("totalReturnFreightSubsidy") or 0)), 2) if contas else None
    if canal == "Shopee" and pedido:
        renda = (await shopee_get("/api/v2/payment/get_escrow_detail", {"order_sn": pedido})).get("order_income")
        if not renda or renda.get("escrow_amount_after_adjustment") is None:
            return None
        # resultado final do pedido: negativo = o que a Pliar ainda pagou depois de desfazer a venda.
        # a compensação sai da conta aqui, porque o app a mostra como valor recuperado
        return round(max(0.0, contas_shopee(renda)["compensado"] - float(renda["escrow_amount_after_adjustment"])), 2)
    if canal == "Mercado Livre" and chave.isdigit():
        r = await ml_get(f"/post-purchase/v1/claims/{chave}/charges/return-cost")
        return None if r.get("amount") is None else round(float(r["amount"]), 2)
    return None


async def custo_no_olist(sku: str) -> float | None:
    """Custo do produto no cadastro do Olist. Zerado conta como sem custo."""
    r = await olist_get("/produtos", {"codigo": sku, "limit": 5})
    precos = next((i.get("precos") or {} for i in r.get("itens") or [] if (i.get("sku") or "").lower() == sku.lower()), {})
    return float(precos.get("precoCustoMedio") or precos.get("precoCusto") or 0) or None


def caso_ml(c: dict, pedido: dict | None = None, retorno: dict | None = None) -> dict:
    """Decisão da reclamação. Quando os dois lados são beneficiados, o Mercado Livre cobre o reembolso (pagamento "bpp_covered")."""
    fim, res = c.get("status") == "closed", c.get("resolution") or {}
    ganhou = set(res.get("benefited") or [])
    decisao = "" if not fim else "canal" if len(ganhou) > 1 else "comprador" if "complainant" in ganhou else "pliar" if ganhou else "sem"
    pagamentos = (pedido or {}).get("payments") or []
    reembolso = sum(float(p.get("transaction_amount_refunded") or 0) for p in pagamentos) if pagamentos else None
    if reembolso and any(p.get("status_detail") == "bpp_covered" for p in pagamentos):
        decisao = decisao and "canal"
    return {"tipo": "devolucao" if c.get("type") == "returns" or (retorno or {}).get("shipments") else "reclamacao",
            "caso": "encerrado" if fim else "aberto", "decisao": decisao, "decidida_em": ts(res.get("date_created")) if fim else None,
            "reembolso": reembolso, "pago_por": "canal" if decisao == "canal" else "pliar"}


def percurso_shopee(t: dict) -> dict:
    """Postagem, previsão e último movimento da volta."""
    ev = [(e["update_time"], (e.get("tracking_description") or "").strip()) for e in t.get("tracking_info") or [] if e.get("update_time")]
    ev = sorted((e for e in ev if not e[1].startswith("Aguardando postagem")), reverse=True)
    situacao, em = t.get("reverse_logistics_status") or "", t.get("reverse_logistics_update_time")
    postou = situacao in ("LOGISTICS_PICKUP_DONE", "LOGISTICS_DELIVERY_DONE") or bool(ev)
    return {"postada_em": ts(ev[-1][0] if ev else em) if postou else None, "previsao": ts(t.get("estimated_delivery_date_max")),
            "entregue_em": ts(em or (ev and ev[0][0])) if situacao == "LOGISTICS_DELIVERY_DONE" else None,
            "movimento_em": ts(ev[0][0]) if ev else None, "movimento": ev[0][1][:300] if ev else ""}


def percurso_ml(historia: dict, prazo: dict) -> dict:
    datas = historia.get("date_history") or {}
    dia = ts((prazo.get("estimated_delivery_time") or {}).get("date"))
    # a previsão vem como a meia-noite do dia: vale até o fim dele
    return {"postada_em": ts(datas.get("date_shipped")), "previsao": dia + datetime.timedelta(hours=23, minutes=59) if dia else None,
            "entregue_em": ts(datas.get("date_delivered")), "movimento_em": None, "movimento": ""}


def valor(v: str | None) -> float:
    try:
        return float((v or "").replace(",", ""))
    except ValueError:
        return 0.0


async def talvez(coro):
    """Dado complementar: se falhar, segue sem ele."""
    try:
        return await coro
    except CanalErro:
        return None


def canal_olist(x: dict) -> str:
    nome = (x.get("ecommerce") or {}).get("nome") or ""
    return "Amazon envio próprio" if nome == "Amazon" else nome


async def pedido_de_venda(pedido: str) -> dict | None:
    """Venda sem nota no Olist (no FBA Classic quem emite é a Amazon): usa os itens do pedido."""
    r = await olist_get("/pedidos", {"numeroPedidoEcommerce": pedido, "limit": 1})
    achado = next((p for p in r.get("itens") or [] if (p.get("ecommerce") or {}).get("numeroPedidoEcommerce") == pedido), None)
    if not achado:
        return None
    p = await olist_get(f"/pedidos/{achado['id']}")
    return {
        "id": None, "numero": "", "chave": "", "data": achado.get("dataCriacao"), "valor": float(achado.get("valor") or 0),
        "canal": canal_olist(achado),
        "pecas": [{"codigo": (i.get("produto") or {}).get("sku") or "", "nome": (i.get("produto") or {}).get("descricao") or "",
                   "quantidade": i.get("quantidade") or 1} for i in p.get("itens") or []],
    }


async def venda_ml(pedido: str) -> dict:
    """Carrinho e tipo de envio do pedido. No carrinho, o Olist guarda a venda pelo número do carrinho e faz uma nota só."""
    o = await ml_get(f"/orders/{pedido}")
    carrinho, envio = str(o.get("pack_id") or ""), (o.get("shipping") or {}).get("id")
    irmaos = len((await ml_get(f"/packs/{carrinho}")).get("orders") or []) if carrinho else 1
    e = await ml_get(f"/shipments/{envio}") if envio else {}
    return {"carrinho": carrinho, "pedidos": irmaos, "full": "fulfillment" in (e.get("logistic_type"), (e.get("logistic") or {}).get("type"))}


def cfops(nota: dict) -> set[str]:
    return {str(i.get("cfop") or "") for i in nota.get("itens") or []} - {""}


async def nota_de_venda(pedido: str, canal: str = "", reembolso: float = 0) -> dict | None:
    """Nota de venda e peças do pedido no Olist. Não devolve dados do comprador."""
    r = await olist_get("/notas", {"numeroPedidoEcommerce": pedido, "limit": 20})
    # 59xx e 69xx são remessa, retorno de depósito e outras saídas, não venda
    notas = [n for n in r.get("itens") or [] if n.get("tipo") == "S" and not any(c[:2] in ("59", "69") for c in cfops(n))]
    if not notas:
        return await pedido_de_venda(pedido)
    # O pedido da Amazon pode ter várias notas, de canais diferentes: vale a do canal pedido e, no reembolso, a de valor mais próximo.
    # Sem canal, o Classic fica por último, porque o produto dele não passa pela bancada.
    n = min(notas, key=lambda n: (canal_olist(n) != canal if canal else canal_olist(n) == "Amazon FBA Classic",
                                  abs(float(n.get("valor") or 0) - reembolso) if reembolso else 0))
    return {
        "id": n.get("id"), "numero": str(n.get("numero") or ""), "chave": n.get("chaveAcesso") or "",
        "data": n.get("dataEmissao"), "valor": n.get("valor") or 0,
        "canal": canal_olist(n),
        "pecas": [{"codigo": i.get("codigo") or "", "nome": i.get("descricao") or "",
                   "quantidade": i.get("quantidade") or 1} for i in n.get("itens") or []],
    }


# ---------- notas de devolução ----------
# Padrão das notas já emitidas pela PLIAR no Olist: entrada, finalidade 4, sem frete, mesmo cliente, itens, preços e
# desconto da nota de venda, que vai referenciada nas observações.

NATUREZA_DEVOLUCAO = "Devolução de venda de mercadorias de terceiros"
SITUACAO_NOTA = {"1": "Pendente", "2": "Emitida", "3": "Cancelada", "4": "Aguardando a Sefaz", "5": "Rejeitada", "6": "Autorizada",
                 "7": "Autorizada", "8": "Registrada", "9": "Aguardando a Sefaz", "10": "Denegada"}


# Devolução de venda feita por cliente. A nota que a Amazon emite em toda venda do FBA (retorno do estoque que fica no armazém dela)
# usa outros CFOPs, como 1907, 2907, 1949 e 2949, e não é devolução.
CFOP_DEVOLUCAO = {"1201", "1202", "1410", "1411", "2201", "2202", "2410", "2411"}
CNPJ_AMAZON = "15436940"
CNPJ_PLIAR = "51952725000110"


def devolucao_de_cliente(n: dict) -> bool:
    cnpj = re.sub(r"\D", "", (n.get("cliente") or {}).get("cpfCnpj") or "")
    return cfops(n) <= CFOP_DEVOLUCAO and not (len(cnpj) == 14 and cnpj.startswith(CNPJ_AMAZON))


async def notas_de_devolucao(inicio: datetime.date, fim: datetime.date, conhecidas=()) -> list[dict]:
    """Notas de devolução de venda do período. Janelas longas dão timeout no Olist: usar até 10 dias."""
    achadas, pular = [], 0
    while True:
        r = await olist_sem_pressa("/notas", {"tipo": "E", "dataInicial": inicio.isoformat(), "dataFinal": fim.isoformat(), "limit": 40, "offset": pular})
        itens = r.get("itens") or []
        achadas += [{"id": n["id"], "numero": str(n.get("numero") or ""), "situacao": str(n.get("situacao") or ""),
                     "emitida_em": n.get("dataEmissao") or None, "valor": n.get("valor") or 0, "de_cliente": devolucao_de_cliente(n)}
                    for n in itens if (n.get("origem") or {}).get("tipo") == "devolucao" or n["id"] in conhecidas]
        pular += 40
        if len(itens) < 40:
            return achadas


async def notas_de_entrada(inicio: datetime.date, fim: datetime.date) -> list[dict]:
    """Todas as notas de entrada do período, sem os dados do comprador ou do fornecedor."""
    achadas, pular = [], 0
    while True:
        r = await olist_sem_pressa("/notas", {"tipo": "E", "dataInicial": inicio.isoformat(), "dataFinal": fim.isoformat(), "limit": 40, "offset": pular})
        itens = r.get("itens") or []
        for n in itens:
            chave, cnpj = n.get("chaveAcesso") or "", re.sub(r"\D", "", (n.get("cliente") or {}).get("cpfCnpj") or "")
            achadas.append({"id": n["id"], "numero": str(n.get("numero") or ""), "serie": str(n.get("serie") or ""), "data": n.get("dataEmissao") or "",
                            "situacao": SITUACAO_NOTA.get(str(n.get("situacao") or ""), str(n.get("situacao"))), "origem": (n.get("origem") or {}).get("tipo") or "nenhuma",
                            "emitente": "sem chave" if len(chave) != 44 else "Pliar" if chave[6:20] == CNPJ_PLIAR else "Amazon" if chave[6:14] == CNPJ_AMAZON else "outra empresa",
                            "cfops": "+".join(sorted(cfops(n))) or "vazio", "valor": float(n.get("valor") or 0),
                            "destinatario": "pessoa" if len(cnpj) == 11 else "Amazon" if cnpj.startswith(CNPJ_AMAZON) else "Pliar" if cnpj == CNPJ_PLIAR else "empresa" if cnpj else "vazio",
                            "devolucao": (n.get("origem") or {}).get("tipo") == "devolucao" or bool(cfops(n) & CFOP_DEVOLUCAO)})
        pular += 40
        if len(itens) < 40:
            return achadas


async def venda_referenciada(id_nota: int) -> tuple[str, str, str, str]:
    """Chave, pedido, canal e número da nota de venda citada na nota de devolução."""
    chave = re.search(r"(?<!\d)\d{44}(?!\d)", (await olist_sem_pressa(f"/notas/{id_nota}")).get("observacoes") or "")
    if not chave:
        return "", "", "", ""
    r = await olist_sem_pressa("/notas", {"tipo": "S", "numero": int(chave[0][25:34]), "limit": 5})
    v = next((n for n in r.get("itens") or [] if n.get("chaveAcesso") == chave[0]), {})
    return chave[0], str((v.get("ecommerce") or {}).get("numeroPedidoEcommerce") or ""), canal_olist(v), str(v.get("numero") or int(chave[0][25:34]))


async def venda_da_devolucao(id_nota: int) -> tuple[str, str]:
    """Chave da nota de venda referenciada e o número do pedido dela."""
    obs = (await olist_sem_pressa(f"/notas/{id_nota}")).get("observacoes") or ""
    chave = re.search(r"(?<!\d)\d{44}(?!\d)", obs)
    if not chave:
        return "", ""
    numero = int(chave[0][25:34])  # posições do número dentro da chave da NF-e
    r = await olist_sem_pressa("/notas", {"tipo": "S", "numero": numero, "limit": 5})
    venda = next((n for n in r.get("itens") or [] if n.get("chaveAcesso") == chave[0]), {})
    return chave[0], str((venda.get("ecommerce") or {}).get("numeroPedidoEcommerce") or "")


async def pedido_da_chave(chave: str) -> str:
    """Pedido da venda cuja chave de NF-e está impressa na etiqueta."""
    r = await olist_get("/notas", {"tipo": "S", "numero": int(chave[25:34]), "limit": 5})
    venda = next((n for n in r.get("itens") or [] if n.get("chaveAcesso") == chave), {})
    return str((venda.get("ecommerce") or {}).get("numeroPedidoEcommerce") or "")


async def rascunho_devolucao(id_venda: int, faltando: list[dict]) -> dict:
    """Nota de devolução montada para conferência. Não cria nada no Olist e não devolve dados do comprador."""
    return montar_devolucao(await olist_get(f"/notas/{id_venda}"), faltando)


def montar_devolucao(v: dict, faltando: list[dict]) -> dict:
    falta = {}
    for f in faltando:
        falta[f["codigo"], f["nome"]] = falta.get((f["codigo"], f["nome"]), 0) + f["quantidade"]
    itens, avisos, impede = [], [], []
    for i in v.get("itens") or []:
        chave = (i.get("codigo") or "", i.get("descricao") or "")
        vendida = float(i.get("quantidade") or 0)
        tirar = min(vendida, falta.get(chave, 0))
        if tirar:
            falta[chave] -= tirar
        if vendida - tirar <= 0:
            continue
        cfop = str(i.get("cfop") or "")
        itens.append({"codigo": chave[0], "nome": chave[1], "ncm": i.get("ncm") or "", "quantidade": vendida - tirar,
                      "valor_unitario": float(i.get("valorUnitario") or 0), "total": round((vendida - tirar) * float(i.get("valorUnitario") or 0), 2),
                      "cfop": {"6": "2202", "5": "1202"}.get(cfop[:1], "")})
        if cfop[1:] in ("105", "106"):
            impede.append("Esta venda saiu do armazém do canal (FBA Classic ou Full). A nota de devolução dela não é feita por aqui.")
        elif not itens[-1]["cfop"] or cfop[1:2] == "9":
            impede.append(f"A venda saiu com CFOP {cfop or 'vazio'}. Faça esta nota pelo Olist.")
        elif cfop not in ("6108", "6102", "5102"):
            avisos.append(f"A venda saiu com CFOP {cfop or 'vazio'}, fora do padrão. Confirme com o contador.")
    if any(n > 0 for n in falta.values()):
        impede.append("Uma peça marcada como faltando não foi encontrada na nota de venda. Confira as quantidades.")
    produtos = round(sum(i["total"] for i in itens), 2)
    vendidos = float(v.get("valorProdutos") or 0)
    desconto = round(float(v.get("valorDesconto") or 0) * (produtos / vendidos if vendidos else 0), 2)
    if vendidos and produtos < vendidos:
        avisos.append("Devolução parcial: entram só as peças que voltaram, com o desconto proporcional.")
    if float(v.get("valorFrete") or 0) or float(v.get("valorOutras") or 0):
        avisos.append("A venda cobrou frete ou outras despesas, que não entram aqui. Confirme com o contador.")
    if str(v.get("situacao")) not in ("6", "7"):
        impede.append("A nota de venda não está autorizada, então não dá para referenciar.")
    if not itens:
        impede.append("Nenhuma peça da nota de venda voltou.")
    return {"natureza": NATUREZA_DEVOLUCAO, "finalidade": "Devolução de mercadoria (4)", "frete": "Sem frete",
            "venda": {"numero": str(v.get("numero") or ""), "data": v.get("dataEmissao"), "chave": v.get("chaveAcesso") or ""},
            "itens": itens, "produtos": produtos, "desconto": desconto, "total": round(produtos - desconto, 2), "avisos": list(dict.fromkeys(avisos)), "impede": list(dict.fromkeys(impede))}


# A API v3 do Olist transmite nota, mas não cria nota de devolução. Só a criação passa pela v2, que tem chave própria.
ID_NATUREZA_DEVOLUCAO = int(os.environ.get("ID_NATUREZA_DEVOLUCAO", "761032311"))
OLIST_V2_URL = os.environ.get("OLIST_V2_URL", "https://api.tiny.com.br/api2").rstrip("/")
OLIST_V2_TOKEN = os.environ.get("OLIST_API_V2_TOKEN", "").strip().strip("\"'")


async def conferir_chave_v2() -> dict:
    """Só leitura: diz se o Olist aceita a chave e de que CNPJ ela é."""
    async def ler(servico: str) -> dict:
        r = None
        try:
            async with httpx.AsyncClient(timeout=30) as http:
                r = await http.post(f"{OLIST_V2_URL}/{servico}.php", data={"token": OLIST_V2_TOKEN, "formato": "json"})
            return r.json()["retorno"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            # só o tipo do erro: a mensagem pode trazer o que foi enviado
            print(f"Olist v2 {servico}: {type(e).__name__}, HTTP {r.status_code if r is not None else 'sem resposta'}", flush=True)
            raise CanalErro("o Olist não respondeu") from None
    conta = await ler("info")
    if conta.get("status") != "OK":
        erros = [str(e.get("erro") if isinstance(e, dict) else e) for e in conta.get("erros") or []]
        return {"aceita": False, "motivo": "; ".join(erros)[:200] or f"erro {conta.get('codigo_erro')}"}
    return {"aceita": True, "cnpj": re.sub(r"\D", "", str((conta.get("conta") or {}).get("cnpj_cpf") or ""))}


def formato_da_chave() -> str:
    """Pista para achar a chave errada sem mostrar nenhum pedaço dela."""
    t = OLIST_V2_TOKEN
    tipo = ("identificador de aplicativo da API v3" if t.lower().startswith("tiny-api") else "token temporário da API v3" if t.startswith("eyJ")
            else "endereço de site" if "://" in t else "só números" if t.isdigit() else "hexadecimal" if re.fullmatch(r"[0-9a-fA-F]+", t)
            else "letras e números" if t.isalnum() else "com outros símbolos")
    iguais = [n for n in ("OLIST_MCP_TOKEN", "SHOPEE_MCP_TOKEN", "ML_MCP_TOKEN", "CODIGO_INICIAL") if t and t == limpar_token(os.environ.get(n, ""))]
    return f"{len(t)} caracteres, {tipo}, espaço ou quebra no meio={bool(re.search(r'[\s]', t))}, letras fora do padrão={not t.isascii()}, igual a {iguais or 'nenhuma outra'}"


class SemResposta(CanalErro):
    """O pedido de criação saiu e não houve resposta clara: a nota pode ou não existir."""


async def origens_da_venda(id_nota: int) -> dict:
    """Origem fiscal de cada item, como saiu na venda. Sem ela o Olist não transmite item cujo cadastro foi excluído."""
    xml = (await olist_get(f"/notas/{id_nota}/xml", None, (3, 10))).get("xmlNfe") or ""
    return {html.unescape(m[1]): m[2] for m in re.finditer(r"<det .*?<cProd>(.*?)</cProd>.*?<orig>(\d)</orig>.*?</det>", xml, re.S)}


def dados_da_nota(v: dict, r: dict, origens: dict) -> dict:
    """Nota no formato da API v2: mesmo cliente, itens e preços da venda, que vai referenciada."""
    cli = v.get("cliente") or {}
    end = cli.get("endereco") or {}
    if not isinstance(end, dict):
        end = {}
    por_codigo = {(i.get("codigo") or "", i.get("descricao") or ""): i for i in v.get("itens") or []}
    itens = []
    for i in r["itens"]:
        o = por_codigo[i["codigo"], i["nome"]]
        itens.append({"item": {k: x for k, x in {
            "id_produto": o.get("idProduto"), "codigo": i["codigo"], "descricao": i["nome"], "unidade": o.get("unidade") or "UN", "ncm": i["ncm"], "origem": origens.get(i["codigo"], ""),
            "quantidade": f"{i['quantidade']:g}", "valor_unitario": str(i["valor_unitario"]), "tipo": "P"}.items() if x}})
    data = "/".join(reversed((r["venda"]["data"] or "").split("-")))
    return {"nota_fiscal": {
        "tipo": "E", "finalidade": 4, "id_natureza_operacao": ID_NATUREZA_DEVOLUCAO, "natureza_operacao": NATUREZA_DEVOLUCAO[:50],
        "refNFe": r["venda"]["chave"], "obs": f"Ref. NF-e {r['venda']['numero']} de {data}, chave {r['venda']['chave']}",
        "cliente": {k: x for k, x in {
            "codigo": cli.get("codigo"), "nome": cli.get("nome"), "tipo_pessoa": cli.get("tipoPessoa"), "cpf_cnpj": cli.get("cpfCnpj"),
            "ie": cli.get("inscricaoEstadual"), "endereco": end.get("endereco"), "numero": end.get("numero"), "complemento": end.get("complemento"),
            "bairro": end.get("bairro"), "cep": end.get("cep"), "cidade": end.get("municipio"), "uf": end.get("uf"), "atualizar_cliente": "N"}.items() if x},
        "itens": itens, "frete_por_conta": "S", "valor_frete": "0.00", "valor_desconto": f"{r['desconto']:.2f}"}}


async def criar_devolucao(v: dict, r: dict) -> int:
    """Cria a nota pendente no Olist e devolve o id. Nunca repete sozinha, para não duplicar."""
    origens = await origens_da_venda(v["id"])
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            resp = await http.post(f"{OLIST_V2_URL}/nota.fiscal.incluir.php", data={
                "token": OLIST_V2_TOKEN, "formato": "json", "nota": json.dumps(dados_da_nota(v, r, origens), ensure_ascii=False)})
        ret = resp.json()["retorno"]
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise CanalErro("sem conexão com o Olist") from None
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise SemResposta("sem resposta clara") from None
    regs = ret.get("registros") or []
    regs = [(x.get("registro") or x) for x in (regs if isinstance(regs, list) else [regs])]
    reg = regs[0] if regs else {}
    if ret.get("status") == "OK" and reg.get("id"):
        return int(reg["id"])
    if ret.get("status") == "Erro":
        erros = [str(e.get("erro") if isinstance(e, dict) else e) for x in (ret, reg) for e in x.get("erros") or []]
        raise CanalErro("; ".join(dict.fromkeys(erros))[:300] or f"erro {ret.get('codigo_erro')}")
    raise SemResposta("sem resposta clara")


def diferencas(n: dict, v: dict, r: dict) -> list[str]:
    """Compara a nota criada com a que foi conferida na tela. Qualquer diferença impede a transmissão."""
    def digitos(x):
        return re.sub(r"\D", "", str(((x.get("cliente") or {}).get("cpfCnpj")) or ""))

    def pecas(itens, cfop):
        return sorted((i.get("codigo") or "", round(float(i.get("quantidade") or 0), 3), round(float(i.get(cfop) or 0), 2), str(i.get("cfop") or "")) for i in itens)
    testes = [("tipo", str(n.get("tipo")) == "E"), ("finalidade", str(n.get("finalidade")) == "4"),
              ("natureza", str(n.get("idNaturezaOperacao")) == str(ID_NATUREZA_DEVOLUCAO)), ("cliente", bool(digitos(n)) and digitos(n) == digitos(v)),
              ("itens, preços ou CFOP", pecas(n.get("itens") or [], "valorUnitario") == pecas(r["itens"], "valor_unitario")),
              ("valor total", abs(float(n.get("valor") or 0) - r["total"]) < 0.011), ("chave da venda", r["venda"]["chave"] in (n.get("observacoes") or ""))]
    return [nome for nome, certo in testes if not certo]


def impostos_do_xml(xml: str) -> dict:
    """Totais e itens fiscais de uma NF-e. Nada do comprador sai daqui."""
    def um(tag, onde):
        m = re.search(rf"<{tag}>(.*?)</{tag}>", onde, re.S)
        return html.unescape(m[1]) if m else ""

    def num(tag, onde):
        return round(float(um(tag, onde) or 0), 2)
    total = um("ICMSTot", xml)
    itens = []
    for det in re.findall(r"<det .*?</det>", xml, re.S):
        icms, ipi = um("ICMS", det), um("IPI", det)
        itens.append((um("cProd", det), float(um("qCom", det) or 0), num("vProd", det), num("vDesc", det), um("CST", icms), num("vBC", icms), float(um("pICMS", icms) or 0), num("vICMS", icms), num("vIPI", ipi)))
    return {"numero": um("nNF", xml), "refs": set(re.findall(r"<(?:refNFe|chaveAcesso)>(\d{44})<", xml)), "chave": um("chNFe", xml), "hora": um("dhRecbto", xml), "status": um("cStat", um("infProt", xml) or xml[xml.find("<infProt"):]),
            "itens": sorted(itens), **{t: num(t, total) for t in ("vNF", "vBC", "vICMS", "vIPI", "vICMSUFDest", "vPIS", "vCOFINS")}}


async def achar_devolucao(chave: str, total: float) -> dict | None:
    """Nota de entrada recente que já referencia esta venda, feita pelo app ou direto no Olist."""
    hoje = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).date()
    pular = 0
    while True:
        r = await olist_get("/notas", {"tipo": "E", "dataInicial": (hoje - datetime.timedelta(days=3)).isoformat(), "dataFinal": hoje.isoformat(), "limit": 40, "offset": pular}, (3, 10))
        itens = r.get("itens") or []
        for x in itens:
            if str(x.get("situacao")) != "3" and abs(float(x.get("valor") or 0) - total) < 0.011:
                n = await olist_get(f"/notas/{x['id']}", None, (3, 10))
                if chave in (n.get("observacoes") or ""):
                    return n
        pular += 40
        if len(itens) < 40:
            return None


async def transmitir(id_nota: int) -> dict:
    """Envia a nota à Sefaz e devolve como ela ficou no Olist."""
    d = await olist.ferramenta("chamar_api_tiny", {"metodo": "POST", "caminho": f"/notas/{id_nota}/emitir", "corpo": {"enviarEmail": False}})
    recusa = ""
    if d.get("erro"):
        det = d.get("detalhe") or d.get("status")
        recusa = "; ".join([str(det["mensagem"]), *(str(x.get("mensagem") or x) for x in det.get("detalhes") or [] if x)])[:300] \
            if isinstance(det, dict) and det.get("mensagem") else str(det)[:300]
    elif "<erro>" in str(d.get("xml")):  # o Olist barrou antes da Sefaz e a nota segue pendente
        recusa = " ".join(re.sub(r"<[^>]+>", "", html.unescape(m)).strip() for m in re.findall(r"<erro>(.*?)</erro>", d["xml"], re.S))[:300]
    for espera in (2, 4, 6):
        await asyncio.sleep(espera)
        n = await olist_get(f"/notas/{id_nota}", None, (3, 10))
        if str(n.get("situacao")) not in ("1", "4", "9") or recusa:
            break
    return {"numero": str(n.get("numero") or ""), "situacao": str(n.get("situacao") or ""), "recusa": recusa}


async def saldo_geral(produto) -> float | None:
    e = await talvez(olist_get(f"/estoque/{produto}")) if produto else None
    return next((float(x.get("saldo") or 0) for x in (e or {}).get("depositos") or [] if x.get("nome") == "Geral"), None)


async def lancar_estoque(id_nota: int) -> str:
    """Dá entrada no estoque pela nota. Chama uma vez só: sem resposta clara vira SemResposta, para ninguém lançar em dobro.
    Devolve '' se lançou, ou o motivo da recusa do Olist."""
    try:
        d = await olist.ferramenta("chamar_api_tiny", {"metodo": "POST", "caminho": f"/notas/{id_nota}/lancar-estoque"}, uma_vez=True)
    except CanalErro as e:
        raise SemResposta(str(e)) from None
    if not (isinstance(d, dict) and d.get("erro")):
        return ""
    status = d.get("status")
    if status == 429:
        raise CanalErro("erro 429")
    if not isinstance(status, int) or status >= 500 or status == 408:
        raise SemResposta(f"erro {status}")
    det = d.get("detalhe")
    return str(det.get("mensagem") if isinstance(det, dict) and det.get("mensagem") else det or f"erro {status}")[:300]
