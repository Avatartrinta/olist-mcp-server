"""Checkout de kit com uma bipagem (PLIAR).

Tela para a bancada de expedição: o operador bipa o pedido, bipa o EAN do kit
pronto (uma vez por kit) e o app:
  1. confere que os itens do pedido (que chegam desmembrados em peças) batem
     com a composição do kit cadastrado no Olist;
  2. marca a separação do pedido como "Embalada" no Olist;
  3. coloca a nota no agrupamento de expedição do dia daquela forma de envio
     (ou cria um) e busca a etiqueta do marketplace para imprimir.

Nada muda na nota fiscal (continua item por item) nem no estoque (continua
baixando por componente): o app só substitui a bipagem peça por peça.

Rotas (todas sob /kit, protegidas por CHECKOUT_KEY):
  GET  /kit                 tela
  POST /kit/api/pedido      {codigo}  -> o que precisa ser bipado
  POST /kit/api/concluir    {idPedido, idSeparacao, operador, bipes}
  POST /kit/api/etiqueta    {idPedido} -> reimprimir etiqueta
  GET  /kit/api/resumo      contagem do dia por operador
"""

from __future__ import annotations

import asyncio
import base64
import datetime
import io
import zipfile
import json
import os
import re
import secrets
import time
from pathlib import Path

import httpx
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

CHECKOUT_KEY = os.environ.get("CHECKOUT_KEY", "")
# IDs dos produtos tipo K (kits) liberados para checkout de uma bipagem.
# Padrão: Kit 7 Branco/Preto (KIT-052-BR/PT), KIT-057-PT, KIT-065-2 e KIT06-OR-PMG-1/2. Kit sem EAN é bipado pelo SKU (Code128).
KIT_IDS = [
    int(x)
    for x in os.environ.get("CHECKOUT_KITS", "846770363,846771056,852060200,858431768,860076999,860077003").replace(" ", "").split(",")
    if x
]
OPERADORES = [x.strip() for x in os.environ.get("CHECKOUT_OPERADORES", "").split(",") if x.strip()]
# "auto": põe a NF no agrupamento do dia e busca a etiqueta; "off": só marca embalado.
MODO_EXPEDICAO = os.environ.get("CHECKOUT_EXPEDICAO", "auto")
# PrintNode: imprime a etiqueta na Zebra de cada embalador (cada PC escolhe a sua).
PRINTNODE_API_KEY = os.environ.get("PRINTNODE_API_KEY", "")
PRINTNODE_URL = "https://api.printnode.com"
# Canais que o app não atende (usar o checkout normal do Olist). Padrão: FBA e TikTok.
CANAIS_FORA = [x.strip().upper() for x in os.environ.get("CHECKOUT_CANAIS_FORA", "FBA,TIKTOK").split(",") if x.strip()]


# Canais em que o app só marca embalado e não mexe em agrupamento nem etiqueta (a etiqueta sai pelo
# Olist, que já enviou/agrupou o pedido). Padrão: TikTok (pedido do Nicolas, 21/12).
CANAIS_SO_EMBALAR = [x.strip().upper() for x in os.environ.get("CHECKOUT_CANAIS_SO_EMBALAR", "").split(",")
                     if x.strip()]


def canal_so_embalar(nome: str) -> bool:
    n = (nome or "").upper().replace(" ", "")
    return any(c.replace(" ", "") in n for c in CANAIS_SO_EMBALAR)


def canal_fora(nome: str) -> bool:
    if canal_so_embalar(nome) or "TIKTOK" in (nome or "").upper().replace(" ", ""):
        return False  # TikTok voltou ao app em 21/12 (conclui o agrupamento como na Shopee)
    n = (nome or "").upper().replace(" ", "")
    return any(c.replace(" ", "") in n for c in CANAIS_FORA)


# Etiqueta TikTok direto da TikTok Shop, pelo servidor MCP do TikTok no Railway (ele guarda e renova o token).
TIKTOK_MCP_URL = os.environ.get("TIKTOK_MCP_URL", "https://tiktokshop-mcp-production.up.railway.app/mcp")
TIKTOK_MCP_TOKEN = os.environ.get("TIKTOK_MCP_TOKEN", "")

AVISO_SO_EMBALAR = ("Etiqueta não veio: o pedido precisa estar num agrupamento CONCLUÍDO no Olist "
                    "(o app não cria nem conclui agrupamento deste canal). Conclua lá e use Reimprimir.")
# Marketplaces que a tela deixa escolher no modo fila (nome na tela -> trecho do nome do canal no Olist).
GRUPOS_CANAL = [("Mercado Livre", "MERCADO"), ("Shopee", "SHOPEE"), ("Shein", "SHEIN"),
                ("Magalu", "MAGA"), ("Amazon", "AMAZON"), ("TikTok", "TIKTOK"),
                ("Loja Integrada", "LOJAINTEGRADA")]


def grupo_canal(nome: str) -> str:
    n = (nome or "").upper().replace(" ", "")
    return next((g for g, trecho in GRUPOS_CANAL if trecho in n), "Outros")


# Quantos dias para trás o modo fila procura pedidos pendentes.
FILA_DIAS = int(os.environ.get("CHECKOUT_FILA_DIAS", "3"))
COOKIE = "kit_checkout"
BRT = datetime.timezone(datetime.timedelta(hours=-3))

SITUACAO_PEDIDO = {
    0: "Em aberto", 1: "Faturado", 2: "Cancelado", 3: "Aprovado", 4: "Preparando envio",
    5: "Enviado", 6: "Entregue", 7: "Pronto para envio", 8: "Dados incompletos", 9: "Não entregue",
}
SITUACAO_SEPARACAO = {"1": "Aguardando separação", "2": "Separada", "3": "Embalada", "4": "Em separação"}


def zpl_compativel(zpl: str) -> str:
    """A Shopee manda ~DG com gráfico Z64 (compactado), que algumas Zebras
    (ex.: ZD220) recebem mas não imprimem. Converte para ^GFA em hexa puro,
    que toda Zebra ZPL imprime."""
    m = re.search(r"~DG(\S+?),(\d+),(\d+),:Z64:([A-Za-z0-9+/=]+):[0-9A-Fa-f]+", zpl)
    if not m:
        return zpl
    import zlib
    try:
        dados = zlib.decompress(base64.b64decode(m.group(4)))
    except Exception:  # noqa: BLE001
        return zpl
    larg = int(m.group(3))
    total = len(dados)
    altura = total // larg
    return (f"^XA^PW{larg * 8}^LL{altura}^LH0,0^FO0,0"
            f"^GFA,{total},{total},{larg},{dados.hex().upper()}^FS^PQ1^XZ")


class CheckoutErro(Exception):
    pass


def build_routes(tiny_request, data_dir: Path) -> list[Route]:
    log_path = data_dir / "checkout_kit_log.jsonl"
    mapa_path = data_dir / "checkout_kit_agrupamentos.json"
    try:
        mapa_exp: dict = json.loads(mapa_path.read_text(encoding="utf-8")) if mapa_path.exists() else {}
    except ValueError:
        mapa_exp = {}

    def lembrar_exp(id_venda: int, ag: dict, exp: dict):
        """Guarda onde ficou a etiqueta de cada venda, para não varrer os agrupamentos de novo."""
        if not id_venda:
            return
        mapa_exp[str(id_venda)] = {"ag": int(ag["id"]), "ident": ag.get("identificacao", ""), "exp": int(exp["id"]),
                                   "dia": hoje().isoformat()}
        limite = (hoje() - datetime.timedelta(days=10)).isoformat()
        for k in [k for k, v in mapa_exp.items() if v.get("dia", "") < limite]:
            mapa_exp.pop(k, None)
        try:
            mapa_path.write_text(json.dumps(mapa_exp), encoding="utf-8")
        except OSError:
            pass
    cache: dict = {"kits": None, "kits_em": 0.0, "gtin": {}}

    # ------------------------------------------------------------------ util
    async def tiny(method, path, **kw):
        for espera in (2, 4, 8, 15, 20):  # 429 = limite de chamadas por minuto da Olist
            try:
                return await tiny_request(method, path, **kw)
            except httpx.HTTPStatusError as e:
                if e.response.status_code != 429:
                    return await _erro_tiny(e, path)
                await asyncio.sleep(espera)
        try:
            return await tiny_request(method, path, **kw)
        except httpx.HTTPStatusError as e:
            return await _erro_tiny(e, path)

    async def _erro_tiny(e, path):
        if True:
            try:
                corpo = e.response.json()
                msg = corpo.get("mensagem") or corpo.get("message") or corpo
                if isinstance(corpo.get("detalhes"), list) and corpo["detalhes"]:
                    msg = f"{msg} {corpo['detalhes']}"
            except Exception:  # noqa: BLE001
                msg = e.response.text[:300]
            raise CheckoutErro(f"Olist respondeu {e.response.status_code} em {path}: {msg}") from e

    def hoje() -> datetime.date:
        return datetime.datetime.now(BRT).date()

    def autorizado(request: Request) -> bool:
        if not CHECKOUT_KEY:
            return False
        dado = request.cookies.get(COOKIE) or request.headers.get("x-checkout-key", "")
        return secrets.compare_digest(dado, CHECKOUT_KEY)

    def sem_acesso():
        if not CHECKOUT_KEY:
            return JSONResponse({"erro": "CHECKOUT_KEY não configurada no servidor."}, status_code=500)
        return JSONResponse({"erro": "Acesso negado. Abra o link com a chave da bancada."}, status_code=401)

    async def kits() -> list[dict]:
        if cache["kits"] is not None and time.time() - cache["kits_em"] < 600:
            return cache["kits"]
        lista = []
        for kid in KIT_IDS:
            p = await tiny("GET", f"/produtos/{kid}")
            comp = {int(c["produto"]["id"]): {"qtd": float(c["quantidade"]), "sku": c["produto"]["sku"],
                                              "descricao": c["produto"]["descricao"]}
                    for c in (p.get("kit") or [])}
            if not comp:
                continue
            lista.append({"id": kid, "sku": p.get("sku", ""), "descricao": p.get("descricao", ""),
                          "gtin": (p.get("gtin") or "").strip(), "componentes": comp})
        cache["kits"], cache["kits_em"] = lista, time.time()
        return lista

    async def gtin_produto(pid: int) -> str:
        if pid not in cache["gtin"]:
            p = await tiny("GET", f"/produtos/{pid}")
            cache["gtin"][pid] = (p.get("gtin") or "").strip()
        return cache["gtin"][pid]

    async def achar_pedido(codigo: str) -> dict:
        codigo = re.sub(r"\s", "", codigo)
        if not codigo:
            raise CheckoutErro("Bipe ou digite o número do pedido.")
        so_digitos = re.sub(r"\D", "", codigo)
        tentativas = []
        if len(so_digitos) == 44:  # chave de acesso da NF-e: nNF nas posições 26-34
            tentativas.append(("nf", str(int(so_digitos[25:34]))))
        elif so_digitos == codigo and len(codigo) <= 7:
            tentativas.append(("numero", codigo))
            tentativas.append(("nf", codigo))
        else:
            tentativas.append(("ecommerce", codigo))
        for tipo, valor in tentativas:
            if tipo == "numero":
                r = await tiny("GET", "/pedidos", params={"numero": valor})
                if r.get("itens"):
                    return r["itens"][0]
            elif tipo == "ecommerce":
                r = await tiny("GET", "/pedidos", params={"numeroPedidoEcommerce": valor})
                if r.get("itens"):
                    return r["itens"][0]
            elif tipo == "nf":
                r = await tiny("GET", "/notas", params={"numero": valor, "tipo": "S"})
                for nf in r.get("itens") or []:
                    origem = nf.get("origem") or {}
                    if origem.get("tipo") == "venda" and origem.get("id"):
                        return {"id": int(origem["id"])}
        raise CheckoutErro(f"Não achei pedido para o código {codigo}.")

    def montar_kits(itens: list[dict], lista_kits: list[dict]):
        """Reconhece quantos kits completos existem nos itens desmembrados."""
        saldo: dict[int, float] = {}
        info: dict[int, dict] = {}
        for it in itens:
            pid = int(it["produto"]["id"])
            saldo[pid] = saldo.get(pid, 0) + float(it["quantidade"])
            info[pid] = it["produto"]
        achados = []
        for kit in lista_kits:
            n = min(int(saldo.get(pid, 0) // c["qtd"]) for pid, c in kit["componentes"].items())
            if n > 0:
                for pid, c in kit["componentes"].items():
                    saldo[pid] -= c["qtd"] * n
                achados.append({"kit": kit, "qtd": n})
        sobras = [{"id": pid, "sku": info[pid].get("sku", ""), "descricao": info[pid].get("descricao", ""),
                   "qtd": q} for pid, q in saldo.items() if q > 0]
        return achados, sobras

    async def achar_separacao(pedido: dict) -> dict | None:
        forma = ((pedido.get("transportador") or {}).get("formaEnvio") or {}).get("id")
        data_pedido = pedido.get("data") or hoje().isoformat()
        try:
            ini = datetime.date.fromisoformat(data_pedido) - datetime.timedelta(days=1)
        except ValueError:
            ini = hoje() - datetime.timedelta(days=7)
        params = {"dataInicial": ini.isoformat(), "dataFinal": hoje().isoformat(), "limit": 100}
        if forma:
            params["idFormaEnvio"] = forma
        for pagina in range(10):
            params["offset"] = pagina * 100
            r = await tiny("GET", "/separacao", params=params)
            for s in r.get("itens") or []:
                if int((s.get("venda") or {}).get("id") or 0) == int(pedido["id"]) or \
                        int(s.get("idOrigemVinc") or 0) == int(pedido["id"]):
                    return s
            total = (r.get("paginacao") or {}).get("total", 0)
            if (pagina + 1) * 100 >= total:
                break
        return None

    def registrar(evento: dict):
        evento["em"] = datetime.datetime.now(BRT).isoformat(timespec="seconds")
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(evento, ensure_ascii=False) + "\n")

    async def tiktok_api(method: str, path: str, query: dict | None = None) -> dict:
        corpo = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "chamar_api", "arguments": {"method": method, "path": path, "query": query or {}}}}
        async with httpx.AsyncClient(timeout=30) as cli:
            r = await cli.post(TIKTOK_MCP_URL, json=corpo,
                               headers={"Authorization": f"Bearer {TIKTOK_MCP_TOKEN}",
                                        "Accept": "application/json, text/event-stream"})
        if r.status_code != 200:
            raise CheckoutErro(f"Servidor do TikTok respondeu {r.status_code}.")
        txt = r.text
        if "data:" in txt and not txt.lstrip().startswith("{"):  # resposta em SSE
            txt = next((l[5:].strip() for l in txt.splitlines() if l.startswith("data:")), "{}")
        resp = json.loads(txt)
        conteudo = ((resp.get("result") or {}).get("content") or [{}])[0].get("text") or "{}"
        return json.loads(conteudo)

    async def etiqueta_tiktok(pedido: dict, impressora: int | None = None) -> dict:
        """Etiqueta do TikTok direto da TikTok Shop (o Olist só libera com agrupamento concluído)."""
        if not TIKTOK_MCP_TOKEN:
            raise CheckoutErro("Falta a variável TIKTOK_MCP_TOKEN no Railway para puxar etiqueta do TikTok.")
        id_tt = str((pedido.get("ecommerce") or {}).get("numeroPedidoEcommerce") or pedido.get("numeroOrdemCompra") or "")
        if not id_tt:
            raise CheckoutErro("Pedido sem número do TikTok.")
        r = await tiktok_api("GET", "/order/202309/orders", {"ids": id_tt})
        pedidos = ((r.get("data") or {}).get("orders")) or []
        if not pedidos:
            raise CheckoutErro(f"TikTok não achou o pedido {id_tt}: {r.get('message')}")
        tt = pedidos[0]
        if tt.get("status") == "CANCELLED":
            raise CheckoutErro("Pedido CANCELADO no TikTok. Não envie.")
        pacotes = [p.get("id") for p in tt.get("packages") or [] if p.get("id")]
        if not pacotes:
            raise CheckoutErro("TikTok ainda não criou o pacote deste pedido (envio não foi organizado).")
        res = {"agrupamento": "TikTok", "urls": []}
        for pac in pacotes:
            d = await tiktok_api("GET", f"/fulfillment/202309/packages/{pac}/shipping_documents",
                                 {"document_type": "SHIPPING_LABEL", "document_size": "A6", "document_format": "PDF"})
            url = (d.get("data") or {}).get("doc_url")
            if not url:
                raise CheckoutErro(f"TikTok não deu a etiqueta: {d.get('message')}")
            res["urls"].append(url)
        if impressora and PRINTNODE_API_KEY:
            try:
                await printnode(impressora, res, pedido)
                res["impresso"] = True
            except Exception as e:  # noqa: BLE001
                res["avisoImpressao"] = f"PrintNode falhou: {e}"
        return res

    async def etiqueta(pedido: dict, id_nf: int, impressora: int | None = None, busca_completa: bool = False,
                       so_buscar: bool = False) -> dict:
        try:
            return await _etiqueta(pedido, id_nf, impressora, busca_completa, so_buscar)
        except CheckoutErro as e:
            # TikTok: se a Olist não concluir/liberar, tenta a etiqueta direto da TikTok Shop
            if TIKTOK_MCP_TOKEN and "TIKTOK" in ((pedido.get("ecommerce") or {}).get("nome") or "").upper().replace(" ", ""):
                try:
                    res = await etiqueta_tiktok(pedido, impressora)
                    res["avisoAgrupamento"] = f"Olist recusou ({e}); etiqueta veio direto do TikTok."
                    return res
                except CheckoutErro as e2:
                    raise CheckoutErro(f"{e} | TikTok: {e2}") from e2
            raise

    async def _etiqueta(pedido: dict, id_nf: int, impressora: int | None = None, busca_completa: bool = False,
                        so_buscar: bool = False) -> dict:
        """Garante a NF num agrupamento do dia e devolve as URLs da etiqueta."""
        t0 = time.time()
        forma = ((pedido.get("transportador") or {}).get("formaEnvio") or {}).get("id")
        id_venda = int(pedido.get("id") or 0)
        if so_buscar:
            if TIKTOK_MCP_TOKEN and "TIKTOK" in ((pedido.get("ecommerce") or {}).get("nome") or "").upper().replace(" ", ""):
                return await etiqueta_tiktok(pedido, impressora)
            busca_completa = True
        conhecido = mapa_exp.get(str(id_venda))
        por_pedido = []
        if not conhecido and id_venda:
            # A Olist acha o agrupamento do pedido numa chamada só (vale para agrupamentos de qualquer dia).
            try:
                r = await tiny("GET", "/expedicao", params={"idPedido": id_venda})
                por_pedido = r.get("itens") or []
            except CheckoutErro:
                por_pedido = []
            if len(por_pedido) > 5:  # filtro ignorado pela Olist: não confiar
                por_pedido = []
        if conhecido:
            agrupamentos = [{"id": conhecido["ag"], "identificacao": conhecido.get("ident", "")}]
        elif por_pedido:
            agrupamentos = sorted(por_pedido, key=lambda a: int(a["id"]), reverse=True)
        else:
            dia = hoje().isoformat()
            # TikTok pode ter sido agrupado/enviado no Olist em dias anteriores
            # Busca completa (Reimprimir, ou quando a Olist recusa criar agrupamento porque o pedido já está
            # em outro): olha também os agrupamentos dos dias anteriores (ex.: pedido agrupado em 19/12 e
            # reimpresso em 22/12).
            ini = (hoje() - datetime.timedelta(days=max(FILA_DIAS, 7))).isoformat() if (so_buscar or busca_completa) else dia
            r = await tiny("GET", "/expedicao", params={"dataInicial": ini, "dataFinal": dia, "limit": 100})
            agrupamentos = [a for a in r.get("itens") or [] if (a.get("formaEnvio") or {}).get("id") == forma]
            # Agrupamentos já concluídos (0 objetos em aberto) são, quase sempre, os que o próprio app
            # criou para um pedido só: pular evita uma chamada à Olist por pedido já embalado no dia.
            if not busca_completa:
                agrupamentos = [a for a in agrupamentos if int(a.get("quantidadeObjetos") or 0) > 0]
            agrupamentos.sort(key=lambda a: int(a["id"]), reverse=True)

        def exp_da_nf(det):
            # Shopee/ML guardam a expedição pela VENDA (tipoObjeto "venda", notaFiscal null),
            # mesmo quando a nota é adicionada; TikTok/Shein guardam pela nota.
            for e in det.get("expedicoes") or []:
                ids = {int(e.get("idObjeto") or 0), int((e.get("notaFiscal") or {}).get("id") or 0),
                       int((e.get("venda") or {}).get("id") or 0)}
                if id_nf in ids or (id_venda and id_venda in ids):
                    return e
            return None

        alvo = exp = None
        det = {}
        for a in agrupamentos:  # o pedido já pode estar num agrupamento
            det = await tiny("GET", f"/expedicao/{a['id']}")
            exp = exp_da_nf(det)
            if exp:
                alvo = a
                break
        if not exp and so_buscar:
            raise CheckoutErro(AVISO_SO_EMBALAR)
        if not exp:
            # Agrupamento só deste pedido: a Shopee só entrega a etiqueta com o
            # agrupamento concluído, e assim não mexemos nos agrupamentos da equipe.
            try:
                criado = await tiny("POST", "/expedicao", json={"idsNotasFiscais": [id_nf]})
            except CheckoutErro:
                if busca_completa:
                    raise
                # já está num agrupamento concluído (ex.: da equipe): procura em todos
                return await _etiqueta(pedido, id_nf, impressora, busca_completa=True)
            alvo = {"id": criado["id"], "identificacao": ""}
            det = await tiny("GET", f"/expedicao/{alvo['id']}")
            exp = exp_da_nf(det)
            if not exp:
                raise CheckoutErro("A nota entrou no agrupamento mas não achei a expedição dela.")
        alvo["identificacao"] = det.get("identificacao", alvo.get("identificacao", ""))
        lembrar_exp(id_venda, alvo, exp)
        so_este = len(det.get("expedicoes") or []) == 1
        concluido = False
        res_aviso = ""
        urls = []
        for tentativa in range(8):  # Shopee demora alguns segundos para gerar o rastreio
            try:
                urls = (await tiny("GET", f"/expedicao/{alvo['id']}/expedicao/{exp['id']}/etiquetas")).get("urls") or []
                break
            except CheckoutErro as e:
                msg = str(e).lower()
                if "conclu" in msg and so_buscar:
                    raise CheckoutErro(AVISO_SO_EMBALAR) from e
                if "conclu" in msg and not concluido:
                    # A API só dá a etiqueta com o agrupamento concluído. Se o pedido já está num
                    # agrupamento da equipe, conclui esse agrupamento (pedido do Nicolas, 18/12).
                    try:
                        await tiny("POST", f"/expedicao/{alvo['id']}/concluir")
                    except CheckoutErro as e2:
                        outros = "" if so_este else (
                            " Ele tem outros pedidos: veja se algum foi cancelado no marketplace, tire esse "
                            "da expedição no Olist, conclua e use Reimprimir.")
                        raise CheckoutErro(
                            f"Não consegui concluir o agrupamento {alvo['identificacao']}: {e2}.{outros} "
                            "(pedido já está embalado)") from e2
                    if not so_este:
                        print(f"checkout kit: concluído agrupamento da equipe {alvo['identificacao']} "
                              f"({len(det.get('expedicoes') or [])} objetos) para venda {id_venda}", flush=True)
                        res_aviso = f"Agrupamento {alvo['identificacao']} da equipe foi concluído para liberar a etiqueta."
                    concluido = True
                    continue
                if tentativa == 7 or not ("instantes" in msg or "parâmetros logísticos" in msg or "parametros logisticos" in msg):
                    raise CheckoutErro(f"{e} (pedido já está embalado; use Reimprimir etiqueta)") from e
                await asyncio.sleep(3)
        res = {"agrupamento": alvo.get("identificacao") or str(alvo["id"]), "urls": []}
        if res_aviso:
            res["avisoAgrupamento"] = res_aviso
        zpl = []
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as cli:
            for u in urls:
                try:
                    corpo = (await cli.get(u)).content
                except httpx.HTTPError:
                    res["urls"].append(u)
                    continue
                if corpo[:2] == b"PK":  # zip com a etiqueta (Shopee manda ZPL térmico)
                    with zipfile.ZipFile(io.BytesIO(corpo)) as z:
                        for nome in z.namelist():
                            dado = z.read(nome)
                            if dado[:4] == b"%PDF":
                                res["urls"].append(u)
                                break
                            zpl.append(zpl_compativel(dado.decode("utf-8", "replace")))
                elif b"^XA" in corpo[:2000]:
                    zpl.append(zpl_compativel(corpo.decode("utf-8", "replace")))
                else:
                    res["urls"].append(u)
        if zpl:
            res["zpl"] = "\n".join(zpl)
        if impressora and PRINTNODE_API_KEY and (zpl or res["urls"]):
            try:
                await printnode(impressora, res, pedido)
                res["impresso"] = True
            except Exception as e:  # noqa: BLE001
                res["avisoImpressao"] = f"PrintNode falhou: {e}"
        print(f"checkout kit: etiqueta venda {id_venda} em {time.time() - t0:.1f}s "
              f"(agrupamentos olhados: {len(agrupamentos)}, conhecido: {bool(conhecido)})", flush=True)
        return res

    async def printnode(impressora: int, res: dict, pedido: dict):
        jobs = []
        titulo = f"Etiqueta pedido {pedido.get('numeroPedido') or pedido.get('id')}"
        if res.get("zpl"):
            jobs.append({"contentType": "raw_base64",
                         "content": base64.b64encode(res["zpl"].encode("utf-8")).decode()})
        for u in res.get("urls") or []:
            jobs.append({"contentType": "pdf_uri", "content": u})
        async with httpx.AsyncClient(timeout=20, auth=(PRINTNODE_API_KEY, "")) as cli:
            for j in jobs:
                r = await cli.post(f"{PRINTNODE_URL}/printjobs",
                                   json={"printerId": int(impressora), "title": titulo, "source": "Checkout de Kit PLIAR", **j})
                r.raise_for_status()


    # ------------------------------------------------------------ modo fila
    det_cache: dict[int, dict] = {}
    em_uso: dict[int, float] = {}  # separações reservadas por um bipe em andamento

    async def detalhe_sep(sid: int) -> dict:
        if sid not in det_cache:
            det_cache[sid] = await tiny("GET", f"/separacao/{sid}")
        return det_cache[sid]

    def so_um_kit(itens: list[dict], kit: dict) -> bool:
        qtd: dict[int, float] = {}
        for it in itens:
            pid = int(it["produto"]["id"])
            qtd[pid] = qtd.get(pid, 0) + float(it["quantidade"])
        return qtd == {pid: c["qtd"] for pid, c in kit["componentes"].items()}

    async def proxima_da_fila(kit: dict, canais: list | None = None) -> dict | None:
        """Separação pendente mais antiga cujo pedido é exatamente 1 deste kit."""
        agora = time.time()
        for sid in [k for k, t in em_uso.items() if agora - t > 180]:
            em_uso.pop(sid, None)
        candidatas = await listar_pendentes()
        candidatas = [c for c in candidatas if int(c["id"]) not in em_uso]
        if canais:
            candidatas = [c for c in candidatas
                          if grupo_canal(((c.get("ecommerce") or {}).get("nome") or "")) in canais]
        for sep in candidatas:
            sid = int(sep["id"])
            if sid in em_uso:
                continue
            det = await detalhe_sep(sid)
            if so_um_kit(det.get("itens") or [], kit):
                em_uso[sid] = agora
                return sep
        return None

    lista_cache = {"em": 0.0, "itens": []}

    async def listar_pendentes(forcar: bool = False) -> list[dict]:
        if not forcar and time.time() - lista_cache["em"] < 150:
            return lista_cache["itens"]
        ini = (hoje() - datetime.timedelta(days=FILA_DIAS)).isoformat()
        candidatas = []
        for situacao in (1, 4, 2):  # aguardando, em separação, separada
            for pagina in range(20):
                r = await tiny("GET", "/separacao", params={"situacao": situacao, "dataInicial": ini,
                                                           "dataFinal": hoje().isoformat(), "limit": 100,
                                                           "offset": pagina * 100})
                for sep in r.get("itens") or []:
                    canal = ((sep.get("ecommerce") or {}).get("nome") or "")
                    venda = sep.get("venda") or {}
                    if not sep.get("formaEnvio") or canal_fora(canal):
                        continue
                    sit = int(venda.get("situacao") or 0)
                    # cancelado, enviado, entregue (TikTok: já enviado pelo Olist ainda pode ser embalado aqui)
                    if sit == 2 or (sit in (5, 6) and not (canal_so_embalar(canal) or "TIKTOK" in canal.upper().replace(" ", ""))):
                        continue
                    if not (sep.get("notaFiscal") or {}).get("id"):
                        continue
                    candidatas.append(sep)
                if (pagina + 1) * 100 >= (r.get("paginacao") or {}).get("total", 0):
                    break
        candidatas.sort(key=lambda x: (x.get("dataCriacao") or "", int(x["id"])))
        lista_cache["em"], lista_cache["itens"] = time.time(), candidatas
        return candidatas

    aquecedor = {"task": None}

    async def aquecer():
        """Em segundo plano, deixa pronta a composição das separações pendentes,
        devagar (1 chamada a cada 4 s) para não estourar o limite da Olist."""
        while True:
            try:
                for sep in await listar_pendentes(forcar=True):
                    if int(sep["id"]) not in det_cache:
                        await detalhe_sep(int(sep["id"]))
                        await asyncio.sleep(4)
                vivos = {int(x["id"]) for x in lista_cache["itens"]}
                for sid in [k for k in det_cache if k not in vivos]:
                    det_cache.pop(sid, None)
            except Exception as e:  # noqa: BLE001
                print(f"checkout kit: aquecedor falhou: {e}", flush=True)
            await asyncio.sleep(60)

    def ligar_aquecedor():
        if aquecedor["task"] is None or aquecedor["task"].done():
            aquecedor["task"] = asyncio.create_task(aquecer())

    async def bipe_fila(kit: dict, operador: str, impressora=None, canais: list | None = None) -> dict:
        sep = await proxima_da_fila(kit, canais)
        if not sep:
            onde = f" em {', '.join(canais)}" if canais else ""
            raise CheckoutErro(f"Nenhum pedido pendente{onde} com só 1 {kit['sku']}. "
                               "Se o pedido tem outras peças, bipe o pedido primeiro.")
        try:
            venda = sep.get("venda") or {}
            atual = await tiny("GET", f"/separacao/{sep['id']}")
            if str(atual.get("situacao")) == "3":
                raise CheckoutErro("Esse pedido acabou de ser embalado por outra pessoa. Bipe de novo.")
            await tiny("PUT", f"/separacao/{sep['id']}/situacao", json={"situacao": 3})
            resultado = {"ok": True, "fila": True, "numero": venda.get("numero"),
                         "canal": (sep.get("ecommerce") or {}).get("nome", ""),
                         "formaEnvio": (sep.get("formaEnvio") or {}).get("nome", ""),
                         "cliente": (sep.get("cliente") or {}).get("nome", ""),
                         "kit": kit["sku"], "idPedido": venda.get("id")}
            if MODO_EXPEDICAO == "auto":
                try:
                    so_b = canal_so_embalar(resultado["canal"])
                    tt = "TIKTOK" in resultado["canal"].upper().replace(" ", "")
                    ped = (await tiny("GET", f"/pedidos/{int(venda['id'])}") if (so_b or tt) else
                           {"id": venda.get("id"), "transportador": {"formaEnvio": sep.get("formaEnvio")}})
                    resultado.update(await etiqueta(ped, int(sep["notaFiscal"]["id"]), impressora, so_buscar=so_b))
                except CheckoutErro as e:
                    resultado["avisoEtiqueta"] = str(e)
            registrar({"operador": operador, "pedido": venda.get("numero"), "idPedido": venda.get("id"),
                       "idSeparacao": sep["id"], "canal": resultado["canal"], "kits": {kit["sku"]: 1},
                       "pecasAvulsas": 0, "etiqueta": bool(resultado.get("urls") or resultado.get("zpl")), "modo": "fila"})
            return resultado
        finally:
            em_uso.pop(int(sep["id"]), None)
            det_cache.pop(int(sep["id"]), None)
            lista_cache["itens"] = [x for x in lista_cache["itens"] if int(x["id"]) != int(sep["id"])]

    # --------------------------------------------------------------- handlers
    async def pagina(request: Request):
        ligar_aquecedor()
        chave = request.query_params.get("chave", "")
        if chave:
            if not CHECKOUT_KEY or not secrets.compare_digest(chave, CHECKOUT_KEY):
                return HTMLResponse("<h2>Chave inválida.</h2>", status_code=401)
            resp = RedirectResponse("/kit", status_code=303)
            resp.set_cookie(COOKIE, chave, max_age=60 * 60 * 24 * 365, httponly=True,
                            secure=True, samesite="strict")
            return resp
        if not autorizado(request):
            return HTMLResponse("<h2>Abra o link da bancada (com a chave) para acessar o checkout de kits.</h2>",
                                status_code=401)
        html = PAGINA.replace("__OPERADORES__", json.dumps(OPERADORES, ensure_ascii=False))
        return HTMLResponse(html)

    async def api_pedido(request: Request):
        if not autorizado(request):
            return sem_acesso()
        try:
            corpo = await request.json()
            codigo = re.sub(r"\s", "", str(corpo.get("codigo", "")))
            kit_bipado = next((k for k in await kits()
                               if (k["gtin"] and k["gtin"] == codigo) or (k["sku"] and k["sku"].upper() == codigo.upper())),
                              None)
            if kit_bipado:
                operador = str(corpo.get("operador", "")).strip()
                if not operador:
                    raise CheckoutErro("Escolha o nome de quem está embalando.")
                canais = [str(c) for c in (corpo.get("canais") or []) if c]
                return JSONResponse(await bipe_fila(kit_bipado, operador, corpo.get("impressora"), canais or None))
            achado = await achar_pedido(codigo)
            pedido = await tiny("GET", f"/pedidos/{achado['id']}")
            situacao = int(pedido.get("situacao", -1))
            if situacao == 2:
                raise CheckoutErro(f"Pedido {pedido['numeroPedido']} está CANCELADO. Não embale.")
            canal = (pedido.get("ecommerce") or {}).get("nome", "")
            if canal_fora(canal):
                raise CheckoutErro(f"Pedido {pedido['numeroPedido']} é do {canal}: use o checkout normal do Olist.")
            lista_kits = await kits()
            achados, sobras = montar_kits(pedido.get("itens") or [], lista_kits)
            base = {
                "idPedido": pedido["id"], "numero": pedido.get("numeroPedido"),
                "canal": (pedido.get("ecommerce") or {}).get("nome", ""),
                "numeroEcommerce": (pedido.get("ecommerce") or {}).get("numeroPedidoEcommerce", ""),
                "formaEnvio": ((pedido.get("transportador") or {}).get("formaEnvio") or {}).get("nome", ""),
                "situacaoPedido": SITUACAO_PEDIDO.get(situacao, str(situacao)),
            }
            if not achados:
                base["semKit"] = True
                return JSONResponse(base)
            bipes = [{"codigo": a["kit"]["gtin"], "sku": a["kit"]["sku"], "descricao": a["kit"]["descricao"],
                      "qtd": a["qtd"], "tipo": "kit",
                      "pecas": [f"{int(c['qtd'])}x {c['descricao']}" for c in a["kit"]["componentes"].values()]}
                     for a in achados]
            for s in sobras:
                bipes.append({"codigo": await gtin_produto(s["id"]), "sku": s["sku"], "descricao": s["descricao"],
                              "qtd": s["qtd"], "tipo": "peca"})
            sep = await achar_separacao(pedido)
            base.update({
                "bipes": bipes,
                "idSeparacao": sep["id"] if sep else None,
                "situacaoSeparacao": SITUACAO_SEPARACAO.get(str(sep["situacao"]), sep["situacao"]) if sep else None,
                "jaEmbalado": bool(sep and str(sep["situacao"]) == "3"),
                "idNotaFiscal": ((sep or {}).get("notaFiscal") or {}).get("id") or pedido.get("idNotaFiscal") or None,
            })
            return JSONResponse(base)
        except CheckoutErro as e:
            return JSONResponse({"erro": str(e)}, status_code=400)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"erro": f"Erro inesperado: {e}"}, status_code=500)

    async def api_concluir(request: Request):
        if not autorizado(request):
            return sem_acesso()
        corpo = await request.json()
        operador = str(corpo.get("operador", "")).strip()
        try:
            if not operador:
                raise CheckoutErro("Escolha o nome de quem está embalando.")
            pedido = await tiny("GET", f"/pedidos/{int(corpo['idPedido'])}")
            if int(pedido.get("situacao", -1)) == 2:
                raise CheckoutErro("Pedido cancelado. Não embale.")
            if canal_fora((pedido.get("ecommerce") or {}).get("nome", "")):
                raise CheckoutErro("Este canal não é atendido pelo app: use o checkout normal do Olist.")
            achados, sobras = montar_kits(pedido.get("itens") or [], await kits())
            if not achados:
                raise CheckoutErro("Este pedido não tem kit cadastrado no app.")
            # confere de novo, no servidor, o que foi bipado
            esperado: dict[str, float] = {}
            for a in achados:
                esperado[a["kit"]["gtin"] or a["kit"]["sku"]] = esperado.get(a["kit"]["gtin"] or a["kit"]["sku"], 0) + a["qtd"]
            for s in sobras:
                cod = await gtin_produto(s["id"]) or s["sku"]
                esperado[cod] = esperado.get(cod, 0) + s["qtd"]
            bipado = {str(k): float(v) for k, v in (corpo.get("bipes") or {}).items()}
            faltando = {k: v - bipado.get(k, 0) for k, v in esperado.items() if bipado.get(k, 0) < v}
            if faltando:
                raise CheckoutErro(f"Ainda falta bipar: {faltando}")
            sep = await achar_separacao(pedido)
            if not sep:
                raise CheckoutErro("Não achei a separação deste pedido no Olist (a NF já foi emitida?).")
            if str(sep["situacao"]) != "3":
                await tiny("PUT", f"/separacao/{sep['id']}/situacao", json={"situacao": 3})
            resultado = {"ok": True, "numero": pedido.get("numeroPedido"), "embalado": True}
            id_nf = (sep.get("notaFiscal") or {}).get("id") or pedido.get("idNotaFiscal")
            if MODO_EXPEDICAO == "auto":
                if not id_nf:
                    resultado["avisoEtiqueta"] = "Pedido sem nota fiscal: embalado, mas sem etiqueta."
                else:
                    try:
                        resultado.update(await etiqueta(pedido, int(id_nf), corpo.get("impressora"), so_buscar=canal_so_embalar(
                            (pedido.get("ecommerce") or {}).get("nome", ""))))
                    except CheckoutErro as e:
                        resultado["avisoEtiqueta"] = str(e)
            registrar({"operador": operador, "pedido": pedido.get("numeroPedido"), "idPedido": pedido["id"],
                       "idSeparacao": sep["id"], "canal": (pedido.get("ecommerce") or {}).get("nome", ""),
                       "kits": {a["kit"]["sku"]: a["qtd"] for a in achados},
                       "pecasAvulsas": sum(s["qtd"] for s in sobras),
                       "etiqueta": bool(resultado.get("urls") or resultado.get("zpl"))})
            return JSONResponse(resultado)
        except CheckoutErro as e:
            return JSONResponse({"erro": str(e)}, status_code=400)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"erro": f"Erro inesperado: {e}"}, status_code=500)

    async def api_etiqueta(request: Request):
        if not autorizado(request):
            return sem_acesso()
        corpo = await request.json()
        try:
            id_ped = corpo.get("idPedido") or (await achar_pedido(str(corpo.get("codigo", ""))))["id"]
            pedido = await tiny("GET", f"/pedidos/{int(id_ped)}")
            sep = await achar_separacao(pedido)
            id_nf = ((sep or {}).get("notaFiscal") or {}).get("id") or pedido.get("idNotaFiscal")
            if not id_nf:
                raise CheckoutErro("Pedido sem nota fiscal.")
            return JSONResponse(await etiqueta(pedido, int(id_nf), corpo.get("impressora"), busca_completa=True,
                                               so_buscar=canal_so_embalar((pedido.get("ecommerce") or {}).get("nome", ""))))
        except CheckoutErro as e:
            return JSONResponse({"erro": str(e)}, status_code=400)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"erro": f"Erro inesperado: {e}"}, status_code=500)

    async def api_impressoras(request: Request):
        if not autorizado(request):
            return sem_acesso()
        if not PRINTNODE_API_KEY:
            return JSONResponse({"ativo": False, "impressoras": []})
        try:
            async with httpx.AsyncClient(timeout=20, auth=(PRINTNODE_API_KEY, "")) as cli:
                r = await cli.get(f"{PRINTNODE_URL}/printers")
                r.raise_for_status()
            todas = r.json()
            zebras = [p for p in todas if "ZPL" in (p.get("name") or "").upper()]
            lista = [{"id": p["id"], "nome": p.get("name", ""), "computador": (p.get("computer") or {}).get("name", ""),
                      "estado": p.get("state", "")} for p in (zebras or todas)]
            return JSONResponse({"ativo": True, "impressoras": lista})
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"ativo": True, "impressoras": [], "erro": str(e)})

    async def api_resumo(request: Request):
        if not autorizado(request):
            return sem_acesso()
        dia = request.query_params.get("dia") or hoje().isoformat()
        por_operador: dict[str, dict] = {}
        if log_path.exists():
            for linha in log_path.read_text(encoding="utf-8").splitlines():
                try:
                    ev = json.loads(linha)
                except ValueError:
                    continue
                if not ev.get("em", "").startswith(dia):
                    continue
                o = por_operador.setdefault(ev.get("operador", "?"), {"pedidos": 0, "kits": 0})
                o["pedidos"] += 1
                o["kits"] += sum(ev.get("kits", {}).values())
        return JSONResponse({"dia": dia, "operadores": por_operador})

    # ------------------------------------------------- etiqueta de kit pronto (10x15)
    NOMES_KIT = {"KIT-052-BR": "KIT 7 BRANCO", "KIT-052-PT": "KIT 7 PRETO",
                 "KIT-057-PT": "KIT TAÇAS PRETO", "KIT-065-2": "KIT TAÇAS BRANCO",
                 "KIT06-OR-PMG-1": "KIT 6 ORG. PRETO", "KIT06-OR-PMG-2": "KIT 6 ORG. BRANCO"}

    def zpl_txt(t: str) -> str:
        return str(t).replace("^", " ").replace("~", " ")

    def zpl_kit(kit: dict, qtd: int) -> str:
        nome = NOMES_KIT.get(kit["sku"], kit["sku"])
        gtin = kit["gtin"]
        if re.fullmatch(r"\d{13}", gtin or ""):
            barra = f"^FO216,330^BY4^BEN,230,Y,N^FD{gtin[:12]}^FS"
        else:
            largura = (len(kit["sku"]) * 11 + 35) * 3
            barra = f"^FO{max(20, (812 - largura) // 2)},330^BY3^BCN,230,Y,N,N^FD{zpl_txt(kit['sku'])}^FS"
        pecas = "\\&".join(f"{int(c['qtd'])}x {zpl_txt(c['descricao'])}" for c in kit["componentes"].values())
        return ("^XA^CI28^PW812^LL1218^LH0,0"
                f"^FO0,50^A0N,80,80^FB812,1,0,C^FD{zpl_txt(nome)}^FS"
                f"^FO0,150^A0N,45,45^FB812,1,0,C^FD{zpl_txt(kit['sku'])}^FS"
                "^FO40,230^GB732,4,4^FS"
                f"{barra}"
                "^FO40,660^GB732,4,4^FS"
                f"^FO50,690^A0N,32,32^FDContém ({int(sum(c['qtd'] for c in kit['componentes'].values()))} peças):^FS"
                f"^FO50,740^A0N,30,30^FB712,12,6,L^FD{pecas}^FS"
                f"^FO0,1150^A0N,26,26^FB812,1,0,C^FDKit pronto PLIAR · {hoje().strftime('%d/%m/%Y')}^FS"
                f"^PQ{qtd}^XZ")

    async def api_fila(request: Request):
        """Quantos pedidos pendentes há de cada kit (usa só o que já está em cache, sem chamar a Olist a mais)."""
        if not autorizado(request):
            return sem_acesso()
        try:
            canais = [c for c in (request.query_params.get("canais") or "").split(",") if c]
            lista_kits = await kits()
            pend = lista_cache["itens"] or await listar_pendentes()
            if canais:
                pend = [c for c in pend if grupo_canal(((c.get("ecommerce") or {}).get("nome") or "")) in canais]
            conta = {k["id"]: {"so": 0, "misto": 0} for k in lista_kits}
            sem_detalhe = 0
            for sep in pend:
                det = det_cache.get(int(sep["id"]))
                if det is None:
                    sem_detalhe += 1
                    continue
                itens = det.get("itens") or []
                achados, sobras = montar_kits(itens, lista_kits)
                for a in achados:
                    if not sobras and len(achados) == 1 and a["qtd"] == 1:
                        conta[a["kit"]["id"]]["so"] += 1
                    else:
                        conta[a["kit"]["id"]]["misto"] += 1
            return JSONResponse({
                "kits": [{"sku": k["sku"], "nome": NOMES_KIT.get(k["sku"], k["sku"]), **conta[k["id"]]} for k in lista_kits],
                "pendentes": len(pend), "carregando": sem_detalhe,
                "atualizado": int(time.time() - lista_cache["em"]) if lista_cache["em"] else None})
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"erro": str(e)}, status_code=500)

    async def api_canais(request: Request):
        if not autorizado(request):
            return sem_acesso()
        return JSONResponse({"canais": [g for g, _ in GRUPOS_CANAL] + ["Outros"],
                             "fora": [c for c in CANAIS_FORA if c.replace(" ", "") != "TIKTOK"]})

    async def api_kits(request: Request):
        if not autorizado(request):
            return sem_acesso()
        try:
            lista = [{"id": k["id"], "sku": k["sku"], "nome": NOMES_KIT.get(k["sku"], k["sku"]),
                      "descricao": k["descricao"], "codigo": k["gtin"] or k["sku"]} for k in await kits()]
            return JSONResponse({"kits": lista})
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"erro": str(e)}, status_code=500)

    async def api_etiqueta_kit(request: Request):
        if not autorizado(request):
            return sem_acesso()
        try:
            corpo = await request.json()
            kit = next((k for k in await kits() if int(k["id"]) == int(corpo.get("id") or 0)), None)
            if not kit:
                raise CheckoutErro("Escolha o kit.")
            qtd = int(corpo.get("qtd") or 1)
            if not 1 <= qtd <= 200:
                raise CheckoutErro("Quantidade entre 1 e 200.")
            if not PRINTNODE_API_KEY:
                raise CheckoutErro("PrintNode não configurado no servidor.")
            if not corpo.get("impressora"):
                raise CheckoutErro("Escolha a impressora no canto superior direito.")
            zpl = zpl_kit(kit, qtd)
            async with httpx.AsyncClient(timeout=20, auth=(PRINTNODE_API_KEY, "")) as cli:
                r = await cli.post(f"{PRINTNODE_URL}/printjobs", json={
                    "printerId": int(corpo["impressora"]), "title": f"Etiqueta kit pronto {kit['sku']} x{qtd}",
                    "source": "Checkout de Kit PLIAR", "contentType": "raw_base64",
                    "content": base64.b64encode(zpl.encode("utf-8")).decode()})
                r.raise_for_status()
            return JSONResponse({"ok": True, "sku": kit["sku"], "qtd": qtd})
        except CheckoutErro as e:
            return JSONResponse({"erro": str(e)}, status_code=400)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"erro": f"Erro inesperado: {e}"}, status_code=500)

    # Um bipe por vez: vários bipes no mesmo segundo estouravam o limite de chamadas da Olist (429)
    # e parte dos pedidos ficava sem etiqueta (21/12). Agora eles entram numa fila e saem em ordem.
    trava_bipe = asyncio.Lock()

    def em_fila(handler):
        async def rodar(request: Request):
            async with trava_bipe:
                return await handler(request)
        return rodar

    return [
        Route("/kit", pagina),
        Route("/kit/api/kits", api_kits),
        Route("/kit/api/canais", api_canais),
        Route("/kit/api/fila", api_fila),
        Route("/kit/api/etiqueta-kit", api_etiqueta_kit, methods=["POST"]),
        Route("/kit/api/pedido", em_fila(api_pedido), methods=["POST"]),
        Route("/kit/api/concluir", em_fila(api_concluir), methods=["POST"]),
        Route("/kit/api/etiqueta", em_fila(api_etiqueta), methods=["POST"]),
        Route("/kit/api/resumo", api_resumo),
        Route("/kit/api/impressoras", api_impressoras),
    ]


PUBLIC_PREFIX = "/kit"

PAGINA = r"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Checkout de Kit · PLIAR</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--txt:#1d2330;--mut:#667085;--ok:#12805c;--okbg:#e7f6ef;--err:#b42318;--errbg:#fdecea;--warn:#a15c07;--warnbg:#fff4e0;--pri:#2350d8}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--txt)}
header{display:flex;align-items:center;gap:16px;padding:14px 24px;background:#111827;color:#fff}
header h1{font-size:20px;margin:0;font-weight:650}header .op{margin-left:auto;display:flex;gap:8px;align-items:center}
select,input{font-size:18px;padding:10px 12px;border:2px solid #d0d5dd;border-radius:10px}
header select{font-size:16px;padding:6px 10px;max-width:300px}
main{max-width:980px;margin:24px auto;padding:0 16px;display:grid;gap:16px}
.card{background:var(--card);border-radius:14px;padding:20px 24px;box-shadow:0 1px 3px rgba(16,24,40,.08)}
.passo{font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--mut);margin:0 0 8px}
#scan{width:100%;font-size:28px;padding:16px 18px;border-color:var(--pri)}
#scan:focus{outline:4px solid #c7d4fb}
.pedido{display:flex;flex-wrap:wrap;gap:8px 24px;font-size:16px}.pedido b{font-size:22px}
.lista{display:grid;gap:10px;margin-top:14px}
.item{display:grid;grid-template-columns:1fr auto;align-items:center;gap:12px;padding:14px 16px;border:2px solid #e4e7ec;border-radius:12px}
.item.ok{border-color:var(--ok);background:var(--okbg)}
.item .nome{font-size:18px;font-weight:600}.item .sub{font-size:13px;color:var(--mut);margin-top:4px}
.cont{font-size:30px;font-weight:700;min-width:90px;text-align:right}
.msg{padding:14px 18px;border-radius:12px;font-size:18px;font-weight:600}
.msg.ok{background:var(--okbg);color:var(--ok)}.msg.err{background:var(--errbg);color:var(--err)}.msg.warn{background:var(--warnbg);color:var(--warn)}
button{font-size:18px;padding:12px 20px;border-radius:10px;border:0;background:var(--pri);color:#fff;font-weight:600;cursor:pointer}
button.sec{background:#e4e7ec;color:var(--txt)}
.acoes{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap}
.hist{font-size:14px;color:var(--mut)}.hist li{margin:4px 0}
.hide{display:none}
</style></head><body>
<header><h1>Checkout de Kit · uma bipagem</h1>
<div class="op">Embalando: <select id="operador"></select> Impressora: <select id="impressora"><option value="">— carregando —</option></select></div></header>
<main>
<section class="card">
  <p class="passo" id="passo">Passo 1 · bipe o pedido</p><p class="hist" style="margin:0 0 8px">Pedido com só 1 kit? Bipe direto a etiqueta do kit: o app pega o próximo pedido da fila e imprime a etiqueta.</p>
  <input id="scan" autocomplete="off" placeholder="Bipe o pedido ou o código do kit">
  <div class="hist" id="canaisBox" style="margin-top:10px">Puxar pedidos de: <span id="canais">carregando…</span></div>
  <div class="acoes"><button class="sec" onclick="reimprimirCodigo()">🖨 Reimprimir etiqueta</button><span class="hist" id="ultimo"></span></div>
</section>
<div id="aviso"></div>
<section class="card hide" id="cardPedido">
  <div class="pedido" id="dadosPedido"></div>
  <div class="lista" id="lista"></div>
  <div class="acoes">
    <button class="sec" onclick="reiniciar()">Cancelar (Esc)</button>
    <button class="sec hide" id="btnEtq" onclick="reimprimir()">Reimprimir etiqueta</button>
  </div>
</section>
<section class="card"><p class="passo">Pedidos pendentes por kit</p>
  <table style="width:100%;border-collapse:collapse;font-size:17px" id="tabFila"><tr><td class="hist">carregando…</td></tr></table>
  <p class="hist" id="filaInfo" style="margin:8px 0 0"></p>
</section>
<section class="card"><p class="passo">Etiquetas de kit pronto · 10x15</p>
  <p class="hist" style="margin:0 0 10px">Para colar nos kits já montados. Sai na impressora escolhida lá em cima.</p>
  <div class="acoes" style="margin-top:0;align-items:center"><select id="kitEtq" style="font-size:18px;padding:10px"></select>
  <label style="font-size:18px">Qtd <input id="qtdEtq" type="number" min="1" max="200" value="1" style="width:90px;font-size:18px;padding:8px"></label>
  <button onclick="imprimirKitPronto()">🖨 Imprimir etiquetas</button></div>
</section>
<section class="card"><p class="passo">Hoje</p><ul class="hist" id="hist"></ul></section>
</main>
<script>
const OPS = __OPERADORES__;
const $ = s => document.querySelector(s);
let estado = null;   // pedido carregado
let contagem = {};   // codigo -> bipado
const ac = new (window.AudioContext||window.webkitAudioContext)();
function som(ok){try{const o=ac.createOscillator(),g=ac.createGain();o.frequency.value=ok?880:220;o.connect(g);g.connect(ac.destination);g.gain.value=.15;o.start();o.stop(ac.currentTime+(ok?.12:.45));}catch(e){}}
function aviso(txt,tipo){$('#aviso').innerHTML=txt?`<div class="msg ${tipo}">${txt}</div>`:'';}
function foco(){setTimeout(()=>$('#scan').focus(),30)}
// operadores
(function(){const sel=$('#operador');const salvo=localStorage.getItem('operador')||'';
 const nomes=OPS.length?OPS:(localStorage.getItem('operadores')||'').split('|').filter(Boolean);
 sel.innerHTML='<option value="">— escolha —</option>'+nomes.map(n=>`<option ${n===salvo?'selected':''}>${n}</option>`).join('')+'<option value="+">+ adicionar nome</option>';
 sel.onchange=()=>{if(sel.value==='+'){const n=prompt('Nome de quem embala:');if(n){nomes.push(n);localStorage.setItem('operadores',nomes.join('|'));sel.insertAdjacentHTML('afterbegin',`<option>${n}</option>`);sel.value=n;}else sel.value='';}
  localStorage.setItem('operador',sel.value);foco();};})();

async function zebra(zpl){
 for(const base of ['https://127.0.0.1:9101','http://127.0.0.1:9100','https://localhost:9101','http://localhost:9100']){
  try{const d=await (await fetch(base+'/default?type=printer')).json();
   if(!d||!d.uid)continue;
   const r=await fetch(base+'/write',{method:'POST',headers:{'Content-Type':'text/plain'},body:JSON.stringify({device:d,data:zpl})});
   if(r.ok)return true;}catch(e){}}
 return false;}
async function imprimir(r){
 const ag=r.avisoAgrupamento?r.avisoAgrupamento+' ':'';
 if(r.impresso)return ag+'Etiqueta enviada para a impressora.';
 const pre=ag+(r.avisoImpressao?r.avisoImpressao+'. ':'');
 (r.urls||[]).forEach(u=>window.open(u,'_blank'));
 if(r.zpl){if(await zebra(r.zpl))return pre+'Etiqueta enviada para a Zebra.';
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([r.zpl],{type:'text/plain'}));a.download='etiqueta.zpl';a.click();
  return pre+'Não consegui imprimir: baixei a etiqueta .zpl.';}
 return (r.urls&&r.urls.length)?'Etiqueta aberta.':'';}
function temEtq(r){return r.impresso||(r.urls&&r.urls.length)||r.zpl;}
async function api(url,corpo){const r=await fetch(url,{method:corpo?'POST':'GET',headers:{'Content-Type':'application/json'},body:corpo?JSON.stringify(corpo):undefined});
 const j=await r.json().catch(()=>({erro:'Resposta inválida do servidor'}));if(!r.ok)throw new Error(j.erro||('Erro '+r.status));return j;}
function reiniciar(){estado=null;contagem={};$('#cardPedido').classList.add('hide');$('#passo').textContent='Passo 1 · bipe o pedido (ou só o kit)';
 $('#scan').placeholder='Bipe o pedido ou o código do kit';$('#scan').value='';foco();}
function desenhar(){const p=estado;
 $('#dadosPedido').innerHTML=`<div>Pedido <b>${p.numero}</b></div><div>${p.canal} · ${p.formaEnvio}</div><div>${p.situacaoPedido}${p.situacaoSeparacao?' · Separação: '+p.situacaoSeparacao:''}</div>`;
 $('#lista').innerHTML=p.bipes.map(b=>{const n=contagem[b.codigo||b.sku]||0,ok=n>=b.qtd;
  return `<div class="item ${ok?'ok':''}"><div><div class="nome">${b.tipo==='kit'?'📦 ':''}${b.descricao}</div>
  <div class="sub">${b.sku} · EAN ${b.codigo||'sem EAN (bipe o SKU)'}${b.pecas?'<br>Contém: '+b.pecas.join(', '):''}</div></div>
  <div class="cont">${n}/${b.qtd}</div></div>`}).join('');}
function completo(){return estado.bipes.every(b=>(contagem[b.codigo||b.sku]||0)>=b.qtd);}
async function bipar(cod){
 if(semImpressora())return;
 if(!$('#operador').value){aviso('Escolha primeiro quem está embalando (canto superior direito).','err');som(false);return;}
 if(!estado){ // passo 1: pedido
  aviso('Buscando pedido…','warn');
  if(document.querySelector('#canais input')&&!canaisEscolhidos().length){aviso('Marque pelo menos um marketplace em "Puxar pedidos de".','err');som(false);return;}
  try{const p=await api('/kit/api/pedido',{codigo:cod,operador:$('#operador').value,impressora:$('#impressora').value,canais:canaisEscolhidos()});
   if(p.fila){marcarUltimo(p.idPedido,p.numero);let t=`✔ ${p.kit} → pedido ${p.numero} (${p.canal}, ${p.cliente}) EMBALADO.`;if(temEtq(p)){t+=' '+(await imprimir(p))+' Cole no kit que você bipou.';}else if(p.avisoEtiqueta){t+=' Etiqueta: '+p.avisoEtiqueta;estado={idPedido:p.idPedido,jaEmbalado:true,bipes:[]};$('#cardPedido').classList.remove('hide');$('#dadosPedido').innerHTML='Pedido <b>'+p.numero+'</b> embalado, etiqueta pendente';$('#lista').innerHTML='';$('#btnEtq').classList.remove('hide');}aviso(t,temEtq(p)?'ok':'warn');som(true);carregarResumo();return;}
   if(p.semKit){aviso(`Pedido ${p.numero} não tem kit cadastrado aqui. Use o checkout normal do Olist.`,'warn');som(false);return;}
   estado=p;contagem={};$('#cardPedido').classList.remove('hide');$('#btnEtq').classList.toggle('hide',!p.jaEmbalado);
   $('#passo').textContent='Passo 2 · bipe o EAN do kit';$('#scan').placeholder='Bipe o código de barras do kit';desenhar();
   if(p.jaEmbalado)aviso('Este pedido já está EMBALADO no Olist. Só reimprima a etiqueta se precisar.','warn');
   else if(!p.idSeparacao)aviso('Não achei a separação deste pedido no Olist (a NF já saiu?).','err');
   else aviso('');som(true);
  }catch(e){aviso(e.message,'err');som(false);}
  return;}
 // passo 2: kit / peças
 const alvo=estado.bipes.find(b=>b.codigo===cod||b.sku.toUpperCase()===cod.toUpperCase());
 if(!alvo){aviso(`Código ${cod} NÃO pertence a este pedido.`,'err');som(false);return;}
 const k=alvo.codigo||alvo.sku;if((contagem[k]||0)>=alvo.qtd){aviso(`${alvo.descricao}: já bipado ${alvo.qtd}x. Sobrando?`,'err');som(false);return;}
 contagem[k]=(contagem[k]||0)+1;som(true);desenhar();aviso('');
 if(completo())await concluir();}
async function concluir(){
 if(estado.jaEmbalado){aviso('Pedido já estava embalado. Use “Reimprimir etiqueta”.','warn');return;}
 aviso('Conferido ✔ Marcando embalado e buscando etiqueta…','ok');
 try{const r=await api('/kit/api/concluir',{idPedido:estado.idPedido,operador:$('#operador').value,bipes:contagem,impressora:$('#impressora').value});
  let t=`✔ Pedido ${r.numero} EMBALADO.`;marcarUltimo(estado.idPedido,r.numero);
  if(temEtq(r)){t+=' '+(await imprimir(r))+` (agrupamento ${r.agrupamento}).`;}
  else if(r.avisoEtiqueta)t+=` Etiqueta: ${r.avisoEtiqueta}`;
  aviso(t,temEtq(r)?'ok':'warn');carregarResumo();if(temEtq(r))setTimeout(reiniciar,1500);else{estado.jaEmbalado=true;$('#btnEtq').classList.remove('hide');}
 }catch(e){aviso(e.message,'err');som(false);}}
async function reimprimir(){try{const r=await api('/kit/api/etiqueta',{idPedido:estado.idPedido,impressora:$('#impressora').value});aviso(await imprimir(r)||'Sem etiqueta.','ok');setTimeout(reiniciar,1500);}catch(e){aviso(e.message,'err');}}
let ultimoPedido=null;
function marcarUltimo(id,num){if(!id)return;ultimoPedido=id;$('#ultimo').textContent='Último embalado: pedido '+num+' (o botão reimprime este se o campo estiver vazio)';}
let pnAtivo=false;
function semImpressora(){if(pnAtivo&&!$('#impressora').value){aviso('Escolha a impressora (Zebra desta mesa) no canto superior direito.','err');som(false);return true;}return false;}
async function reimprimirCodigo(){if(semImpressora())return;const v=$('#scan').value.trim();$('#scan').value='';
 const corpo=v?{codigo:v}:(ultimoPedido?{idPedido:ultimoPedido}:null);
 if(!corpo){aviso('Digite ou bipe o número do pedido no campo e clique em Reimprimir.','warn');foco();return;}
 corpo.impressora=$('#impressora').value;aviso('Buscando etiqueta…','warn');
 try{const r=await api('/kit/api/etiqueta',corpo);aviso(await imprimir(r)||'Sem etiqueta.','ok');}catch(e){aviso(e.message,'err');}foco();}
async function carregarResumo(){try{const r=await api('/kit/api/resumo');const ops=Object.entries(r.operadores);
 $('#hist').innerHTML=ops.length?ops.map(([n,o])=>`<li><b>${n}</b>: ${o.pedidos} pedidos, ${o.kits} kits</li>`).join(''):'<li>Nenhum kit embalado aqui ainda hoje.</li>';}catch(e){}}
$('#scan').addEventListener('keydown',e=>{if(e.key==='Enter'){const v=$('#scan').value.trim();$('#scan').value='';if(v)bipar(v);}if(e.key==='Escape')reiniciar();});
document.addEventListener('click',e=>{if(!['SELECT','BUTTON','OPTION','INPUT','LABEL'].includes(e.target.tagName))foco();});
(async()=>{const sel=$('#impressora');try{const r=await api('/kit/api/impressoras');
 pnAtivo=!!r.ativo;if(!r.ativo){sel.innerHTML='<option value="">PrintNode não configurado</option>';return;}
 const salvo=localStorage.getItem('impressora')||'';
 if(r.erro||!r.impressoras.length){sel.innerHTML=`<option value="">${r.erro?'PrintNode: erro '+r.erro.slice(0,60):'Nenhuma impressora nesta conta PrintNode'}</option>`;return;}
 sel.innerHTML='<option value="">— escolha —</option>'+r.impressoras.map(p=>`<option value="${p.id}" ${String(p.id)===salvo?'selected':''}>${p.nome} (${p.computador})${p.estado==='online'?'':' · '+p.estado}</option>`).join('');
 }catch(e){sel.innerHTML='<option value="">erro ao listar</option>';}
 sel.onchange=()=>{localStorage.setItem('impressora',sel.value);foco();};})();
async function carregarKits(){try{const r=await api('/kit/api/kits');$('#kitEtq').innerHTML='<option value="">— escolha o kit —</option>'+r.kits.map(k=>`<option value="${k.id}">${k.nome} (${k.sku})</option>`).join('');}catch(e){$('#kitEtq').innerHTML='<option value="">erro ao carregar kits</option>';}}
async function imprimirKitPronto(){if(semImpressora())return;const id=$('#kitEtq').value,q=parseInt($('#qtdEtq').value||'1');
 if(!id){aviso('Escolha o kit para imprimir as etiquetas.','warn');return;}
 try{const r=await api('/kit/api/etiqueta-kit',{id,qtd:q,impressora:$('#impressora').value});aviso(`🖨 ${r.qtd} etiqueta(s) de ${r.sku} enviadas para a impressora.`,'ok');som(true);}catch(e){aviso(e.message,'err');som(false);}}
function canaisEscolhidos(){return [...document.querySelectorAll('#canais input:checked')].map(i=>i.value);}
async function carregarCanais(){try{const r=await api('/kit/api/canais');const salvo=JSON.parse(localStorage.getItem('canais')||'null');
 $('#canais').innerHTML=r.canais.map(c=>`<label style="margin-right:14px;font-size:16px;white-space:nowrap"><input type="checkbox" value="${c}" ${!salvo||salvo.includes(c)?'checked':''}> ${c}</label>`).join('')+(r.fora&&r.fora.length?` <span>(fora do app: ${r.fora.join(', ')})</span>`:'');
 $('#canais').onchange=()=>{localStorage.setItem('canais',JSON.stringify(canaisEscolhidos()));carregarFila();foco();};}catch(e){$('#canais').textContent='erro ao carregar';}}
async function carregarFila(){try{const r=await api('/kit/api/fila?canais='+encodeURIComponent(canaisEscolhidos().join(',')));
 $('#tabFila').innerHTML='<tr class="hist"><th style="text-align:left;padding:6px">Kit</th><th style="text-align:right;padding:6px">Só o kit (1 bipe)</th><th style="text-align:right;padding:6px">Kit + outras peças</th></tr>'+
 r.kits.map(k=>`<tr style="border-top:1px solid #e4e7ec"><td style="padding:8px 6px"><b>${k.nome}</b> <span class="hist">${k.sku}</span></td><td style="text-align:right;padding:8px 6px;font-size:24px;font-weight:700">${k.so}</td><td style="text-align:right;padding:8px 6px;font-size:20px">${k.misto}</td></tr>`).join('');
 $('#filaInfo').textContent=`${r.pendentes} separações pendentes nos marketplaces marcados (últimos dias)`+(r.carregando?` · ainda conferindo ${r.carregando}, os números podem subir`:'')+'. Atualiza sozinho a cada minuto.';
 }catch(e){$('#tabFila').innerHTML='<tr><td class="hist">erro ao carregar a fila</td></tr>';}}
carregarCanais().then(carregarFila);setInterval(carregarFila,60000);carregarKits();carregarResumo();foco();
</script></body></html>"""
