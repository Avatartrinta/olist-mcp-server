'use strict';
const app = document.getElementById('app');
const estado = { usuario: null, dias: 30, vez: 0 };

// Monta elementos com texto puro: nada que vem do marketplace vira HTML.
function h(tag, props, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const f of filhos.flat(3)) if (f !== null && f !== undefined && f !== false) e.append(f);
  return e;
}
let tempoAviso;
function avisar(texto) {
  const a = document.getElementById('aviso');
  a.textContent = texto; a.className = 'on';
  clearTimeout(tempoAviso); tempoAviso = setTimeout(() => { a.className = ''; }, 4500);
}
async function api(caminho, corpo) {
  let r;
  try {
    r = await fetch('/api/' + caminho, corpo === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) });
  } catch { throw new Error('Sem internet. Confira a conexão.'); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && caminho !== 'entrar') { estado.usuario = null; telaEntrar(); }
  if (!r.ok) throw new Error(d.erro || 'Algo falhou. Tente de novo.');
  return d;
}
// Desliga o botão enquanto trabalha e mostra o erro em português.
async function com(botao, texto, fn) {
  const antes = botao.textContent;
  botao.disabled = true; if (texto) botao.textContent = texto;
  try { return await fn(); } catch (e) { avisar(e.message); } finally { botao.disabled = false; botao.textContent = antes; }
}
const TZ = 'America/Sao_Paulo';
const fData = new Intl.DateTimeFormat('pt-BR', { timeZone: TZ, day: '2-digit', month: '2-digit' });
const fHora = new Intl.DateTimeFormat('pt-BR', { timeZone: TZ, day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const data = v => v ? fData.format(new Date(v)) : '';
const hora = v => v ? fHora.format(new Date(v)).replace(',', ' às') : '';
const reais = v => Number(v || 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
const ETAPA = { caminho: 'A caminho', chegou: 'Entregue na Pliar', responder: 'Responder no canal', analise: 'Em análise pelo canal', armazem: 'Vai para o armazém do canal', sem_retorno: 'Produto não volta', reembolsada: 'Reembolsada, pacote não confirmado' };
const ESTADO = { perfeito: 'Perfeito', errado: 'Produto errado', incompleto: 'Incompleto', avariado: 'Avariado', trocado: 'Usado ou trocado', vazio: 'Pacote vazio' };

function prazoEtq(d) {
  if (!d.prazo) return null;
  const falta = new Date(d.prazo) - Date.now();
  if (falta < 0) return h('span', { class: 'etq atencao' }, 'Venceu ' + data(d.prazo));
  return h('span', { class: 'etq' + (falta < 864e5 * 1.5 ? ' urgente' : '') }, 'Até ' + hora(d.prazo));
}

// ---------- acesso ----------
function telaEntrar() {
  const codigo = new URLSearchParams(location.hash.slice(1)).get('primeiro');
  const nome = h('input', { id: 'nome', autocomplete: 'username', required: true, maxlength: 40 });
  const senha = h('input', { id: 'senha', type: 'password', autocomplete: codigo ? 'new-password' : 'current-password', required: true, minlength: codigo ? 6 : null });
  const b = h('button', { class: 'botao cheio grande', style: 'margin-top:1rem' }, codigo ? 'Criar meu acesso' : 'Entrar');
  app.replaceChildren(h('main', { class: 'entrada' }, h('form', {
    class: 'cartao', onsubmit: ev => {
      ev.preventDefault();
      com(b, 'Entrando', async () => {
        estado.usuario = await api(codigo ? 'primeiro' : 'entrar', { nome: nome.value, senha: senha.value, codigo });
        history.replaceState(null, '', '/'); irPara();
      });
    } },
    logo(), h('h1', {}, 'Devoluções'),
    codigo && h('p', { class: 'suave' }, 'Primeiro acesso: escolha seu nome e uma senha de pelo menos 6 caracteres.'),
    h('label', { for: 'nome' }, 'Nome'), nome, h('label', { for: 'senha' }, 'Senha'), senha, b)));
}

const DESENHOS = {
  casos: 'M4 5h16v11H9l-5 4zM12 8v3M12 13.2v.01',
  painel: 'M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z', lista: 'M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01',
  receber: 'M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M8 8v8M12 8v8M16 8v8',
  chegadas: 'M3 6h11v10H3zM14 10h4l3 3v3h-7zM7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z', fotos: 'M4 8h3l2-3h6l2 3h3v11H4zM12 16.5a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', dados: 'M5 20V11M12 20V4M19 20v-6', conta: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM5 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5',
  certo: 'M5 12.5l4.5 4.5L19 7.5', seta: 'M9 6l6 6-6 6',
};
function icone(nome) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), d = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', 'aria-hidden': 'true', class: 'icone' })) s.setAttribute(k, v);
  d.setAttribute('d', DESENHOS[nome]); s.append(d);
  return s;
}
const logo = () => h('img', { class: 'logo', src: '/static/logo.png', alt: 'PLIAR', width: 76, height: 66 });
function moldura(aba, ...conteudo) {
  const bt = (id, texto) => h('button', { 'aria-current': aba === id ? 'page' : null, class: id === 'receber' ? 'principal' : null, onclick: () => { location.hash = id; } }, icone(id), h('span', {}, texto));
  app.replaceChildren(
    h('header', { class: 'topo' }, h('button', { class: 'marca', 'aria-label': 'PLIAR, ir para o painel', onclick: () => { location.hash = 'painel'; } }, logo(), h('span', {}, 'Devoluções')),
      h('div', {}, [['dados', 'Relatório'], ['fotos', 'Fotos'], ['conta', 'Conta']].map(([id, t]) => h('button', { class: 'so-cel', 'aria-label': t, 'aria-current': aba === id ? 'page' : null, onclick: () => { location.hash = id; } }, icone(id))))),
    h('nav', { class: 'menu', 'aria-label': 'Menu' }, bt('painel', 'Painel'), bt('chegadas', 'Chegadas'), bt('receber', 'Receber'), bt('lista', 'Devoluções'), bt('casos', 'Reclamações'), bt('dados', 'Relatório'), bt('fotos', 'Fotos'), bt('conta', 'Conta')),
    h('main', {}, ...conteudo));
}
const carregando = () => h('p', { class: 'vazio' }, 'Carregando');

// ---------- peças comuns ----------
const copiar = t => navigator.clipboard?.writeText(t).then(() => avisar('Copiado.'), () => avisar('Não consegui copiar.'));
const PAGOU = { pliar: 'pago pela Pliar', canal: 'pago pelo canal', confirmar: 'a confirmar no extrato' };
const DECISAO = { comprador: 'A favor do comprador', canal: 'O canal cobriu', pliar: 'A favor da Pliar', sem: 'Encerrada sem reembolso' };
const CONTESTOU = { aberta: 'Contestada, esperando', ganha: 'Contestação deu certo', perdida: 'Contestação não deu certo', nao: 'Não contestada' };
function etqCaso(d) {
  if (d.tipo === 'reembolso') return h('span', { class: 'etq' }, 'Pacote não confirmado');
  if (d.compensar_ate && new Date(d.compensar_ate) > new Date() && !d.contestacao) return h('span', { class: 'etq urgente' }, 'Pedir compensação até ' + hora(d.compensar_ate));
  return d.caso === 'encerrado' ? h('span', { class: 'etq' + ({ pliar: ' boa', canal: ' boa', comprador: ' atencao' }[d.decisao] || '') }, DECISAO[d.decisao]) : prazoEtq(d);
}
const linhaReembolso = d => Number(d.reembolso) > 0 && h('span', { class: 'forte' }, `Reembolso de ${reais(d.reembolso)}, ${PAGOU[d.pago_por]}`, Number(d.compensado) > 0 ? ` · compensação de ${reais(d.compensado)}` : '');
// o dia vem sem hora: monta no fuso daqui para não voltar um dia
const diaMes = t => t.slice(8, 10) + '/' + t.slice(5, 7);
const hojeISO = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/Sao_Paulo' });
const etqRegistro = ate => ate < hojeISO() ? h('span', { class: 'etq urgente' }, `Registro no T-REX venceu em ${diaMes(ate)}`)
  : h('span', { class: 'etq' + (new Date(ate) - new Date(hojeISO()) <= 2 * 864e5 ? ' urgente' : '') }, `Registrar no T-REX até ${diaMes(ate)}`);
function cartao(d, caso) {
  const it = d.itens[0], foto = it?.imagem;
  return h('li', {}, h('button', { class: 'item', onclick: () => { location.hash = 'devolucao/' + d.id; } },
    h('span', { class: 'linha' }, h('span', { class: 'canal' }, d.canal), caso === true || (d.tipo === 'reembolso' && !d.estado) ? etqCaso(d) : d.estado ? h('span', { class: 'etq' + (d.estado === 'perfeito' ? ' boa' : ' atencao') }, ESTADO[d.estado]) : prazoEtq(d)),
    h('span', { class: 'com-foto' }, foto && h('img', { src: foto, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }),
      h('span', { class: 'texto' }, h('span', { class: 'forte quebra curto' }, it ? `${it.quantidade}x ${it.nome}` : 'Produto não informado', d.itens.length > 1 ? ` e mais ${d.itens.length - 1}` : ''),
        h('span', {}, d.motivo, d.afeta_reputacao ? h('span', { class: 'etq urgente', style: 'margin-left:.4rem' }, 'Afeta a reputação') : null))),
    d.texto_comprador && h('span', { class: 'suave quebra' }, d.texto_comprador.length > 110 ? d.texto_comprador.slice(0, 110) + '…' : d.texto_comprador),
    caso !== true && d.registrar_ate && h('span', {}, etqRegistro(d.registrar_ate)),
    caso === true && linhaReembolso(d),
    caso === true && d.contestacao && h('span', { class: 'suave' }, CONTESTOU[d.contestacao]),
    h('span', { class: 'suave quebra rodape' }, `${d.pedido || 'Sem pedido'} · ${caso === true && d.reembolso_em ? data(d.reembolso_em) : reais(d.valor)}`, d.conferida_por ? ` · ${d.conferida_por}, ${data(d.recebida_em)}` : '')));
}
// Barras de uma cor só, com o valor escrito ao lado: a comparação é de tamanho, não de categoria.
function barras(linhas, texto = l => String(l.total)) {
  const maior = Math.max(1, ...linhas.map(l => l.total));
  return h('ul', { class: 'barras' }, linhas.map(l => h('li', { title: `${l.nome}: ${texto(l)}` }, h('span', { class: 'quebra curto' }, l.nome), h('span', { class: 'numero' }, texto(l)),
    h('span', { class: 'trilho' }, h('span', { style: `width:${Math.max(1.5, l.total / maior * 100)}%` })))));
}
const avisosDosCanais = canais => canais.filter(c => !c.ligado || c.erro).map(c => h('p', { class: 'nota' }, c.ligado
  ? `${c.canal}: a última leitura falhou (${c.erro}). ${c.ultimo_ok ? 'Os dados são de ' + hora(c.ultimo_ok) + '.' : ''}`
  : c.canal === 'Olist' ? 'Olist ainda não está ligado: a lista de peças e a busca por pedido não aparecem.' : `${c.canal} ainda não está ligado: as devoluções desse canal não aparecem.`));
const irLista = (filtro, canal = '') => { location.hash = `lista/${filtro}${canal ? '/' + encodeURIComponent(canal) : ''}`; };
const nDevolucoes = n => `${n} ${n === 1 ? 'devolução' : 'devoluções'}`;

// ---------- painel ----------
// Na ordem do trabalho. Cada tarefa diz o que é e leva para a lista certa.
const TAREFAS = [
  ['responder', 'Responder no canal', 'O marketplace espera a nossa resposta e tem prazo.', true],
  ['compensar', 'Pedir compensação à Shopee', 'A Shopee reembolsou o comprador e abriu prazo para a Pliar pedir o valor.', true],
  ['conferir', 'Conferir pacotes', 'Já entregues na Pliar. Abra, confira as peças e fotografe.'],
  ['atrasadas', 'Cobrar as atrasadas', 'Passaram da previsão ou pararam no caminho.'],
  ['registrar', 'Registrar no T-REX', 'FBA Onsite que já chegou. Falta registrar no T-REX (C Return), o site de devoluções da Amazon.', true],
  ['nota', 'Fazer a nota de devolução', 'Produto conferido, sem nota de devolução autorizada no Olist.'],
  ['contestando', 'Acompanhar contestações', 'Contestamos e o canal ainda não respondeu.'],
  ['resultado', 'Registrar o resultado', 'Conferidas sem anotar o que foi feito e se deu certo.'],
];
const alertaRegistro = k => (k.registrar_vencido > 0 || k.registrar_perto > 0) && h('span', { class: 'forte' }, [
  k.registrar_vencido > 0 && `${k.registrar_vencido} com prazo vencido`, k.registrar_perto > 0 && `${k.registrar_perto} ${k.registrar_perto === 1 ? 'vence' : 'vencem'} em até 2 dias`].filter(Boolean).join(', ') + '.');
async function telaPainel() {
  const vez = ++estado.vez;
  moldura('painel', carregando());
  let r;
  try { r = await api('painel?dias=' + estado.dias); } catch (e) { if (vez === estado.vez) moldura('painel', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  estado.usuario = r.usuario;
  const n = r.numeros, k = r.contagem, abertas = TAREFAS.filter(([id]) => k[id]), emDia = TAREFAS.filter(([id]) => !k[id]);
  const numero = (valor, rotulo, ajuda) => h('div', { class: 'cartao numero-grande' }, h('strong', {}, valor), h('span', { class: 'forte' }, rotulo), h('span', { class: 'suave' }, ajuda));
  moldura('painel', ...avisosDosCanais(r.canais),
    h('div', { class: 'cabeca' }, h('div', {}, h('h1', {}, `Olá, ${r.usuario.nome}`), h('p', { class: 'suave' }, abertas.length ? 'Comece pela primeira tarefa da lista.' : 'Tudo em dia por aqui.')),
      h('button', { class: 'botao cheio grande', onclick: () => { location.hash = 'receber'; } }, icone('receber'), 'Receber devolução')),
    h('section', {}, h('h2', {}, 'O que fazer agora'),
      h('ol', { class: 'tarefas' }, abertas.map(([id, titulo, ajuda, urgente]) => h('li', {}, h('button', { class: 'tarefa' + (urgente ? ' urgente' : ''), onclick: () => id === 'atrasadas' ? (location.hash = 'chegadas') : irLista(id) },
        h('strong', {}, String(k[id])), h('span', { class: 'texto' }, h('span', { class: 'forte' }, titulo), h('span', { class: 'suave' }, ajuda), id === 'registrar' && alertaRegistro(k)), icone('seta'))))),
      emDia.length > 0 && h('p', { class: 'suave em-dia' }, icone('certo'), 'Em dia: ' + emDia.map(([, t]) => t.toLowerCase().replace('t-rex', 'T-REX')).join(', ') + '.'),
      k.vencidas > 0 && h('p', { class: 'suave' }, `${nDevolucoes(k.vencidas)} já com prazo vencido, sem conferência no app. `, h('button', { class: 'elo', onclick: () => irLista('vencidas') }, 'Ver lista'))),
    r.urgentes.length > 0 && h('section', {}, h('h2', {}, 'Prazos mais próximos'), h('ul', { class: 'lista' }, r.urgentes.map(d => cartao(d)))),
    h('div', { class: 'cabeca' }, h('h2', {}, 'Números do período'), h('div', { class: 'abas', role: 'group', 'aria-label': 'Período' }, [7, 30, 60].map(d =>
      h('button', { 'aria-pressed': String(estado.dias === d), onclick: () => { estado.dias = d; telaPainel(); } }, `${d} dias`)))),
    h('div', { class: 'numeros' }, numero(String(n.total), 'Devoluções abertas', 'Pelos compradores, em todos os canais'), numero(reais(n.valor), 'Valor devolvido', 'Soma das devoluções do período'),
      numero(`${n.conferidas} de ${n.total}`, 'Conferidas no app', n.com_problema ? `${n.com_problema} com problema no produto` : 'Nenhuma com problema até agora'), numero(reais(n.recuperado), 'Recuperado', 'Contestações e reembolsos registrados')),
    h('section', {}, h('h2', {}, 'Por marketplace'), h('p', { class: 'suave' }, 'Toque em um canal para ver as devoluções dele. Na Amazon, a conta inclui reembolsos em que o pacote ainda não foi confirmado.'),
      h('ul', { class: 'canais' }, r.por_canal.map(c => h('li', {}, h('button', { class: 'cartao canal-cartao', onclick: () => irLista('todas', c.canal) },
        h('span', { class: 'linha' }, h('span', { class: 'canal' }, c.canal), icone('seta')), h('strong', {}, nDevolucoes(c.total)), h('span', { class: 'suave' }, reais(c.valor)),
        h('span', { class: 'mini' }, [['responder', 'para responder'], ['conferir', 'para conferir'], ['caminho', 'a caminho']].filter(([x]) => c[x]).map(([x, t]) => h('span', { class: 'etq' + (x === 'responder' ? ' urgente' : '') }, `${c[x]} ${t}`)))))))),
    h('div', { class: 'duas iguais' }, h('section', { class: 'cartao' }, h('h2', {}, 'Por que devolvem'), r.motivos.length ? barras(r.motivos) : h('p', { class: 'suave' }, 'Sem devoluções no período.')),
      h('section', { class: 'cartao' }, h('h2', {}, 'O que mais volta'), r.produtos.length ? barras(r.produtos) : h('p', { class: 'suave' }, 'Sem devoluções no período.'))));
}

// ---------- chegadas ----------
const dias = v => Math.floor((Date.now() - new Date(v)) / 864e5);
const haDias = n => n < 1 ? 'hoje' : n === 1 ? 'há 1 dia' : `há ${n} dias`;
const GRUPOS = [
  ['entregues', 'Entregues e ainda não bipadas', 'O canal diz que o pacote já está na Pliar. Se não estiver na bancada, procure e fale com a transportadora.', 'Nenhuma entrega sem bipe.'],
  ['atrasadas', 'Atrasadas ou paradas', 'Passaram da previsão ou estão há mais de 5 dias sem movimento. Cobre do canal com o rastreio.', 'Nenhuma atrasada.'],
  ['caminho', 'A caminho', 'Dentro do prazo, na ordem em que devem chegar.', 'Nada a caminho.'],
  ['postar', 'Comprador ainda não postou', 'Devolução aberta, sem postagem. Se o comprador não postar no prazo, o canal costuma encerrar.', 'Nenhuma esperando postagem.'],
  ['antigas', 'Entregues antes do app', 'Entregues até 26/12, antes de o app começar. Podem já ter passado pela bancada sem bipe.', 'Nenhuma.'],
];
function chegada(d) {
  const quando = d.entregue_em || (d.etapa === 'chegou' ? null : undefined), it = d.itens[0], copiar1 = h('button', { class: 'elo', onclick: () => copiar(d.rastreio) }, 'Copiar rastreio');
  const etq = d.etapa === 'chegou' ? h('span', { class: 'etq' + (d.grupo === 'entregues' && quando && dias(quando) >= 1 ? ' urgente' : '') }, quando ? `Entregue ${data(quando)}${dias(quando) >= 1 ? ', ' + haDias(dias(quando)) : ''}` : 'Entregue, sem data')
    : d.grupo === 'postar' ? d.postar_ate && h('span', { class: 'etq' + (dias(d.postar_ate) >= 0 ? ' atencao' : '') }, `Postar até ${data(d.postar_ate)}`)
      : d.previsao && new Date(d.previsao) < new Date() ? h('span', { class: 'etq urgente' }, `Previsão era ${data(d.previsao)}`)
        : d.grupo === 'atrasadas' ? h('span', { class: 'etq urgente' }, d.movimento_em ? `Parada ${haDias(dias(d.movimento_em))}` : `Postada ${haDias(dias(d.postada_em))}`)
          : h('span', { class: 'etq' }, d.previsao ? `Chega até ${data(d.previsao)}` : 'Sem previsão');
  return h('li', { class: 'cartao chegada' }, h('button', { class: 'abrir', onclick: () => { location.hash = 'devolucao/' + d.id; } },
    h('span', { class: 'linha' }, h('span', { class: 'canal' }, d.canal), etq),
    h('span', { class: 'com-foto' }, it?.imagem && h('img', { src: it.imagem, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'texto' },
      h('span', { class: 'forte quebra curto' }, it ? `${it.quantidade}x ${it.nome}` : 'Produto não informado'), h('span', { class: 'suave quebra' }, `${d.pedido} · ${reais(d.valor)}`))),
    d.etapa === 'caminho' && d.movimento && h('span', { class: 'suave quebra' }, `${data(d.movimento_em)}: ${d.movimento}`)),
    d.rastreio && h('div', { class: 'linha rastreio' }, h('span', { class: 'quebra' }, d.rastreio), copiar1));
}
async function telaChegadas(canal) {
  const vez = ++estado.vez;
  moldura('chegadas', carregando());
  let r;
  try { r = await api('chegadas?' + new URLSearchParams({ canal })); } catch (e) { if (vez === estado.vez) moldura('chegadas', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const total = r.por_canal.reduce((s, c) => s + c.n, 0);
  moldura('chegadas', h('h1', {}, 'Chegadas'), h('p', { class: 'suave' }, 'O que está voltando para a Pliar e o que já deveria ter chegado.'), ...avisosDosCanais(r.canais),
    h('div', { class: 'numeros resumo' }, GRUPOS.slice(0, 4).map(([g, t]) => h('button', { class: 'cartao numero-grande' + (g === 'atrasadas' && r.grupos[g].length ? ' alerta' : ''), onclick: () => document.getElementById('g-' + g).scrollIntoView({ behavior: 'smooth' }) }, h('strong', {}, String(r.grupos[g].length)), h('span', { class: 'forte' }, t)))),
    h('div', { class: 'abas canais-abas', role: 'group', 'aria-label': 'Marketplace' }, [{ canal: '', n: total }, ...r.por_canal].map(c =>
      h('button', { 'aria-pressed': String(canal === c.canal), onclick: () => { location.hash = 'chegadas' + (c.canal ? '/' + encodeURIComponent(c.canal) : ''); } }, c.canal || 'Todos os canais', h('span', {}, String(c.n))))),
    h('p', { class: 'nota' }, 'Amazon: do envio próprio, as devoluções pedidas aparecem aqui. Do FBA Onsite, a Amazon só informa os reembolsos, que ficam em Reembolsos e não provam que há pacote voltando. O pacote do Onsite entra nesta conta quando for bipado.'),
    r.armazem > 0 && h('p', { class: 'suave' }, `Mais ${nDevolucoes(r.armazem)} dos últimos 30 dias (Mercado Livre e Amazon) vão para o armazém do canal e não passam pela Pliar.`),
    GRUPOS.map(([g, t, ajuda, vazio]) => {
      const itens = r.grupos[g], corpo = itens.length ? h('ul', { class: 'lista' }, itens.map(chegada)) : h('p', { class: 'vazio' }, vazio);
      if (g === 'antigas') return itens.length > 0 && h('details', { id: 'g-' + g }, h('summary', {}, `${t} (${itens.length})`), h('p', { class: 'suave' }, ajuda), corpo);
      return h('section', { id: 'g-' + g }, h('h2', {}, `${t} (${itens.length})`), h('p', { class: 'suave' }, ajuda), corpo);
    }));
}

// ---------- lista ----------
const ABAS = [['responder', 'Responder no canal'], ['conferir', 'Para conferir'], ['caminho', 'A caminho'], ['atrasadas', 'Atrasadas'], ['compensar', 'Pedir compensação'], ['analise', 'Em análise pelo canal'], ['registrar', 'Registrar no T-REX'], ['nota', 'Falta a nota'], ['sem_nota', 'Chegaram sem nota'], ['contestando', 'Em contestação'], ['resultado', 'Falta o resultado'], ['conferidas', 'Conferidas'], ['vencidas', 'Prazo vencido'], ['todas', 'Todas']];
const VAZIO = { sem_nota: 'Tudo o que chegou tem nota de devolução.', compensar: 'Nenhuma compensação para pedir.', conferir: 'Nenhuma devolução entregue esperando conferência.', responder: 'Nenhum caso esperando resposta.', caminho: 'Nada a caminho.', atrasadas: 'Nenhuma atrasada.', analise: 'Nenhum caso em análise pelo canal.', registrar: 'Nenhuma devolução do FBA Onsite esperando registro no T-REX.', nota: 'Nenhuma conferida sem nota de devolução.', contestando: 'Nenhuma contestação esperando resposta.', resultado: 'Todas as conferidas têm resultado anotado.', conferidas: 'As devoluções conferidas aparecem aqui.', vencidas: 'Nenhuma com prazo vencido.', todas: 'Nenhuma devolução.' };
const EXPLICA = { sem_nota: 'O canal diz que voltaram para a Pliar, conferidas ou não, e não há nota de devolução autorizada no Olist. Confirme que o pacote chegou antes de fazer a nota.', compensar: 'Peça no site da Shopee antes do prazo e anote aqui o que foi feito.', responder: 'O canal espera a nossa resposta. Responda no site dele antes do prazo.', conferir: 'Pacotes entregues. Abra a devolução com o pacote na mão.', caminho: 'O comprador já postou ou vai postar. Nada a fazer agora.', atrasadas: 'Passaram da previsão de entrega ou estão sem movimento há mais de 5 dias.', analise: 'O canal está decidindo. Nada a fazer agora.', registrar: 'A Amazon dá 7 dias depois da chegada. Baixe a planilha, registre no T-REX (C Return) e marque aqui. Passe pelo menos uma vez por semana, sempre no mesmo dia.', nota: 'Abra a devolução para ver a nota preenchida.', contestando: 'Quando o canal responder, anote se deu certo.', resultado: 'Anote se houve contestação, o que foi feito e o valor recuperado.', conferidas: 'Pacotes já abertos e conferidos.', vencidas: 'Passou o prazo de contestar no canal. Se o pacote está aí, ainda vale conferir.', todas: 'Tudo o que foi lido dos canais.' };
// uma passada: baixar a planilha, preencher o T-REX e marcar tudo de uma vez
function passarTrex(lista) {
  const prontas = lista.filter(d => d.estado).map(d => d.id), n = prontas.length;
  let certeza = false;
  const marcar = h('button', { class: 'botao', onclick: () => {
    if (!certeza) { certeza = true; marcar.textContent = `Confirmar: ${n} ${n === 1 ? 'registrada' : 'registradas'} no T-REX`; return; }
    com(marcar, 'Salvando', async () => { const x = await api('t-rex', { ids: prontas }); avisar(`${nDevolucoes(x.feitas)} ${x.feitas === 1 ? 'marcada' : 'marcadas'} como registrada${x.feitas === 1 ? '' : 's'}.`); telaLista('registrar', ''); });
  } }, `Já registrei as ${n} conferidas`);
  return h('div', { class: 'linha-botoes' }, h('a', { class: 'botao cheio', style: 'text-decoration:none', href: '/api/t-rex.xlsx', download: '' }, 'Baixar planilha do T-REX'), n > 0 && marcar);
}
async function telaLista(filtro, canal) {
  const vez = ++estado.vez;
  if (!VAZIO[filtro]) filtro = 'conferir';
  const corpo = h('div', {}, carregando());
  const q = h('input', { id: 'q', type: 'search', placeholder: 'Produto, código ou pedido', 'aria-label': 'Buscar nas devoluções', enterkeyhint: 'search' });
  let espera, pedido = 0;
  q.oninput = () => { clearTimeout(espera); espera = setTimeout(carregar, 350); };
  moldura('lista', h('div', { class: 'cabeca' }, h('h1', {}, 'Devoluções'), h('div', { class: 'procura' }, q)), corpo);
  async function carregar() {
    const este = ++pedido;
    try {
      const d = await api('devolucoes?' + new URLSearchParams({ filtro, canal, q: q.value.trim() }));
      if (vez !== estado.vez || este !== pedido) return;
      estado.usuario = d.usuario;
      const lendo = d.canais.filter(c => c.ligado && !c.erro && !c.ultimo_ok && c.canal !== 'Olist').map(c => h('p', { class: 'nota boa' }, `Lendo as devoluções de ${c.canal} pela primeira vez. Leva alguns minutos.`));
      const total = d.por_canal.reduce((s, c) => s + c.n, 0), nomes = d.por_canal.map(c => c.canal);
      if (canal && !nomes.includes(canal)) d.por_canal.push({ canal, n: 0 });
      corpo.replaceChildren(...avisosDosCanais(d.canais), ...lendo,
        h('div', { class: 'abas canais-abas', role: 'group', 'aria-label': 'Marketplace' }, [{ canal: '', n: total }, ...d.por_canal].map(c =>
          h('button', { 'aria-pressed': String(canal === c.canal), onclick: () => irLista(filtro, c.canal) }, c.canal || 'Todos os canais', h('span', {}, String(c.n))))),
        h('div', { class: 'abas', role: 'group', 'aria-label': 'Situação' }, ABAS.filter(([k]) => d.contagem[k] || k === filtro || k === 'conferir').map(([k, t]) =>
          h('button', { 'aria-pressed': String(filtro === k), onclick: () => irLista(k, canal) }, t, h('span', {}, String(d.contagem[k]))))),
        h('p', { class: 'suave' }, EXPLICA[filtro]), filtro === 'registrar' && d.devolucoes.length > 0 && passarTrex(d.devolucoes),
        d.devolucoes.length ? h('ul', { class: 'lista' }, d.devolucoes.map(d => cartao(d))) : h('p', { class: 'vazio' }, q.value.trim() ? 'Nada encontrado com essa busca nesta situação.' : VAZIO[filtro]));
      corpo.querySelectorAll('.abas').forEach(a => { const b = a.querySelector('[aria-pressed=true]'); if (b) a.scrollLeft = b.offsetLeft - a.offsetLeft - 20; });
    } catch (e) { if (vez === estado.vez) corpo.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); }
  }
  await carregar();
}

// ---------- reclamações e reembolsos ----------
const visaoCasos = reembolsos => h('div', { class: 'abas', role: 'group', 'aria-label': 'O que ver' }, [['Reclamações', 'casos'], ['Reembolsos', 'casos/reembolsos']].map(([t, onde]) =>
  h('button', { 'aria-pressed': String(reembolsos === (t === 'Reembolsos')), onclick: () => { location.hash = onde; } }, t)));
const GRUPOS_CASO = [['responder', 'Precisa da Pliar', 'Responda no site do canal antes do prazo e anote aqui o que foi feito.', 'Nenhuma reclamação esperando a Pliar.'],
  ['analise', 'Em análise pelo canal', 'O canal está decidindo ou não pediu nada à Pliar. O produto não volta.', 'Nenhuma reclamação em análise.'],
  ['encerradas', 'Encerradas', 'Já decididas pelo canal, sem o produto voltar.', 'Nenhuma reclamação encerrada.']];
function campoBusca(aoMudar) {
  const q = h('input', { id: 'q', type: 'search', placeholder: 'Produto, código ou pedido', 'aria-label': 'Buscar', enterkeyhint: 'search' });
  let espera;
  q.oninput = () => { clearTimeout(espera); espera = setTimeout(aoMudar, 350); };
  return q;
}
async function telaReclamacoes() {
  const vez = ++estado.vez, corpo = h('div', {}, carregando());
  let grupo = '', pedido = 0;
  const q = campoBusca(() => carregar());
  moldura('casos', h('div', { class: 'cabeca' }, h('h1', {}, 'Reclamações'), h('div', { class: 'procura' }, q)), visaoCasos(false), corpo);
  async function carregar() {
    const este = ++pedido;
    try {
      let r = await api('reclamacoes?' + new URLSearchParams({ grupo: grupo || 'responder', q: q.value.trim() }));
      // sem nada esperando a Pliar, abre no que está em análise
      if (!grupo) { grupo = r.contagem.responder ? 'responder' : 'analise'; if (grupo === 'analise') r = await api('reclamacoes?' + new URLSearchParams({ grupo, q: q.value.trim() })); }
      if (vez !== estado.vez || este !== pedido) return;
      const [, , explica, vazio] = GRUPOS_CASO.find(([k]) => k === grupo);
      corpo.replaceChildren(h('div', { class: 'abas', role: 'group', 'aria-label': 'Situação' }, GRUPOS_CASO.map(([k, t]) =>
        h('button', { 'aria-pressed': String(k === grupo), onclick: () => { grupo = k; carregar(); } }, t, h('span', {}, String(r.contagem[k]))))),
      h('p', { class: 'suave' }, explica), r.devolucoes.length ? h('ul', { class: 'lista' }, r.devolucoes.map(d => cartao(d, true))) : h('p', { class: 'vazio' }, q.value.trim() ? 'Nada encontrado com essa busca.' : vazio));
    } catch (e) { if (vez === estado.vez) corpo.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); }
  }
  await carregar();
}
async function telaReembolsos() {
  const vez = ++estado.vez, corpo = h('div', {}, carregando()), lista = h('ul', { class: 'lista' });
  let periodo = '30', pagou = '', pagina = 0, pedido = 0;
  const q = campoBusca(() => carregar(true)), mais = h('button', { class: 'botao', style: 'margin:1rem auto;display:none' }, 'Mostrar mais');
  mais.onclick = () => com(mais, 'Carregando', () => { pagina++; return carregar(false); });
  moldura('casos', h('div', { class: 'cabeca' }, h('h1', {}, 'Reembolsos'), h('div', { class: 'procura' }, q)), visaoCasos(true), corpo, lista, mais);
  const numero = (valor, rotulo, ajuda) => h('div', { class: 'cartao numero-grande' }, h('strong', {}, reais(valor)), h('span', { class: 'forte' }, rotulo), h('span', { class: 'suave' }, ajuda));
  const abas = (rotulo, opcoes, atual, mudar) => h('div', { class: 'abas', role: 'group', 'aria-label': rotulo }, opcoes.map(([v, t]) => h('button', { 'aria-pressed': String(v === atual), onclick: () => { mudar(v); carregar(true); } }, t)));
  async function carregar(doInicio) {
    const este = ++pedido;
    if (doInicio) pagina = 0;
    try {
      const r = await api('reembolsos?' + new URLSearchParams({ periodo, pagou, pagina, q: q.value.trim() }));
      if (vez !== estado.vez || este !== pedido) return;
      if (doInicio) {
        lista.replaceChildren();
        corpo.replaceChildren(abas('Período', [['7', '7 dias'], ['30', '30 dias'], ['mes', 'Este mês'], ['passado', 'Mês passado'], ['tudo', 'Todo o período']], periodo, v => { periodo = v; }),
          h('div', { class: 'numeros' }, numero(r.valor, 'Voltou para compradores', `${r.total} ${r.total === 1 ? 'reembolso' : 'reembolsos'}`), numero(r.pliar, 'Saiu da Pliar', 'Descontado da venda'),
            numero(r.canal, 'O canal pagou', 'Não foi descontado da Pliar'), numero(r.compensado, 'Compensação recebida', 'A Shopee devolveu à Pliar'), Number(r.confirmar) > 0 && numero(r.confirmar, 'A confirmar', 'O desconto ainda não apareceu no extrato')),
          abas('Quem pagou', [['', 'Todos'], ['pliar', 'Pago pela Pliar'], ['canal', 'Pago pelo canal'], ['confirmar', 'A confirmar']], pagou, v => { pagou = v; }),
          h('div', {}, !r.mostrando && h('p', { class: 'vazio' }, 'Nenhum reembolso com esses filtros.')));
      }
      lista.append(...r.devolucoes.map(d => cartao(d, true)));
      mais.style.display = r.tem_mais ? 'block' : 'none';
    } catch (e) { if (vez === estado.vez) corpo.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); }
  }
  await carregar(true);
}

// ---------- receber ----------
async function telaReceber() {
  const vez = ++estado.vez;
  const campo = h('input', { id: 'codigo', placeholder: 'Pedido ou código da etiqueta', autocomplete: 'off', autocapitalize: 'characters', enterkeyhint: 'search', 'aria-label': 'Número do pedido ou código da etiqueta' });
  const ok = h('button', { class: 'botao' }, 'Buscar');
  const resultado = h('div', {}), corpo = h('div', {});
  const buscar = codigo => com(ok, 'Buscando', async () => { resultado.replaceChildren(); mostrarBusca(await api('buscar', { codigo }), resultado); });
  // sem "capture", o iPhone oferece tirar a foto na hora ou escolher uma já tirada
  const arquivo = h('input', { type: 'file', accept: 'image/*', 'aria-label': 'Ler foto da etiqueta', onchange: async () => {
    const arq = arquivo.files[0]; arquivo.value = '';
    if (!arq) return;
    resultado.replaceChildren(h('p', { class: 'nota', role: 'status' }, 'Lendo a etiqueta. Leva alguns segundos.')); foto.classList.add('ocupado'); arquivo.disabled = true;
    try {
      const r = await enviarFoto('/api/etiqueta', await reduzirFoto(arq, 2400));
      if (vez !== estado.vez) return;
      if (r.lidos[0]) campo.value = r.lidos[0];
      resultado.replaceChildren(); mostrarEtiqueta(r, resultado);
    } catch (e) { resultado.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); } finally { foto.classList.remove('ocupado'); arquivo.disabled = false; }
  } });
  const foto = h('label', { class: 'botao grande' }, icone('fotos'), 'Ler foto da etiqueta', arquivo);
  moldura('receber', h('h1', {}, 'Receber devolução'),
    h('ol', { class: 'passos' }, ['Bipe ou fotografe a etiqueta', 'Confira e fotografe', 'Faça a nota de devolução', 'Anote o resultado'].map((t, i) => h('li', {}, h('b', {}, String(i + 1)), t))),
    h('section', { class: 'cartao ler' },
      h('button', { class: 'botao cheio grande', onclick: () => abrirCamera(c => { campo.value = c.slice(0, 200); buscar(c); }) }, icone('receber'), 'Bipar etiqueta'),
      foto,
      h('form', { onsubmit: ev => { ev.preventDefault(); if (campo.value.trim()) buscar(campo.value); } }, campo, ok)),
    resultado, corpo);
  if (matchMedia('(pointer:fine)').matches) campo.focus(); // no computador o leitor USB digita direto aqui
  try {
    const d = await api('devolucoes?filtro=conferir');
    if (vez !== estado.vez) return;
    estado.usuario = d.usuario;
    corpo.replaceChildren(h('h2', {}, `Entregues esperando conferência (${d.devolucoes.length})`), d.devolucoes.length ? h('ul', { class: 'lista' }, d.devolucoes.map(d => cartao(d))) : h('p', { class: 'vazio' }, VAZIO.conferir));
  } catch (e) { if (vez === estado.vez) corpo.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); }
}
// A foto pode ser lida errado: mostra o que leu e a pessoa confirma tocando na devolução.
function mostrarEtiqueta(r, onde) {
  const caixa = h('div', {});
  if (r.devolucoes.length) caixa.append(h('p', {}, h('strong', {}, r.devolucoes.length === 1 ? 'É esta devolução? ' : 'Qual destas é a sua? '), 'Confira o pedido com a etiqueta e toque para abrir.'), h('ul', { class: 'lista' }, r.devolucoes.map(d => cartao(d))));
  else mostrarBusca(r, caixa);
  onde.replaceChildren(h('section', { style: 'margin-bottom:1.2rem' }, r.lidos.length > 0 && h('p', { class: 'nota boa' }, 'Li na etiqueta: ', h('span', { class: 'forte quebra' }, r.lidos.join(' · ')), '. Se estiver errado, corrija no campo acima e busque.'), caixa));
}
function mostrarBusca(r, onde) {
  if (r.devolucoes.length === 1) { location.hash = 'devolucao/' + r.devolucoes[0].id; return; }
  if (r.devolucoes.length) { onde.replaceChildren(h('h2', {}, 'Este código tem mais de uma devolução'), h('ul', { class: 'lista', style: 'margin-bottom:1rem' }, r.devolucoes.map(d => cartao(d)))); return; }
  if (r.venda) {
    const v = r.venda;
    const b = h('button', { class: 'botao cheio', onclick: () => com(b, 'Registrando', async () => { location.hash = 'devolucao/' + (await api('nova', { pedido: v.pedido })).id; }) }, 'Receber esta devolução');
    onde.replaceChildren(h('section', { class: 'cartao', style: 'margin-bottom:1rem' }, h('h2', {}, 'Achei a venda, mas sem devolução aberta no canal'),
      h('p', {}, `${v.canal}, pedido ${v.pedido}, ${v.numero ? `nota ${v.numero}, ` : ''}${reais(v.valor)}`), h('ul', {}, v.pecas.map(p => h('li', {}, `${p.quantidade}x ${p.nome}`))), b));
    return;
  }
  onde.replaceChildren(h('p', { class: 'nota' }, r.aviso), r.avulsa && receberAvulsa(r.avulsa));
}
// Pacote sem pedido identificado: a foto e o código ficam guardados mesmo assim.
function receberAvulsa(a) {
  const canal = h('select', { id: 'canal' }, h('option', { value: '' }, 'Escolha o canal'), a.canais.map(c => h('option', { value: c }, c)));
  const b = h('button', { class: 'botao', style: 'margin-top:.8rem' }, 'Receber sem o pedido');
  b.onclick = () => {
    if (!canal.value) { avisar('Escolha o canal do pacote.'); return; }
    com(b, 'Registrando', async () => { location.hash = 'devolucao/' + (await api('nova', { codigo: a.codigo, canal: canal.value })).id; });
  };
  return h('section', { class: 'cartao', style: 'margin-bottom:1rem' }, h('h2', {}, 'O pacote está na sua mão?'),
    h('p', {}, 'Receba mesmo assim e fotografe a etiqueta e o produto. O código fica guardado: ', h('span', { class: 'forte quebra' }, a.codigo)),
    h('label', { for: 'canal' }, 'Canal'), canal, b);
}

// ---------- câmera ----------
async function abrirCamera(aoLer) {
  if (!navigator.mediaDevices?.getUserMedia) { avisar('Este navegador não abre a câmera. Digite o número do pedido.'); return; }
  const video = h('video', { playsinline: true, muted: true, autoplay: true });
  video.muted = true;
  let fluxo, leitor, vivo = true;
  const fechar = () => { vivo = false; leitor?.reset(); fluxo?.getTracks().forEach(t => t.stop()); tela.remove(); removeEventListener('hashchange', fechar); };
  const tela = h('div', { class: 'camera', role: 'dialog', 'aria-label': 'Câmera' }, video, h('div', { class: 'mira' }),
    h('p', {}, 'Aponte para o código de barras ou QR da etiqueta'), h('button', { class: 'botao', onclick: fechar }, 'Fechar'));
  document.body.append(tela); addEventListener('hashchange', fechar);
  const leu = c => { if (!vivo || !c || c.trim().length < 6) return; fechar(); navigator.vibrate?.(80); aoLer(c); };
  try {
    fluxo = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } } });
    if (!vivo) { fluxo.getTracks().forEach(t => t.stop()); return; }
    video.srcObject = fluxo; await video.play();
  } catch (e) {
    fechar(); avisar(e.name === 'NotAllowedError' ? 'Libere a câmera para este site nas configurações do navegador.' : 'Não consegui abrir a câmera. Digite o número do pedido.'); return;
  }
  const FORMATOS = ['qr_code', 'code_128', 'code_39', 'ean_13', 'itf', 'data_matrix', 'pdf417'];
  try {
    if ('BarcodeDetector' in window) {
      const tem = await BarcodeDetector.getSupportedFormats();
      if (tem.includes('code_128') && tem.includes('qr_code')) {
        const det = new BarcodeDetector({ formats: FORMATOS.filter(f => tem.includes(f)) });
        while (vivo) {
          const achados = await det.detect(video).catch(() => []);
          if (achados.length) leu((achados.find(a => a.format === 'qr_code' && a.rawValue.includes('"id"')) || achados[0]).rawValue);
          await new Promise(r => setTimeout(r, 180));
        }
        return;
      }
    }
    // iPhone e navegadores sem leitor próprio
    if (!window.ZXing) await new Promise((ok, erro) => { const s = h('script', { src: '/static/zxing.min.js', onload: ok, onerror: erro }); document.head.append(s); });
    const Z = window.ZXing;
    const dicas = new Map([[Z.DecodeHintType.POSSIBLE_FORMATS, [Z.BarcodeFormat.QR_CODE, Z.BarcodeFormat.CODE_128, Z.BarcodeFormat.CODE_39, Z.BarcodeFormat.EAN_13, Z.BarcodeFormat.ITF, Z.BarcodeFormat.DATA_MATRIX]], [Z.DecodeHintType.TRY_HARDER, true]]);
    leitor = new Z.MultiFormatReader(); leitor.setHints(dicas);
    const tela2 = document.createElement('canvas');
    while (vivo) {
      if (video.videoWidth) {
        const e = Math.min(1, 1280 / video.videoWidth);
        tela2.width = video.videoWidth * e; tela2.height = video.videoHeight * e;
        tela2.getContext('2d', { willReadFrequently: true }).drawImage(video, 0, 0, tela2.width, tela2.height);
        try { leu(leitor.decodeWithState(new Z.BinaryBitmap(new Z.HybridBinarizer(new Z.HTMLCanvasElementLuminanceSource(tela2)))).getText()); } catch { /* nada neste quadro */ }
      }
      await new Promise(r => setTimeout(r, 150));
    }
  } catch { if (vivo) { fechar(); avisar('O leitor não abriu. Digite o número do pedido.'); } }
}

// ---------- conferência ----------
async function enviarFoto(caminho, arq) {
  let x;
  try { x = await fetch(caminho, { method: 'POST', headers: { 'X-Devolucoes': '1', 'Content-Type': 'application/octet-stream' }, body: arq }); } catch { throw new Error('Sem internet: a foto não subiu. Tente de novo.'); }
  const j = await x.json().catch(() => ({}));
  if (x.status === 401) { estado.usuario = null; telaEntrar(); }
  if (!x.ok) throw new Error(j.erro || 'A foto não subiu.');
  return j;
}
async function reduzirFoto(arq, lado = 1920) {
  if (!arq.type.startsWith('image/')) return arq;
  try {
    const img = await createImageBitmap(arq, { imageOrientation: 'from-image' });
    const e = Math.min(1, lado / Math.max(img.width, img.height));
    const c = h('canvas', { width: Math.round(img.width * e), height: Math.round(img.height * e) });
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return await new Promise(r => c.toBlob(b => r(b || arq), 'image/jpeg', .85));
  } catch { return arq; }
}
const miniatura = m => h('a', { href: '/midia/' + m.id, target: '_blank', rel: 'noopener' }, m.mime.startsWith('video/')
  ? h('video', { src: '/midia/' + m.id + '#t=0.1', preload: 'metadata', muted: true, playsinline: true }) : h('img', { src: '/midia/' + m.id, alt: 'Foto da devolução', loading: 'lazy' }));

function grupo(nome, titulo, opcoes, marcado, aoMudar) {
  return h('fieldset', { class: 'opcoes' }, h('legend', {}, titulo), Object.entries(opcoes).map(([k, t]) =>
    h('label', {}, h('input', { type: 'radio', name: nome, value: k, checked: marcado === k, onchange: () => aoMudar(k) }), h('span', {}, t))));
}

async function telaDetalhe(id) {
  const vez = ++estado.vez;
  moldura('receber', carregando());
  let r;
  try { r = await api('devolucoes/' + id); } catch (e) { if (vez === estado.vez) moldura('receber', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez === estado.vez) desenharDetalhe(r);
}
function desenharDetalhe(r, resultado = h('div', {}, blocoResultado(r))) {
  const d = r.devolucao, c = r.conferencia;
  const f = { estado: c?.estado, causa: c?.causa, destino: c?.destino, lacre: c?.lacre || '', embalagem: c?.embalagem || '' };
  const pecas = d.nota?.pecas?.length ? d.nota.pecas.map(p => ({ codigo: p.codigo, nome: p.nome, quantidade: p.quantidade }))
    : d.itens.map(i => ({ codigo: i.sku, nome: i.nome, quantidade: i.quantidade, imagem: i.imagem }));
  const falta = pecas.map(p => (c?.faltando || []).find(x => x.codigo === p.codigo && x.nome === p.nome)?.quantidade || 0);
  const fotos = h('div', { class: 'fotos' }, r.midias.map(miniatura));
  const enviando = h('p', { class: 'suave', role: 'status' });
  let pendentes = 0;
  const salvar = h('button', { class: 'botao cheio grande' }, c ? 'Salvar alterações' : 'Concluir conferência');
  async function enviar(ev) {
    const arqs = [...ev.target.files]; ev.target.value = '';
    pendentes += arqs.length; salvar.disabled = true;
    for (const a of arqs) {
      enviando.textContent = `Enviando ${pendentes} ${pendentes === 1 ? 'arquivo' : 'arquivos'}. Não feche a tela.`;
      try {
        const x = await fetch(`/api/devolucoes/${d.id}/midia`, { method: 'POST', headers: { 'X-Devolucoes': '1', 'Content-Type': 'application/octet-stream' }, body: await reduzirFoto(a) });
        const j = await x.json().catch(() => ({}));
        if (!x.ok) throw new Error(j.erro || 'O arquivo não subiu.');
        fotos.append(miniatura(j));
      } catch (e) { avisar(e instanceof TypeError ? 'Sem internet: o arquivo não subiu. Envie de novo.' : e.message); }
      pendentes--;
    }
    if (!pendentes) { enviando.textContent = ''; salvar.disabled = false; }
  }
  const escolher = (texto, attrs) => h('label', { class: 'botao' }, texto, h('input', { type: 'file', onchange: enviar, 'aria-label': texto, ...attrs }));
  const obs = h('textarea', { id: 'obs', placeholder: pecas.length ? '' : 'Escreva qual é o produto', rows: 3, maxlength: 2000 }); obs.value = c?.observacao || '';
  const blocoCausa = h('div', {}), blocoDestino = h('div', {});
  const PADRAO = { perfeito: ['comprador', 'venda'], errado: ['separacao', 'venda'], incompleto: ['nao_sei', 'analise'], avariado: ['transporte', 'analise'], trocado: ['comprador', 'analise'], vazio: ['nao_sei', 'nada'] };
  const pintar = () => {
    blocoCausa.replaceChildren(grupo('causa', 'Causa real', r.opcoes.causas, f.causa, v => { f.causa = v; }));
    blocoDestino.replaceChildren(grupo('destino', 'Destino do produto', r.opcoes.destinos, f.destino, v => { f.destino = v; }));
  };
  pintar();
  salvar.onclick = () => {
    if (!f.estado) { avisar('Marque o estado do produto.'); return; }
    if (f.estado !== 'perfeito' && !fotos.children.length) { avisar('Tire pelo menos uma foto do problema antes de concluir.'); fotos.parentNode.scrollIntoView({ behavior: 'smooth' }); return; }
    com(salvar, 'Salvando', async () => {
      const n = await api(`devolucoes/${d.id}/conferir`, { ...f, observacao: obs.value, faltando: pecas.map((p, i) => ({ codigo: p.codigo, nome: p.nome, quantidade: falta[i] })).filter(p => p.quantidade) });
      avisar('Conferência salva.'); desenharDetalhe(n, resultado); scrollTo(0, 0);
    });
  };
  const registro = c && d.canal === 'Amazon FBA Onsite' && h('button', { class: 'botao', style: 'margin-top:.6rem', onclick: () => com(registro, 'Salvando', async () => {
    desenharDetalhe(await api(`devolucoes/${d.id}/registrar`, { feito: !c.registrada_em }), resultado); }) }, c.registrada_em ? 'Desfazer' : 'Já registrei no T-REX');
  const g = r.registro;
  const linhaCopia = (nome, valor) => valor && h('div', { class: 'copia' }, h('span', { class: 'quebra' }, h('span', { class: 'suave' }, nome), h('span', { class: 'forte' }, valor)),
    h('button', { class: 'botao', type: 'button', 'aria-label': `Copiar ${nome}`, onclick: () => copiar(valor) }, 'Copiar'));
  const chegou = g && h('input', { type: 'date', id: 'chegou', value: g.chegou || '', max: g.hoje, onchange: () => chegou.value && com(chegou, 'Salvando', async () => { desenharDetalhe(await api(`devolucoes/${d.id}/chegada`, { dia: chegou.value }), resultado); avisar('Data de chegada salva.'); }) });
  const blocoRegistro = g && h('section', { class: 'cartao', id: 'registro' }, h('h2', {}, 'Registro no T-REX'),
    c?.registrada_em ? h('p', {}, `Registrada em ${hora(c.registrada_em)}.`) : g.ate ? h('p', {}, etqRegistro(g.ate)) : h('p', { class: 'suave' }, 'O prazo de 7 dias começa quando o pacote chega.'),
    h('label', { for: 'chegou' }, 'Chegou na Pliar em'), chegou,
    h('p', { class: 'suave' }, 'Corrija se o pacote chegou antes de ser bipado.'),
    linhaCopia('Número do pedido', d.pedido), linhaCopia('RMA ou rastreio', g.rma), g.anuncios.map(a => linhaCopia(`ASIN · ${a.quantidade}x ${a.nome}`, a.asin)), linhaCopia('Depósito', 'SFLK'),
    g.anuncios.length > 1 && h('p', { class: 'suave' }, 'O pedido tem mais de um produto. Registre só o que voltou.'),
    !g.anuncios.length && h('p', { class: 'suave' }, d.pedido ? 'A Amazon não informou o ASIN agora. Abra de novo em instantes.' : 'Sem o número do pedido não dá para buscar o ASIN. Use o código da etiqueta.'),
    c ? h('p', {}, 'Estado conferido: ', h('span', { class: 'forte' }, ESTADO[c.estado])) : h('p', { class: 'suave' }, 'Confira o produto antes de registrar.'),
    h('p', {}, h('a', { href: 'https://trex-ext-prod-na.amazon.com/', target: '_blank', rel: 'noopener noreferrer' }, 'Abrir o T-REX')), registro);
  const blocoNota = h('div', {}, r.nota_devolucao
    ? h('p', {}, h('span', { class: 'forte' }, `Nota ${r.nota_devolucao.numero}`), ` · ${r.nota_devolucao.situacao} · ${reais(r.nota_devolucao.valor)}`)
    : h('p', { class: 'suave' }, c ? 'Ainda não há nota de devolução deste pedido no Olist.' : 'Aparece aqui depois da conferência.'));
  if (r.emissao?.detalhe) blocoNota.append(h('p', { class: 'nota urgente' }, r.emissao.detalhe));
  // a nota que este app criou e não chegou a transmitir pode ser retomada
  if (c && c.estado !== 'vazio' && (!r.nota_devolucao || (r.emissao && r.emissao.estado !== 'transmitida'))) {
    const ver = h('button', { class: 'botao cheio', onclick: () => com(ver, 'Montando', async () => { blocoNota.replaceChildren(notaPreenchida(await api(`devolucoes/${d.id}/nota`), d.id, resultado)); }) }, 'Fazer nota de devolução');
    blocoNota.append(ver);
  }
  // reclamação sem devolução: não há pacote para conferir, a não ser que ele apareça
  const semPacote = d.tipo === 'reclamacao' && !c && d.etapa !== 'chegou';
  const talvezFechado = bloco => semPacote ? h('details', {}, h('summary', {}, 'O pacote chegou mesmo assim?'), bloco) : bloco;
  const linhaTab = (nome, valor) => valor && h('tr', {}, h('td', {}, nome), h('td', { style: 'white-space:normal' }, valor));
  moldura(semPacote ? 'casos' : 'receber',
    h('p', {}, h('button', { class: 'botao', onclick: () => history.length > 1 ? history.back() : (location.hash = 'lista') }, 'Voltar')),
    d.compensar_ate && new Date(d.compensar_ate) > new Date() && !r.resultado && h('p', { class: 'nota urgente' }, `A Shopee reembolsou o comprador. Peça a compensação no site da Shopee até ${hora(d.compensar_ate)} e anote abaixo o que foi feito.`),
    !semPacote && h('ol', { class: 'passos' }, [['Conferir', c, 'conferencia'], d.canal === 'Amazon FBA Onsite' && ['Registrar no T-REX', c?.registrada_em, 'registro'],
      ['Nota de devolução', r.nota_devolucao && !['Pendente', 'Rejeitada'].includes(r.nota_devolucao.situacao), 'nota'], ['Resultado', r.resultado && r.resultado.contestacao !== 'aberta', 'resultado']]
      .filter(Boolean).map(([t, feito, alvo], i) => h('li', { class: feito ? 'feito' : null }, h('button', { onclick: () => document.getElementById(alvo).scrollIntoView({ behavior: 'smooth' }) }, h('b', {}, feito ? icone('certo') : String(i + 1)), t, feito && h('span', { class: 'so-leitor' }, ', feito'))))),
    r.sugestao && h('div', { class: 'nota ' + ({ contestar: 'urgente', registrar: '' }[r.sugestao.tipo] ?? 'boa') }, h('strong', {}, `Conferida por ${c.conferida_por} em ${hora(c.recebida_em)}`), h('p', {}, r.sugestao.texto,
      r.sugestao.tipo === 'contestar' && d.prazo && new Date(d.prazo) > new Date() ? ` Prazo: ${hora(d.prazo)}.` : '')),
    c && blocoRegistro,
    h('div', { class: 'duas' },
      h('div', { class: 'pilha' },
        h('section', { class: 'cartao' },
          h('div', { class: 'linha' }, h('span', { class: 'suave' }, d.canal), prazoEtq(d)),
          h('h1', { style: 'margin:.3rem 0' }, d.motivo),
          d.itens[0] && h('p', { class: 'com-foto' }, d.itens[0].imagem && h('img', { src: d.itens[0].imagem, alt: '', referrerpolicy: 'no-referrer' }),
            h('span', { class: 'forte quebra' }, `${d.itens[0].quantidade}x ${d.itens[0].nome}`, d.itens.length > 1 ? ` e mais ${d.itens.length - 1}` : '')),
          d.texto_comprador && h('p', { class: 'quebra' }, '“' + d.texto_comprador + '”'),
          d.afeta_reputacao && h('p', {}, h('span', { class: 'etq urgente' }, 'Afeta a reputação')),
          d.fotos_comprador.length > 0 && h('div', {}, h('p', { class: 'suave' }, 'Fotos do comprador'), h('div', { class: 'fotos' }, d.fotos_comprador.map(u => h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, h('img', { src: u, alt: 'Foto enviada pelo comprador', loading: 'lazy', referrerpolicy: 'no-referrer' }))))),
          h('table', {}, h('tbody', {},
            h('tr', {}, h('td', {}, 'Pedido'), h('td', {}, d.pedido || 'Não identificado')),
            d.rastreio && h('tr', {}, h('td', {}, 'Rastreio'), h('td', { class: 'quebra', style: 'white-space:normal' }, d.rastreio)),
            h('tr', {}, h('td', {}, 'Situação'), h('td', { style: 'white-space:normal' }, ETAPA[d.etapa] || d.etapa)),
            h('tr', {}, h('td', {}, 'Valor'), h('td', {}, reais(d.valor))),
            linhaTab('Reclamação', { aberto: 'Aberta', encerrado: 'Encerrada' }[d.caso]), linhaTab('Decisão do canal', DECISAO[d.decisao]),
            Number(d.reembolso) > 0 && linhaTab('Reembolso ao comprador', `${reais(d.reembolso)}, ${PAGOU[d.pago_por]}`), Number(d.compensado) > 0 && linhaTab('Compensação do canal', reais(d.compensado)),
            d.etapa === 'caminho' && d.previsao && h('tr', {}, h('td', {}, 'Previsão de chegada'), h('td', {}, data(d.previsao))),
            d.entregue_em && h('tr', {}, h('td', {}, 'Entregue em'), h('td', {}, hora(d.entregue_em))),
            d.nota?.numero && h('tr', {}, h('td', {}, 'Nota de venda'), h('td', {}, d.nota.numero)))),
          d.pedido && h('button', { class: 'botao', onclick: () => copiar(d.pedido) }, 'Copiar pedido')),
        pecas.length > 0 && !semPacote && h('section', { class: 'cartao' }, h('h2', {}, d.nota?.pecas?.length ? 'Peças que devem estar no pacote' : 'Produtos que devem estar no pacote'),
          h('p', { class: 'suave' }, 'Marque quantas estão faltando.'),
          h('ul', { class: 'pecas' }, pecas.map((p, i) => {
            const n = h('output', {}, String(falta[i]));
            const muda = q => { falta[i] = Math.max(0, Math.min(Number(p.quantidade), falta[i] + q)); n.textContent = falta[i]; };
            return h('li', {}, p.imagem && h('img', { src: p.imagem, alt: '', referrerpolicy: 'no-referrer' }),
              h('div', { class: 'quebra' }, h('span', { class: 'forte' }, `${p.quantidade}x `), p.nome, p.codigo && h('div', { class: 'suave' }, p.codigo)),
              h('div', { class: 'passo', style: 'flex:none' }, h('button', { 'aria-label': 'Menos uma faltando: ' + p.nome, onclick: () => muda(-1) }, '−'), n, h('button', { 'aria-label': 'Mais uma faltando: ' + p.nome, onclick: () => muda(1) }, '+')));
          })))),
      semPacote ? resultado : null, talvezFechado(h('section', { class: 'cartao', id: 'conferencia' },
        h('h2', {}, 'Confira e fotografe'), h('p', { class: 'suave' }, 'Mostre a etiqueta, o pacote fechado e o produto. Vídeo sem cortes vale mais na contestação. Se o produto não estiver perfeito, a foto é obrigatória.'),
        fotos, enviando,
        h('div', { class: 'arquivos', style: 'margin-bottom:1.2rem' }, escolher('Tirar foto', { accept: 'image/*', capture: 'environment' }), escolher('Gravar vídeo', { accept: 'video/*', capture: 'environment' }), escolher('Escolher arquivos', { accept: 'image/*,video/*', multiple: true })),
        grupo('estado', 'Como o produto chegou', r.opcoes.estados, f.estado, v => { f.estado = v; [f.causa, f.destino] = PADRAO[v]; pintar(); }),
        blocoCausa, blocoDestino,
        d.canal === 'Amazon FBA Onsite' && [grupo('lacre', 'Lacre do produto (o T-REX pergunta)', r.opcoes.lacres, f.lacre, v => { f.lacre = v; }), grupo('embalagem', 'Embalagem do produto (o T-REX pergunta)', r.opcoes.embalagens, f.embalagem, v => { f.embalagem = v; })],
        h('label', { for: 'obs' }, 'Observação'), obs, h('div', { style: 'margin-top:1rem' }, salvar)))),
    !c && blocoRegistro,
    !semPacote && h('div', { class: 'duas', style: 'margin-top:1rem' }, h('section', { class: 'cartao', id: 'nota' }, h('h2', {}, 'Nota de devolução'), blocoNota), resultado));
}
function notaPreenchida(n, id, resultado) {
  const ciente = n.avisos.length > 0 && h('input', { type: 'checkbox', id: 'ciente' });
  const acao = h('div', { style: 'margin-top:1rem' });
  const inicio = () => {
    const b = h('button', { class: 'botao cheio grande', onclick: () => {
      if (ciente && !ciente.checked) { avisar('Leia os avisos e marque que está de acordo.'); return; }
      const sim = h('button', { class: 'botao cheio' }, 'Sim, transmitir'), nao = h('button', { class: 'botao', onclick: inicio }, 'Voltar');
      sim.onclick = async () => {
        nao.disabled = true;
        await com(sim, 'Transmitindo', async () => {
          let r;
          try { r = await api(`devolucoes/${id}/nota/transmitir`, { confirmo: true, total: n.total, ciente: !!ciente?.checked }); }
          catch (e) { acao.replaceChildren(h('p', { class: 'nota urgente', role: 'alert' }, e.message), h('button', { class: 'botao', onclick: () => telaDetalhe(id) }, 'Atualizar')); return; }
          desenharDetalhe(r, resultado); document.getElementById('nota').scrollIntoView(); avisar(`Nota ${r.nota_devolucao.numero}: ${r.nota_devolucao.situacao}.`);
        });
      };
      acao.replaceChildren(h('div', { class: 'nota', role: 'alert' }, h('strong', {}, `Transmitir esta nota de ${reais(n.total)} à Sefaz?`), h('p', {}, 'Ela passa a valer na hora. Para desfazer, só cancelando no Olist.'), h('div', { class: 'linha', style: 'justify-content:flex-start' }, sim, nao)));
    } }, 'Criar e transmitir a nota');
    acao.replaceChildren(b);
  };
  if (n.impede.length) acao.append(h('p', { class: 'nota urgente' }, 'Esta nota não pode ser feita pelo app: ' + n.impede.join(' ')));
  else if (n.falta) acao.append(h('p', { class: 'nota' }, n.falta + ' Enquanto isso, faça a nota no Olist.'));
  else inicio();
  const linha = (a, b) => h('tr', {}, h('td', {}, a), h('td', { class: 'quebra', style: 'white-space:normal' }, b));
  const cfops = [...new Set(n.itens.map(i => i.cfop).filter(Boolean))].join(', ');
  return h('div', {},
    h('p', { class: 'nota' }, 'Confira os dados. A nota só é criada quando você confirmar no fim.'),
    n.avisos.map(a => h('p', { class: 'nota urgente' }, a)),
    h('table', {}, h('tbody', {}, linha('Natureza', n.natureza), linha('CFOP', cfops || 'Confirmar'), linha('Finalidade', n.finalidade), linha('Cliente', `O mesmo da nota ${n.venda.numero}`),
      linha('Nota de venda', `${n.venda.numero}, de ${n.venda.data.split('-').reverse().join('/')}`), linha('Chave da venda', n.venda.chave), linha('Frete', n.frete))),
    h('h3', {}, 'Produtos'),
    h('table', {}, h('tbody', {}, n.itens.map(i => h('tr', {}, h('td', { class: 'quebra' }, `${i.quantidade}x ${i.nome}`, h('div', { class: 'suave' }, `${i.codigo} · NCM ${i.ncm}`)), h('td', {}, reais(i.total)))),
      n.desconto > 0 && linha('Desconto', '− ' + reais(n.desconto)), h('tr', {}, h('td', { class: 'forte' }, 'Total da nota'), h('td', { class: 'forte' }, reais(n.total))))),
    ciente && h('label', { class: 'ciente' }, ciente, 'Li os avisos e quero emitir assim mesmo.'), acao);
}
function blocoResultado(r) {
  const d = r.devolucao, x = r.resultado, f = { contestacao: x?.contestacao };
  const feito = h('textarea', { id: 'feito', rows: 3, maxlength: 2000, placeholder: 'Ex.: contestei no SAFE-T com 3 fotos' }); feito.value = x?.feito || '';
  const valor = h('input', { id: 'recuperado', inputmode: 'decimal', placeholder: '0,00', autocomplete: 'off', value: Number(x ? x.recuperado : d.compensado) ? Number(x ? x.recuperado : d.compensado).toFixed(2).replace('.', ',') : '' });
  const motivo = d.manual && h('input', { id: 'motivo', maxlength: 200, value: /^(Motivo não veio|Pacote sem pedido)/.test(d.motivo) ? '' : d.motivo, placeholder: 'Ex.: arrependimento, defeito' });
  const b = h('button', { class: 'botao cheio' }, 'Salvar resultado');
  b.onclick = () => {
    if (!f.contestacao) { avisar('Marque se houve contestação.'); return; }
    com(b, 'Salvando', async () => { const n = await api(`devolucoes/${d.id}/resultado`, { ...f, feito: feito.value, recuperado: valor.value, motivo: motivo ? motivo.value : '' }); avisar('Resultado salvo.'); bloco.replaceWith(blocoResultado(n)); });
  };
  const bloco = h('section', { class: 'cartao', id: 'resultado' }, h('h2', {}, 'O que foi feito e se deu certo'),
    x && h('p', { class: 'suave' }, `Registrado por ${x.por} em ${hora(x.alterado_em)}`),
    motivo && h('div', {}, h('label', { for: 'motivo' }, 'Motivo da devolução, se souber'), motivo),
    grupo('contestacao', 'Contestação', r.opcoes.contestacoes, f.contestacao, v => { f.contestacao = v; }),
    h('label', { for: 'feito' }, 'O que foi feito'), feito, h('label', { for: 'recuperado' }, 'Valor recuperado (R$)'), valor, h('div', { style: 'margin-top:1rem' }, b));
  return bloco;
}

// ---------- base de imagens ----------
const busca = { estado: 'problema', canal: '', q: '', dias: '' };
async function telaFotos() {
  const vez = ++estado.vez;
  let pagina = 0, pedido = 0;
  const lista = h('ul', { class: 'lista' }), total = h('p', { class: 'suave', role: 'status' }), mais = h('button', { class: 'botao', style: 'margin:1rem auto;display:none' }, 'Mostrar mais');
  const escolha = (id, rotulo, opcoes) => {
    const s = h('select', { id, onchange: () => { busca[id] = s.value; carregar(true); } }, opcoes.map(([v, t]) => h('option', { value: v, selected: busca[id] === v }, t)));
    return h('div', {}, h('label', { for: id }, rotulo), s);
  };
  const canal = h('div', {});
  const q = h('input', { id: 'q', type: 'search', value: busca.q, placeholder: 'Produto, código ou pedido', enterkeyhint: 'search' });
  let espera;
  q.oninput = () => { clearTimeout(espera); espera = setTimeout(() => { busca.q = q.value.trim(); carregar(true); }, 350); };
  const album = d => {
    const nome = d.itens[0]?.nome || 'Produto não identificado', resto = d.midias.length - 4;
    return h('li', { class: 'cartao album' }, h('div', { class: 'fotos' }, d.midias.slice(0, 4).map(miniatura)),
      h('button', { class: 'item', onclick: () => { location.hash = 'devolucao/' + d.id; } },
        h('span', { class: 'linha' }, h('span', { class: 'suave' }, d.canal), h('span', { class: 'etq' + (d.estado && d.estado !== 'perfeito' ? ' atencao' : '') }, ESTADO[d.estado] || 'Sem conferência')),
        h('span', { class: 'forte quebra' }, nome),
        d.observacao && h('span', { class: 'quebra' }, d.observacao),
        h('span', { class: 'suave quebra' }, `${d.pedido || 'Sem pedido'} · ${data(d.recebida_em || d.criada_em)}`, d.conferida_por ? ` · ${d.conferida_por}` : '', resto > 0 ? ` · mais ${resto} ${resto === 1 ? 'arquivo' : 'arquivos'}` : '')));
  };
  async function carregar(doInicio) {
    const este = ++pedido;
    if (doInicio) pagina = 0;
    try {
      const r = await api('fotos?' + new URLSearchParams({ ...busca, pagina }));
      if (vez !== estado.vez || este !== pedido) return;
      if (doInicio) { lista.replaceChildren(); if (!canal.firstChild) canal.append(escolha('canal', 'Canal', [['', 'Todos'], ...r.canais.map(c => [c, c])])); }
      lista.append(...r.devolucoes.map(album));
      total.textContent = r.total ? `${r.total} ${r.total === 1 ? 'devolução com imagem' : 'devoluções com imagens'}` : 'Nenhuma imagem com esses filtros. As fotos tiradas na conferência aparecem aqui.';
      mais.style.display = r.tem_mais ? 'block' : 'none';
    } catch (e) { if (vez === estado.vez) total.textContent = e.message; }
  }
  mais.onclick = () => com(mais, 'Carregando', () => { pagina++; return carregar(false); });
  moldura('fotos', h('h1', {}, 'Base de imagens'),
    h('div', { class: 'filtros' }, h('div', {}, h('label', { for: 'q' }, 'Buscar'), q),
      escolha('estado', 'Como chegou', [['problema', 'Com problema'], ...Object.entries(ESTADO), ['todas', 'Todas']]), canal,
      escolha('dias', 'Período', [['', 'Todo o período'], ['7', '7 dias'], ['30', '30 dias'], ['90', '90 dias']])),
    total, lista, mais);
  await carregar(true);
}

// ---------- dados ----------
const visaoRelatorio = lista => h('div', { class: 'abas', role: 'group', 'aria-label': 'Como ver o relatório' }, [['Lista', 'dados'], ['Gráficos', 'dados/graficos']].map(([t, onde]) =>
  h('button', { 'aria-pressed': String(lista === (t === 'Lista')), onclick: () => { location.hash = onde; } }, t)));
async function telaDados() {
  const vez = ++estado.vez;
  moldura('dados', carregando());
  let r;
  try { r = await api('resumo?dias=' + estado.dias); } catch (e) { if (vez === estado.vez) moldura('dados', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const tab = (titulo, linhas, vazio) => h('section', { class: 'cartao' }, h('h2', {}, titulo), linhas.length ? barras(linhas, l => `${l.total} · ${reais(l.valor)}`) : h('p', { class: 'suave' }, vazio));
  moldura('dados',
    h('div', { class: 'cabeca' }, h('h1', {}, `Relatório: ${nDevolucoes(r.total)} em ${r.dias} dias`), h('a', { class: 'botao', style: 'text-decoration:none', href: '/api/devolucoes.xlsx', download: '' }, 'Baixar tudo em Excel')), visaoRelatorio(false),
    h('div', { class: 'abas', role: 'group', 'aria-label': 'Período' }, [7, 30, 60].map(n => h('button', { 'aria-pressed': String(estado.dias === n), onclick: () => { estado.dias = n; telaDados(); } }, `${n} dias`))),
    h('div', { class: 'colunas' }, tab('Por canal', r.canal, 'Sem devoluções no período.'), tab('Por motivo', r.motivo, 'Sem devoluções no período.'), tab('Por causa real', r.causa, 'Aparece depois das primeiras conferências.'), tab('Por produto', r.produto, 'Sem devoluções no período.')));
}

// Uma devolução por linha, com os campos da planilha. No computador é tabela; no celular cada linha vira um bloco.
const rel = { q: '', periodo: '30', canal: '', situacao: 'todas', motivo: '', tipo: '', ordem: 'recentes', completa: false };
const PRINCIPAIS = ['pedido', 'aberta', 'canal', 'valor', 'produtos', 'motivo', 'onde', 'estado', 'decisao', 'reembolso', 'pago_por', 'feito', 'deu_certo', 'recuperado', 'nota_devolucao', 'falta'];
async function telaRelatorio() {
  const vez = ++estado.vez;
  let pagina = 0, pedido = 0, espera, colunas = [];
  const { completa, ...inicio } = rel, filtros = () => { const { completa: _, ...f } = rel; return new URLSearchParams(f); };
  const total = h('p', { role: 'status' }), cab = h('tr', {}), corpo = h('tbody', {});
  const tabela = h('div', { class: 'rolagem', tabindex: '0', role: 'region', 'aria-label': 'Lista de devoluções' }, h('table', { class: 'relatorio' + (completa ? ' completa' : '') }, h('thead', {}, cab), corpo));
  const mais = h('button', { class: 'botao', style: 'margin:1rem auto;display:none' }, 'Mostrar mais');
  const excel = h('a', { class: 'botao', style: 'text-decoration:none', download: '' }, 'Baixar esta lista em Excel');
  const escolha = (id, rotulo, opcoes) => {
    const s = h('select', { id: 'r-' + id, onchange: () => { rel[id] = s.value; carregar(true); } }, opcoes.map(([v, t]) => h('option', { value: v, selected: inicio[id] === v }, t)));
    return h('div', {}, h('label', { for: 'r-' + id }, rotulo), s);
  };
  const q = h('input', { id: 'q', type: 'search', value: rel.q, placeholder: 'Produto, código ou pedido', enterkeyhint: 'search' });
  q.oninput = () => { clearTimeout(espera); espera = setTimeout(() => { rel.q = q.value.trim(); carregar(true); }, 350); };
  const canal = h('div', {}), motivo = h('div', {});
  const todas = h('input', { type: 'checkbox', id: 'r-completa', checked: completa, onchange: () => { rel.completa = todas.checked; telaRelatorio(); } });
  const mostrar = () => PRINCIPAIS.map(id => colunas.find(c => c.id === id)).concat(rel.completa ? colunas.filter(c => !PRINCIPAIS.includes(c.id)) : []);
  const texto = (c, v) => v === null || v === undefined || v === '' ? '' : c.tipo === 'valor' ? reais(v) : c.tipo === 'data' ? String(v).slice(0, 10).split('-').reverse().join('/') : String(v);
  const linha = d => h('tr', {}, mostrar().map(c => {
    const t = texto(c, d[c.id]);
    return h('td', { class: `c-${c.id}${c.tipo === 'valor' ? ' numero' : ''}${t ? '' : ' sem'}`, 'data-nome': c.nome.replace(/[^?]$/, '$&:') + ' ' }, c.id === 'pedido' ? h('a', { href: '#devolucao/' + d.id }, t || 'Sem pedido') : h('span', { class: 'quebra' + (c.id === 'produtos' ? ' curto' : ''), title: c.id === 'produtos' ? t : null }, t));
  }));
  async function carregar(doInicio) {
    const este = ++pedido;
    if (doInicio) pagina = 0;
    excel.href = '/api/devolucoes.xlsx?' + filtros();
    try {
      const f = filtros(); f.set('pagina', pagina);
      const r = await api('relatorio?' + f);
      if (vez !== estado.vez || este !== pedido) return;
      colunas = r.colunas;
      if (doInicio) {
        corpo.replaceChildren(); cab.replaceChildren(...mostrar().map(c => h('th', { scope: 'col', class: `c-${c.id}${c.tipo === 'valor' ? ' numero' : ''}` }, c.nome)));
        if (!canal.firstChild) { canal.append(escolha('canal', 'Canal', [['', 'Todos'], ...r.canais.map(c => [c, c])])); motivo.append(escolha('motivo', 'Motivo', [['', 'Todos'], ...r.motivos.map(c => [c, c])])); }
      }
      corpo.append(...r.linhas.map(linha));
      total.replaceChildren(...(r.total ? [h('strong', {}, nDevolucoes(r.total)), ` · ${reais(r.valor)} em devoluções · ${reais(r.recuperado)} recuperados`] : ['Nenhuma devolução com esses filtros.']));
      tabela.style.display = r.total ? '' : 'none';
      mais.style.display = r.tem_mais ? 'block' : 'none';
    } catch (e) { if (vez === estado.vez && este === pedido) total.textContent = e.message; }
  }
  mais.onclick = () => com(mais, 'Carregando', () => { pagina++; return carregar(false); });
  moldura('dados', h('div', { class: 'cabeca' }, h('h1', {}, 'Relatório de devoluções'), excel), visaoRelatorio(true),
    h('div', { class: 'filtros seis' }, h('div', {}, h('label', { for: 'q' }, 'Buscar'), q),
      escolha('periodo', 'Período', [['7', '7 dias'], ['30', '30 dias'], ['60', '60 dias'], ['90', '90 dias'], ['mes', 'Este mês'], ['passado', 'Mês passado'], ['tudo', 'Todo o período']]),
      canal, escolha('situacao', 'Situação', [['todas', 'Todas'], ...ABAS.filter(([k]) => k !== 'todas')]), motivo,
      escolha('tipo', 'Tipo', [['', 'Devoluções e reclamações'], ['devolucao', 'Só devoluções'], ['reclamacao', 'Só reclamações sem devolução'], ['reembolso', 'Só reembolsos sem pacote confirmado']]),
      escolha('ordem', 'Ordem', [['recentes', 'Mais recentes'], ['antigas', 'Mais antigas'], ['valor', 'Maior valor']])),
    h('div', { class: 'cabeca' }, total, h('label', { class: 'ciente', for: 'r-completa' }, todas, 'Mostrar todas as colunas')), tabela, mais);
  await carregar(true);
}

// ---------- conta ----------
async function telaConta() {
  const vez = ++estado.vez;
  if (!estado.usuario) { try { estado.usuario = (await api('devolucoes')).usuario; } catch { return; } }
  const sair = h('button', { class: 'botao', onclick: () => com(sair, 'Saindo', async () => { await api('sair', {}); estado.usuario = null; history.replaceState(null, '', '/'); telaEntrar(); }) }, 'Sair');
  const equipe = h('div', {});
  moldura('conta', h('div', { class: 'pilha', style: 'max-width:560px' }, h('section', { class: 'cartao' }, h('h2', {}, estado.usuario.nome), sair), equipe));
  if (!estado.usuario.admin) return;
  const pintar = r => {
    const nome = h('input', { id: 'n', required: true, maxlength: 40, autocomplete: 'off' }), senha = h('input', { id: 's', required: true, minlength: 6, autocomplete: 'off' });
    const b = h('button', { class: 'botao cheio', style: 'margin-top:1rem' }, 'Criar acesso');
    equipe.replaceChildren(h('section', { class: 'cartao' }, h('h2', {}, 'Equipe'), h('table', {}, h('tbody', {}, r.equipe.map(p => {
      const bt = h('button', { class: 'botao', onclick: () => com(bt, 'Salvando', async () => pintar(await api('equipe', { id: p.id, ativo: !p.ativo }))) }, p.ativo ? 'Desativar' : 'Reativar');
      return h('tr', {}, h('td', {}, p.nome), h('td', {}, p.admin ? 'Administrador' : bt));
    }))),
    h('form', { onsubmit: ev => { ev.preventDefault(); com(b, 'Criando', async () => { pintar(await api('equipe', { nome: nome.value, senha: senha.value })); avisar('Acesso criado. Passe o nome e a senha para a pessoa.'); }); } },
      h('label', { for: 'n' }, 'Nome da pessoa'), nome, h('label', { for: 's' }, 'Senha para ela entrar'), senha, b)));
  };
  try { const r = await api('equipe'); if (vez === estado.vez) pintar(r); } catch (e) { avisar(e.message); }
}

function irPara() {
  if (location.hash.startsWith('#primeiro=')) { telaEntrar(); return; }
  const [t, id, canal] = location.hash.slice(1).split('/');
  scrollTo(0, 0);
  if (t === 'devolucao' && /^\d+$/.test(id)) telaDetalhe(id);
  else if (t === 'fotos') telaFotos();
  else if (t === 'dados') id === 'graficos' ? telaDados() : telaRelatorio();
  else if (t === 'casos') id === 'reembolsos' ? telaReembolsos() : telaReclamacoes();
  else if (t === 'conta') telaConta();
  else if (t === 'receber') telaReceber();
  else if (t === 'chegadas') telaChegadas(decodeURIComponent(id || ''));
  else if (t === 'lista') telaLista(id || 'conferir', decodeURIComponent(canal || ''));
  else telaPainel();
}
addEventListener('hashchange', irPara);
irPara();
