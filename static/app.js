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
  estado.vez++; // a tela que pediu os dados não pode cobrir a de entrada
  const codigo = new URLSearchParams(location.hash.slice(1)).get('primeiro');
  const nome = h('input', { id: 'nome', autocomplete: 'username', required: true, maxlength: 40 });
  const senha = h('input', { id: 'senha', type: 'password', autocomplete: codigo ? 'new-password' : 'current-password', required: true, minlength: codigo ? 8 : null });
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
    codigo && h('p', { class: 'suave' }, 'Primeiro acesso: escolha seu nome e uma senha de pelo menos 8 caracteres.'),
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
// cada marketplace com a sua cor, sempre com o nome escrito
const selo = canal => h('span', { class: 'canal', 'data-c': canal.split(' ')[0] }, canal);
const logo = () => h('img', { class: 'logo', src: '/static/logo.png', alt: 'PLIAR', width: 76, height: 66 });
function moldura(aba, ...conteudo) {
  const bt = (id, texto) => h('button', { 'aria-current': aba === id ? 'page' : null, class: id === 'receber' ? 'principal' : null, onclick: () => { location.hash = id; } }, icone(id), h('span', {}, texto));
  app.replaceChildren(
    h('header', { class: 'topo' }, h('button', { class: 'marca', 'aria-label': 'PLIAR, ir para o painel', onclick: () => { location.hash = 'painel'; } }, logo(), h('span', {}, 'Devoluções')),
      h('div', {}, [['dados', 'Relatório'], ['fotos', 'Fotos'], ['conta', 'Conta']].map(([id, t]) => h('button', { class: 'so-cel', 'aria-label': t, 'aria-current': aba === id ? 'page' : null, onclick: () => { location.hash = id; } }, icone(id))))),
    h('nav', { class: 'menu', 'aria-label': 'Menu' }, bt('painel', 'Painel'), bt('chegadas', 'Chegadas'), bt('receber', 'Receber'), bt('lista', 'Devoluções'), bt('casos', 'Reclamações'), bt('dados', 'Relatório'), bt('fotos', 'Fotos'), bt('conta', 'Conta')),
    h('main', {}, faixa(), ...conteudo));
  // no celular as abas rolam para o lado: mostra a que está marcada
  document.querySelectorAll('main .abas [aria-pressed=true]').forEach(b => { const a = b.parentNode; if (b.offsetLeft + b.offsetWidth > a.offsetLeft + a.clientWidth) a.scrollLeft = b.offsetLeft - a.offsetLeft - 16; });
}
// Faixa vermelha em todas as telas, só quando algo vence hoje.
function faixa() {
  const a = estado.alerta;
  if (!a?.n) return h('div', { id: 'faixa', hidden: true });
  const onde = a.canais.map(c => c.startsWith('Amazon') ? 'na Amazon' : c === 'Mercado Livre' ? 'no Mercado Livre' : c === 'TikTok Shop' ? 'no TikTok' : c === 'Shein' ? 'na Shein' : 'em ' + c);
  return h('button', { id: 'faixa', class: 'faixa', onclick: () => irLista('vence_hoje') }, h('span', {}, `${nDevolucoes(a.n)} ${a.n === 1 ? 'vence' : 'vencem'} hoje. Resolva ${[...new Set(onde)].join(' e ')}.`), h('b', {}, 'Ver'));
}
async function lerAlerta() {
  if (!estado.usuario && location.hash.startsWith('#primeiro=')) return;
  try { estado.alerta = await api('alerta'); document.getElementById('faixa')?.replaceWith(faixa()); } catch { /* a faixa volta na próxima leitura */ }
}
const carregando = () => h('p', { class: 'vazio' }, 'Carregando');

// ---------- peças comuns ----------
const copiar = t => navigator.clipboard?.writeText(t).then(() => avisar('Copiado.'), () => avisar('Não consegui copiar.'));
const PAGOU = { pliar: 'pago pela Pliar', canal: 'pago pelo canal', confirmar: 'a confirmar no extrato' };
const DECISAO = { comprador: 'A favor do comprador', canal: 'O canal cobriu', pliar: 'A favor da Pliar', sem: 'Encerrada sem reembolso' };
const CONTESTOU = { aberta: 'Contestada, esperando', ganha: 'Contestação deu certo', perdida: 'Contestação não deu certo', nao: 'Não contestada' };
function etqCaso(d) {
  if (d.tipo === 'reembolso') return h('span', { class: 'etq' }, 'Pacote não confirmado');
  if (d.compensar_ate && new Date(d.compensar_ate) > new Date() && !d.contestacao) return h('span', { class: 'etq urgente' }, (d.canal === 'Shein' ? 'Recorrer do frete até ' : 'Pedir compensação até ') + hora(d.compensar_ate));
  return d.caso === 'encerrado' ? h('span', { class: 'etq' + ({ pliar: ' boa', canal: ' boa', comprador: ' atencao' }[d.decisao] || '') }, DECISAO[d.decisao]) : prazoEtq(d);
}
const linhaReembolso = d => Number(d.reembolso) > 0 && h('span', { class: 'forte' }, `Reembolso de ${reais(d.reembolso)}, ${PAGOU[d.pago_por]}`, Number(d.compensado) > 0 ? ` · compensação de ${reais(d.compensado)}` : '');
// o dia vem sem hora: monta no fuso daqui para não voltar um dia
const diaMes = t => t.slice(8, 10) + '/' + t.slice(5, 7);
const hojeISO = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/Sao_Paulo' });
const etqRegistro = ate => ate < hojeISO() ? h('span', { class: 'etq urgente' }, `Registro no T-REX venceu em ${diaMes(ate)}`)
  : h('span', { class: 'etq' + (new Date(ate) - new Date(hojeISO()) <= 2 * 864e5 ? ' urgente' : '') }, `Registrar no T-REX até ${diaMes(ate)}`);
function cartao(d, caso) {
  const it = d.itens[0], foto = it?.imagem || d.foto;
  return h('li', {}, h('button', { class: 'item', onclick: () => { location.hash = 'devolucao/' + d.id; } },
    h('span', { class: 'linha' }, selo(d.canal), caso === true || (d.tipo === 'reembolso' && !d.estado) ? etqCaso(d) : d.estado ? h('span', { class: 'etq' + (d.estado === 'perfeito' ? ' boa' : ' atencao') }, ESTADO[d.estado]) : prazoEtq(d)),
    h('span', { class: 'com-foto' }, foto && h('img', { src: foto, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }),
      h('span', { class: 'texto' }, h('span', { class: 'forte quebra curto' }, it ? `${it.quantidade}x ${it.nome}` : 'Produto não informado', d.itens.length > 1 ? ` e mais ${d.itens.length - 1}` : ''),
        h('span', {}, d.motivo, d.afeta_reputacao ? h('span', { class: 'etq urgente', style: 'margin-left:.4rem' }, 'Afeta a reputação') : null))),
    d.texto_comprador && h('span', { class: 'suave quebra' }, d.texto_comprador.length > 110 ? d.texto_comprador.slice(0, 110) + '…' : d.texto_comprador),
    caso !== true && d.registrar_ate && h('span', {}, etqRegistro(d.registrar_ate)),
    caso === true && linhaReembolso(d),
    d.sem_resposta && h('span', { class: 'etq urgente' }, 'Aprovada sozinha: ninguém respondeu no prazo'),
    caso === true && d.contestacao && h('span', { class: 'suave' }, CONTESTOU[d.contestacao]),
    h('span', { class: 'suave quebra rodape' }, `${d.pedido || 'Sem pedido'} · ${caso === true && d.reembolso_em ? data(d.reembolso_em) : reais(d.valor)}`, d.conferida_por ? ` · ${d.conferida_por}, ${data(d.recebida_em)}` : '')));
}
// Barras de uma cor só, com o valor escrito ao lado: a comparação é de tamanho, não de categoria.
function barras(linhas, texto = l => String(l.total)) {
  const maior = Math.max(1, ...linhas.map(l => l.total));
  return h('ul', { class: 'barras' }, linhas.map(l => h('li', { title: `${l.nome}: ${texto(l)}` }, h('span', { class: 'quebra curto' }, l.nome), h('span', { class: 'numero' }, texto(l)),
    h('span', { class: 'trilho' }, h('span', { style: `width:${Math.max(1.5, l.total / maior * 100)}%` })))));
}
const avisosDosCanais = canais => canais.filter(c => !c.ligado || c.erro || c.parado).map(c => h('p', { class: 'nota' }, c.ligado && !c.erro
  ? `${c.canal}: sem leitura nova desde ${hora(c.ultimo_ok)}. Os dados podem estar atrasados.` : c.ligado
  ? `${c.canal}: a última leitura falhou (${c.erro}). ${c.ultimo_ok ? 'Os dados são de ' + hora(c.ultimo_ok) + '.' : ''}`
  : c.canal === 'Olist' ? 'Olist ainda não está ligado: a lista de peças e a busca por pedido não aparecem.' : `${c.canal} ainda não está ligado: as devoluções desse canal não aparecem.`));
const irLista = (filtro, canal = '') => { location.hash = `lista/${filtro}${canal ? '/' + encodeURIComponent(canal) : ''}`; };
const nDevolucoes = n => `${n} ${n === 1 ? 'devolução' : 'devoluções'}`;

// ---------- painel ----------
// O caminho da devolução e de quem é a vez em cada ponto.
const FASES = [['aberto', 'Aberta', 'Pliar ou canal'], ['caminho', 'A caminho', 'Transporte'], ['conferir', 'Conferir', 'Recebimento'], ['nota', 'Nota e estoque', 'Fiscal'], ['dinheiro', 'Dinheiro', 'Administrativo'], ['encerrado', 'Encerrada', 'Ninguém']];
function deQuemEAVez(r) {
  const d = r.devolucao, aberta = r.resultado?.contestacao === 'aberta';
  if (d.etapa === 'reembolsada' && !r.conferencia) return { caminho: 'O canal já devolveu o dinheiro ao comprador. O pacote ainda não foi bipado.', dinheiro: aberta ? 'Contestação aberta: esperando o canal responder.' : 'Reembolso há mais de 30 dias, sem pacote. Verificar o que houve e anotar o resultado.', encerrado: 'Resultado anotado.' }[r.fase];
  if (['armazem', 'sem_retorno'].includes(d.etapa) && !r.conferencia) return { aberto: 'O caso segue aberto no canal, e o produto não volta para a Pliar.', dinheiro: aberta ? 'Contestação aberta: esperando o canal responder.' : 'Falta confirmar no extrato quem pagou o reembolso.', encerrado: 'O produto não volta para a Pliar e o caso está encerrado.' }[r.fase];
  return { aberto: d.etapa === 'analise' ? 'O canal está decidindo. A Pliar não precisa fazer nada agora.' : 'Vez da Pliar: responder no site do canal.',
    caminho: 'Vez do transporte. O pacote ainda não chegou.', conferir: r.conferencia ? 'Vez do recebimento: registrar no T-REX.' : 'Vez do recebimento: conferir e fotografar.',
    nota: r.estoque.aberto ? (r.estoque.impede || r.estoque.estado ? 'Nota autorizada. Falta alguém resolver o estoque.' : 'Nota autorizada. O app dá entrada no estoque em alguns minutos.') : r.nota_devolucao ? 'Vez do fiscal: conferir e autorizar a nota no Olist.' : 'Vez do fiscal: criar a nota de devolução.',
    dinheiro: aberta ? 'Contestação aberta: esperando o canal responder.' : d.pago_por === 'confirmar' && r.resultado ? 'Falta confirmar no extrato quem pagou o reembolso.' : 'Vez do administrativo: anotar o resultado e o valor recuperado.',
    encerrado: 'Produto, nota e dinheiro resolvidos.' }[r.fase];
}
const blocoFase = r => r.fase && h('section', { class: 'cartao fase' }, h('ol', { class: 'trilho', 'aria-hidden': 'true' }, FASES.map(([id]) => h('li', { class: FASES.findIndex(f => f[0] === r.fase) >= FASES.findIndex(f => f[0] === id) ? 'ja' : null }))),
  h('p', {}, h('span', { class: 'forte' }, `Etapa ${FASES.findIndex(f => f[0] === r.fase) + 1} de 6, ${FASES.find(f => f[0] === r.fase)[1].toLowerCase()}. `), deQuemEAVez(r), r.fase !== 'encerrado' && h('span', { class: 'suave' }, r.responsavel ? ` Responsável: ${r.responsavel}.` : ' Etapa sem responsável definido.')));
// Na ordem do trabalho. Cada tarefa diz o que é e leva para a lista certa.
const TAREFAS = [
  ['sem_chegar', 'Pedir mais tempo ao canal', 'O prazo para contestar acaba em até 3 dias e o pacote ainda não chegou. Vencido, o canal aceita a devolução sozinho.', true],
  ['responder', 'Responder no canal', 'O marketplace espera a nossa resposta e tem prazo.', true],
  ['compensar', 'Pedir compensação ao canal', 'Shopee: reembolsou o comprador e abriu prazo para a Pliar pedir o valor. Shein: dá para recorrer do frete da devolução.', true],
  ['conferir', 'Conferir pacotes', 'Já entregues na Pliar. Abra, confira as peças e fotografe.'],
  ['perdidas', 'Conferir perdidas no transporte', 'O Mercado Livre perdeu o pacote e não vi o pagamento.'],
  ['contestar', 'Contestar no canal', 'Avaria no transporte ou erro do cliente. Conteste no site do canal com as fotos e anote o resultado.', true],
  ['atrasadas', 'Cobrar as atrasadas', 'Passaram da previsão ou pararam no caminho.'],
  ['registrar', 'Registrar no T-REX', 'FBA Onsite que já chegou. Falta registrar no T-REX (C Return), o site de devoluções da Amazon.', true],
  ['nota', 'Fazer a nota de devolução', 'Produto conferido, sem nota de devolução autorizada no Olist.'],
  ['estoque', 'Resolver o estoque', 'A nota foi autorizada, mas o produto não entrou no estoque sozinho.'],
  ['contestando_parada', 'Cobrar resposta da contestação', 'Contestada há mais de 7 dias e sem resposta anotada. Abra o caso no site do canal e atualize o resultado.', true],
  ['contestando', 'Acompanhar contestações', 'Contestamos e o canal ainda não respondeu.'],
  ['resultado', 'Registrar o resultado', 'Conferidas sem anotar o que foi feito e se deu certo.'],
  ['sem_pacote', 'Verificar reembolsos sem pacote', 'O canal devolveu o dinheiro há mais de 30 dias e nenhum pacote foi bipado.'],
];
const alertaRegistro = k => (k.registrar_vencido > 0 || k.registrar_perto > 0) && h('span', { class: 'forte' }, [
  k.registrar_vencido > 0 && `${k.registrar_vencido} com prazo vencido`, k.registrar_perto > 0 && `${k.registrar_perto} ${k.registrar_perto === 1 ? 'vence' : 'vencem'} em até 2 dias`].filter(Boolean).join(', ') + '.');
// "?" ao lado do título: abre a explicação ali mesmo, no toque ou no teclado.
function ajuda(titulo, texto) {
  const t = h('p', { class: 'ajuda', hidden: true }, texto);
  const b = h('button', { class: 'duvida', 'aria-label': 'O que é: ' + titulo, 'aria-expanded': 'false', onclick: ev => { ev.stopPropagation(); t.hidden = !t.hidden; b.setAttribute('aria-expanded', String(!t.hidden)); } }, '?');
  return [b, t];
}
const FAIXAS = [['vence_7', 'Até 7 dias'], ['vence_3', 'Até 3 dias'], ['vence_hoje', 'Último dia'], ['vencidas', 'Vencidas']];
function faixasDePrazo(k, atual, canal = '') {
  const [b, t] = ajuda('Prazo para resolver', 'Conta o que ainda depende da Pliar: responder no canal, conferir o pacote entregue, pedir compensação à Shopee e registrar no T-REX. O que está a caminho não entra.');
  return h('section', {}, h('div', { class: 'titulo' }, h('h2', {}, 'Prazo para resolver'), b), t,
    h('div', { class: 'prazos' }, FAIXAS.map(([id, nome]) => h('button', { class: 'prazo ' + id, 'aria-pressed': atual === undefined ? null : String(atual === id), onclick: () => irLista(id, canal) },
      h('span', { class: 'forte' }, nome, id === 'vence_hoje' && k[id] > 0 && ' (urgente)'), h('span', {}, nDevolucoes(k[id]))))));
}
const chipsDeCanal = (canais, atual, ir) => h('div', { class: 'abas canais-abas', role: 'group', 'aria-label': 'Marketplace' }, ['', ...canais].map(c => h('button', { 'aria-pressed': String(c === atual), onclick: () => ir(c) }, c || 'Todos')));
function comoFunciona() {
  if (localStorage.getItem('sem-passos')) return null;
  const caixa = h('section', { class: 'cartao como' }, h('div', { class: 'linha' }, h('h2', {}, 'Como funciona'), h('button', { class: 'elo', onclick: () => { localStorage.setItem('sem-passos', '1'); caixa.remove(); } }, 'Esconder')),
    h('ol', {}, [['Leia a etiqueta', 'Com a câmera, uma foto ou digitando. O app acha o pedido e o motivo.'], ['Confira e fotografe', 'Compare com a foto e a variação compradas e marque como o produto chegou.'],
      ['Faça a nota e feche', 'Confira a nota de devolução, crie no Olist e anote o resultado.']].map(([t, x], i) => h('li', {}, h('b', {}, String(i + 1)), h('span', {}, h('span', { class: 'forte' }, t), h('span', { class: 'suave' }, x))))));
  return caixa;
}
function tabelaDeHoje(linhas) {
  const cel = (nome, ...x) => h('td', { 'data-nome': nome }, ...x);
  return h('div', { class: 'rolagem' }, h('table', { class: 'hoje' }, h('thead', {}, h('tr', {}, ['Hora', 'Produto', 'Marketplace', 'NF venda', 'NF devolução', 'Condição', 'O que falta', ''].map(t => h('th', { scope: 'col' }, t || h('span', { class: 'so-leitor' }, 'Abrir'))))),
    h('tbody', {}, linhas.map(x => h('tr', {}, cel('Hora', hora(x.hora).split(' às ')[1]),
      cel('Produto', h('span', { class: 'com-foto' }, x.foto && h('img', { src: x.foto, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'quebra curto' }, x.produto || 'Produto não informado'))),
      cel('Marketplace', selo(x.canal)), cel('NF venda', x.nota_venda || 'Não achada'), cel('NF devolução', x.nota_devolucao || 'Falta'),
      cel('Condição', h('span', { class: 'etq' + (x.estado === 'perfeito' ? ' boa' : ' atencao') }, ESTADO[x.estado])), cel('O que falta', x.falta), h('td', {}, h('a', { class: 'elo', href: '#devolucao/' + x.id }, 'Abrir')))))));
}
async function telaPainel() {
  const vez = ++estado.vez, canal = estado.canal || '';
  if (!document.querySelector('.painel-dia')) moldura('painel', carregando());
  let r;
  try { r = await api('painel?' + new URLSearchParams({ dias: estado.dias, canal })); } catch (e) { if (vez === estado.vez) moldura('painel', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  estado.usuario = r.usuario;
  const n = r.numeros, k = { ...r.contagem, perdidas: r.perdidas.n }, x = r.extra, abertas = TAREFAS.filter(([id]) => k[id]), emDia = TAREFAS.filter(([id]) => !k[id]);
  const numero = (valor, rotulo, ajuda) => h('div', { class: 'cartao numero-grande' }, h('strong', {}, valor), h('span', { class: 'forte' }, rotulo), h('span', { class: 'suave' }, ajuda));
  const quadro = (titulo, valor, texto, explica, ir, alerta) => {
    const [b, t] = ajuda(titulo, explica);
    return h('div', { class: 'cartao quadro' + (alerta ? ' alerta' : '') }, h('div', { class: 'titulo' }, h('h3', {}, titulo), b), h('strong', {}, String(valor)), h('p', { class: 'suave' }, texto), t, h('button', { class: 'elo', onclick: ir }, 'Ver lista'));
  };
  const espera = x.sem_nota_desde ? dias(x.sem_nota_desde) : 0;
  // a cópia precisa começar no toque: o iPhone recusa copiar depois de esperar a internet
  const avisoDoDia = h('button', { class: 'botao grande', onclick: () => com(avisoDoDia, 'Montando', async () => {
    const texto = api('aviso').then(x => x.texto);
    try {
      if (navigator.clipboard?.write && window.ClipboardItem) await navigator.clipboard.write([new ClipboardItem({ 'text/plain': texto.then(t => new Blob([t], { type: 'text/plain' })) })]);
      else await navigator.clipboard.writeText(await texto);
      avisar('Copiado. Cole no WhatsApp da equipe.');
    } catch { await texto; avisar('Não consegui copiar.'); }
  }) }, 'Copiar aviso do dia');
  const alvo = id => id === 'atrasadas' ? (location.hash = 'chegadas') : id === 'perdidas' ? (location.hash = 'casos/perdidas') : irLista(id, canal);
  moldura('painel', ...avisosDosCanais(r.canais),
    h('div', { class: 'cabeca painel-dia' }, h('div', {}, h('h1', {}, 'Painel do dia'), h('p', { class: 'suave' }, `Olá, ${r.usuario.nome}. `, abertas.length ? 'Comece pelos prazos e depois pela primeira tarefa da lista.' : 'Tudo em dia por aqui.')),
      h('div', { class: 'linha-botoes' }, avisoDoDia, h('button', { class: 'botao cheio grande', onclick: () => { location.hash = 'receber'; } }, icone('receber'), 'Receber devolução'))),
    chipsDeCanal(r.por_canal.map(c => c.canal), canal, c => { estado.canal = c; telaPainel(); }),
    faixasDePrazo(k, undefined, canal),
    h('div', { class: 'quadros' },
      quadro('Chegaram hoje', k.chegaram_hoje, 'Pacotes lidos e conferidos hoje.', 'Tudo o que alguém bipou e conferiu desde a meia-noite.', () => irLista('chegaram_hoje', canal)),
      quadro('Falta conferir', k.conferir, x.sem_bipe ? `${x.sem_bipe} ${x.sem_bipe === 1 ? 'entregue' : 'entregues'} desde 27/12 sem bipe.` : 'Nenhuma entrega nova sem bipe.', 'O canal diz que o pacote já está na Pliar e ninguém conferiu no app. Se não estiver na bancada, procure e fale com a transportadora.', () => irLista('conferir', canal)),
      quadro('Falta a nota de devolução', k.sem_nota, k.sem_nota ? `${reais(x.sem_nota_valor)}. A mais antiga espera ${haDias(espera)}.` : 'Tudo o que chegou tem nota.', 'Voltaram para a Pliar, segundo o canal, e não têm nota de devolução autorizada no Olist. A nota só é feita depois da conferência.', () => { location.hash = 'notas' + (canal ? '/' + encodeURIComponent(canal) : ''); }, k.sem_nota > 0),
      quadro('A caminho', k.caminho, k.atrasadas ? `${k.atrasadas} ${k.atrasadas === 1 ? 'atrasada ou parada' : 'atrasadas ou paradas'}.` : 'Nenhuma atrasada.', 'O comprador já pediu a devolução e o pacote ainda não chegou.', () => { location.hash = 'chegadas' + (canal ? '/' + encodeURIComponent(canal) : ''); }),
      quadro('Com problema no mês', k.problema_mes, k.problema_mes ? `${reais(x.problema_valor)} em produtos.` : 'Nenhuma até agora.', 'Conferidas neste mês em que o produto veio errado, incompleto, avariado, usado ou o pacote veio vazio.', () => irLista('problema_mes', canal))),
    h('section', {}, h('h2', {}, 'Onde está cada devolução'), h('p', { class: 'suave' }, 'Só encerra quando o produto, a nota e o dinheiro estão resolvidos.'),
      h('ol', { class: 'fluxo' }, FASES.map(([id, nome, vez]) => h('li', {}, h('button', { class: 'cartao', onclick: () => irLista('fase_' + id, canal) }, h('strong', {}, String(k['fase_' + id])), h('span', { class: 'forte' }, nome), h('span', { class: 'suave' }, id === 'encerrado' ? 'Tudo resolvido' : r.responsaveis[id] || vez)))))),
    comoFunciona(),
    h('section', {}, h('h2', {}, `Chegaram hoje (${k.chegaram_hoje})`), r.hoje.length ? [tabelaDeHoje(r.hoje), k.chegaram_hoje > r.hoje.length && h('button', { class: 'botao', style: 'margin-top:.7rem', onclick: () => irLista('chegaram_hoje', canal) }, 'Ver todas')] : h('p', { class: 'cartao suave' }, 'Nenhum pacote conferido hoje ainda. Assim que alguém ler uma etiqueta e concluir a conferência, ele aparece aqui.')),
    h('section', {}, h('h2', {}, 'O que fazer agora'),
      h('ol', { class: 'tarefas' }, abertas.map(([id, titulo, ajuda, urgente]) => h('li', {}, h('button', { class: 'tarefa' + (urgente ? ' urgente' : ''), onclick: () => alvo(id) },
        h('strong', {}, String(k[id])), h('span', { class: 'texto' }, h('span', { class: 'forte' }, titulo), h('span', { class: 'suave' }, id === 'perdidas' ? `${reais(r.perdidas.valor)} em vendas. ${ajuda}` : ajuda), id === 'registrar' && alertaRegistro(k)), icone('seta'))))),
      emDia.length > 0 && h('p', { class: 'suave em-dia' }, icone('certo'), 'Em dia: ' + emDia.map(([, t]) => t.toLowerCase().replace('t-rex', 'T-REX').replace('shopee', 'Shopee')).join(', ') + '.')),
    h('div', { class: 'cabeca' }, h('h2', {}, 'Resumo do período'), h('div', { class: 'abas', role: 'group', 'aria-label': 'Período' }, [7, 30, 60].map(d =>
      h('button', { 'aria-pressed': String(estado.dias === d), onclick: () => { estado.dias = d; telaPainel(); } }, `${d} dias`)))),
    h('div', { class: 'numeros' }, numero(String(n.total), 'Devoluções abertas', canal ? `Pelos compradores, em ${canal}` : 'Pelos compradores, em todos os canais'), numero(reais(n.valor), 'Valor devolvido', 'Soma das devoluções do período'),
      numero(n.conferidas ? `${Math.round(100 * n.para_venda / n.conferidas)}%` : 'Sem dados', 'Voltou para venda', n.conferidas ? `${n.para_venda} de ${n.conferidas} conferidas no app` : 'Aparece depois das primeiras conferências'), numero(reais(n.recuperado), 'Recuperado', 'Contestações e reembolsos registrados'),
      h('a', { class: 'cartao numero-grande', href: '#dados/erros' }, h('strong', {}, reais(r.erros.total)), h('span', { class: 'forte' }, 'Custo dos nossos erros'), h('span', { class: 'suave' }, !r.erros.n ? 'Aparece quando alguém marcar erro da PLIAR' : `${r.erros.n} ${r.erros.n === 1 ? 'erro' : 'erros'} da PLIAR${r.erros.incompletas ? `, ${r.erros.incompletas} com a conta incompleta` : ''}`))),
    h('div', { class: 'duas iguais' }, h('section', { class: 'cartao' }, h('h2', {}, 'Por que devolvem'), r.motivos.length ? barras(r.motivos) : h('p', { class: 'suave' }, 'Sem devoluções no período.')),
      h('section', { class: 'cartao' }, h('div', { class: 'linha' }, h('h2', {}, 'O que mais volta'), h('a', { class: 'elo', href: '#dados/produtos' }, 'Ver a taxa por produto')), r.produtos.length ? barras(r.produtos) : h('p', { class: 'suave' }, 'Sem devoluções no período.'))),
    !canal && h('section', { style: 'margin-top:1.8rem' }, h('h2', {}, 'Por marketplace'), h('p', { class: 'suave' }, 'Toque em um canal para ver as devoluções dele. Na Amazon, a conta inclui reembolsos em que o pacote ainda não foi confirmado.'),
      h('ul', { class: 'canais' }, r.por_canal.map(c => h('li', {}, h('button', { class: 'cartao canal-cartao', onclick: () => irLista('todas', c.canal) },
        h('span', { class: 'linha' }, selo(c.canal), icone('seta')), h('strong', {}, nDevolucoes(c.total)), h('span', { class: 'suave' }, reais(c.valor)),
        h('span', { class: 'mini' }, [['responder', 'para responder'], ['conferir', 'para conferir'], ['caminho', 'a caminho']].filter(([x]) => c[x]).map(([x, t]) => h('span', { class: 'etq' + (x === 'responder' ? ' urgente' : '') }, `${c[x]} ${t}`)))))))));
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
    h('span', { class: 'linha' }, selo(d.canal), etq),
    h('span', { class: 'com-foto' }, it?.imagem && h('img', { src: it.imagem, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'texto' },
      h('span', { class: 'forte quebra curto' }, it ? `${it.quantidade}x ${it.nome}` : 'Produto não informado'), h('span', { class: 'suave quebra' }, `${d.pedido} · ${reais(d.valor)}`))),
    d.etapa === 'caminho' && d.movimento && d.movimento_em && h('span', { class: 'suave quebra' }, `${data(d.movimento_em)}: ${d.movimento}`)),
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
const ABAS = [['sem_pacote', 'Reembolso sem pacote'], ['contestando_parada', 'Contestação sem resposta'], ['estoque', 'Resolver o estoque'], ['fase_aberto', 'Etapa: aberta'], ['fase_caminho', 'Etapa: a caminho'], ['fase_conferir', 'Etapa: conferir'], ['fase_nota', 'Etapa: nota e estoque'], ['fase_dinheiro', 'Etapa: dinheiro'], ['fase_encerrado', 'Etapa: encerrada'], ['sem_chegar', 'Prazo acaba antes de chegar'], ['vence_hoje', 'Último dia'], ['vence_3', 'Até 3 dias'], ['vence_7', 'Até 7 dias'], ['contestar', 'Contestar'], ['erros', 'Erros da PLIAR'], ['chegaram_hoje', 'Chegaram hoje'], ['problema_mes', 'Com problema no mês'], ['responder', 'Responder no canal'], ['conferir', 'Para conferir'], ['caminho', 'A caminho'], ['atrasadas', 'Atrasadas'], ['compensar', 'Pedir compensação'], ['analise', 'Em análise pelo canal'], ['registrar', 'Registrar no T-REX'], ['nota', 'Falta a nota'], ['sem_nota', 'Chegaram sem nota'], ['contestando', 'Em contestação'], ['resultado', 'Falta o resultado'], ['conferidas', 'Conferidas'], ['vencidas', 'Prazo vencido'], ['todas', 'Todas']];
const VAZIO = { contestando_parada: 'Nenhuma contestação parada.', sem_pacote: 'Nenhum reembolso antigo sem pacote.', estoque: 'Nenhum estoque para resolver.', fase_aberto: 'Nenhuma nesta etapa.', fase_caminho: 'Nenhuma nesta etapa.', fase_conferir: 'Nenhuma nesta etapa.', fase_nota: 'Nenhuma nesta etapa.', fase_dinheiro: 'Nenhuma nesta etapa.', fase_encerrado: 'Nenhuma encerrada ainda.', sem_chegar: 'Nenhuma com prazo acabando na estrada.', vence_hoje: 'Nada vence hoje.', vence_3: 'Nada vence nos próximos 3 dias.', vence_7: 'Nada vence entre 4 e 7 dias.', contestar: 'Nada para contestar agora.', erros: 'Nenhuma marcada como erro da PLIAR.', chegaram_hoje: 'Nenhum pacote conferido hoje ainda.', problema_mes: 'Nenhuma com problema neste mês.', sem_nota: 'Tudo o que chegou tem nota de devolução.', compensar: 'Nenhuma compensação para pedir.', conferir: 'Nenhuma devolução entregue esperando conferência.', responder: 'Nenhum caso esperando resposta.', caminho: 'Nada a caminho.', atrasadas: 'Nenhuma atrasada.', analise: 'Nenhum caso em análise pelo canal.', registrar: 'Nenhuma devolução do FBA Onsite esperando registro no T-REX.', nota: 'Nenhuma conferida sem nota de devolução.', contestando: 'Nenhuma contestação esperando resposta.', resultado: 'Todas as conferidas têm resultado anotado.', conferidas: 'As devoluções conferidas aparecem aqui.', vencidas: 'Nenhuma com prazo vencido.', todas: 'Nenhuma devolução.' };
const EXPLICA = { contestando_parada: 'Contestamos há mais de 7 dias e ninguém anotou a resposta do canal.', sem_pacote: 'O canal devolveu o dinheiro ao comprador há mais de 30 dias e nenhum pacote foi bipado. Veja se o pedido foi cancelado antes do envio, se o pacote chegou ou se cabe pedir ressarcimento ao canal. Depois anote em Resultado, e a linha sai desta lista.', estoque: 'Produto perfeito com nota autorizada, mas o app não deu entrada por causa de contestação, causa a conferir ou recusa do Olist. Abra para ver o motivo.', fase_aberto: 'O comprador pediu e a decisão ainda não saiu. A vez é da Pliar quando há prazo para responder, e do canal quando está em análise.', fase_caminho: 'Vez do transporte. O pacote está voltando.', fase_conferir: 'Vez do recebimento: conferir o pacote ou, no FBA Onsite, registrar no T-REX.', fase_nota: 'Vez do fiscal: criar a nota ou autorizar no Olist a que está pendente.', fase_dinheiro: 'Vez do administrativo: anotar o resultado, acompanhar a contestação ou confirmar no extrato quem pagou.', fase_encerrado: 'Produto, nota e dinheiro resolvidos.', sem_chegar: 'O prazo para contestar acaba em até 3 dias e o pacote ainda não chegou. Peça mais tempo ao atendimento do canal.', vence_hoje: 'O prazo acaba hoje. Resolva antes de tudo.', vence_3: 'O prazo acaba nos próximos 3 dias.', vence_7: 'O prazo acaba entre 4 e 7 dias.', contestar: 'Avaria no transporte ou erro do cliente. O app não envia nada: conteste no site do canal e anote o resultado aqui.', erros: 'Marcadas como erro da PLIAR. O custo está em Relatório, Nossos erros.', chegaram_hoje: 'Conferidas hoje, da mais nova para a mais antiga.', problema_mes: 'Conferidas neste mês em que o produto não veio perfeito.', sem_nota: 'O canal diz que voltaram para a Pliar, conferidas ou não, e não há nota de devolução autorizada no Olist. Confirme que o pacote chegou antes de fazer a nota.', compensar: 'Peça no site da Shopee antes do prazo e anote aqui o que foi feito.', responder: 'O canal espera a nossa resposta. Responda no site dele antes do prazo.', conferir: 'Pacotes entregues. Abra a devolução com o pacote na mão.', caminho: 'O comprador já postou ou vai postar. Nada a fazer agora.', atrasadas: 'Passaram da previsão de entrega ou estão sem movimento há mais de 5 dias.', analise: 'O canal está decidindo. Nada a fazer agora.', registrar: 'A Amazon dá 7 dias depois da chegada. Baixe a planilha, registre no T-REX (C Return) e marque aqui. Passe pelo menos uma vez por semana, sempre no mesmo dia.', nota: 'Abra a devolução para ver a nota preenchida.', contestando: 'Quando o canal responder, anote se deu certo.', resultado: 'Anote se houve contestação, o que foi feito e o valor recuperado.', conferidas: 'Pacotes já abertos e conferidos.', vencidas: 'Passou o prazo de contestar no canal ou de registrar no T-REX. Se o pacote está aí, ainda vale conferir.', todas: 'Tudo o que foi lido dos canais.' };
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
        faixasDePrazo(d.contagem, filtro, canal),
        h('div', { class: 'abas', role: 'group', 'aria-label': 'Situação' }, ABAS.filter(([k]) => !FAIXAS.some(([f]) => f === k) && (k === filtro || !k.startsWith('fase_'))).filter(([k]) => d.contagem[k] || k === filtro || k === 'conferir').map(([k, t]) =>
          h('button', { 'aria-pressed': String(filtro === k), onclick: () => irLista(k, canal) }, t, h('span', {}, String(d.contagem[k]))))),
        h('p', { class: 'suave' }, EXPLICA[filtro]), filtro === 'registrar' && d.devolucoes.length > 0 ? passarTrex(d.devolucoes) : '',
        d.devolucoes.length ? h('ul', { class: 'lista' }, d.devolucoes.map(d => cartao(d))) : h('p', { class: 'vazio' }, q.value.trim() ? 'Nada encontrado com essa busca nesta situação.' : VAZIO[filtro]));
      corpo.querySelectorAll('.abas').forEach(a => { const b = a.querySelector('[aria-pressed=true]'); if (b) a.scrollLeft = b.offsetLeft - a.offsetLeft - 20; });
    } catch (e) { if (vez === estado.vez) corpo.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); }
  }
  await carregar();
}

// ---------- reclamações e reembolsos ----------
const visao = (rotulo, opcoes, atual) => h('div', { class: 'abas', role: 'group', 'aria-label': rotulo }, opcoes.map(([t, onde]) => h('button', { 'aria-pressed': String(onde === atual), onclick: () => { location.hash = onde; } }, t)));
const visaoCasos = atual => visao('O que ver', [['Reclamações', 'casos'], ['Reembolsos', 'casos/reembolsos'], ['Perdidas no transporte', 'casos/perdidas'], ['Amazon', 'casos/amazon']], atual);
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
  moldura('casos', h('div', { class: 'cabeca' }, h('h1', {}, 'Reclamações'), h('div', { class: 'procura' }, q)), visaoCasos('casos'), corpo);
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
  moldura('casos', h('div', { class: 'cabeca' }, h('h1', {}, 'Reembolsos'), h('div', { class: 'procura' }, q)), visaoCasos('casos/reembolsos'), corpo, lista, mais);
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

// Vendas que o Mercado Livre perdeu no caminho: o app mostra o que vê no pedido, e a pessoa confere o pagamento.
let grupoPerdidas = 'conferir';
const CONTA_AMAZON = { NORMAL: 'Conta normal', AT_RISK: 'Conta em risco', DEACTIVATED: 'Conta desativada' };
async function telaAmazon() {
  const vez = ++estado.vez;
  moldura('casos', h('h1', {}, 'Reclamações da Amazon'), visaoCasos('casos/amazon'), carregando());
  let r;
  try { r = await api('amazon'); } catch (e) { if (vez === estado.vez) moldura('casos', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const pct = v => (v * 100).toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + '%', linhas = r.saude?.linhas || [], conta = linhas[0]?.conta;
  const pedido = x => x.id ? h('a', { class: 'elo', href: '#devolucao/' + x.id }, 'Ver a ficha ', x.pedido) : h('span', { class: 'suave' }, x.pedido);
  moldura('casos', h('h1', {}, 'Reclamações da Amazon'), visaoCasos('casos/amazon'),
    !linhas.length ? h('p', { class: 'nota' }, r.ligado ? 'Ainda lendo a saúde da conta. A Amazon prepara esse relatório uma vez por dia.' : 'A Amazon ainda não está ligada.') : [
      conta && conta !== 'NORMAL' && h('p', { class: 'nota urgente' }, `${CONTA_AMAZON[conta] || 'Situação da conta: ' + conta}. Veja o motivo em Saúde da conta, no Seller Central.`),
      h('div', { class: 'quadros' }, linhas.map(l => h('div', { class: 'cartao numero-grande' + (l.taxa > l.limite ? ' alerta' : '') }, h('strong', {}, pct(l.taxa)), h('span', { class: 'forte' }, l.nome),
        h('span', {}, `${l.com_defeito} de ${l.pedidos} pedidos com problema. O limite da Amazon é ${pct(l.limite)}.`),
        h('span', { class: 'suave' }, `Garantia de A a Z: ${l.garantia} · Compra contestada no cartão: ${l.cartao} · Avaliação negativa: ${l.negativas}`)))),
      h('p', { class: 'suave' }, `Pedidos de ${diaMes(linhas[0].de)} a ${diaMes(linhas[0].ate)}, lido em ${hora(r.saude.lida_em)}. A Amazon só informa a quantidade de garantias abertas, não os pedidos nem o prazo: para responder, abra o Seller Central.`)],
    h('h2', { style: 'margin-top:1.8rem' }, 'Garantias e compras contestadas que viraram reembolso'),
    r.casos.length ? h('ul', { class: 'lista' }, r.casos.map(x => h('li', { class: 'cartao perdida' }, h('div', { class: 'linha' }, h('span', { class: 'etq atencao' }, x.origem), h('strong', {}, reais(x.valor))), h('span', { class: 'suave' }, `${x.canal}, ${data(x.em)}`), pedido(x))))
      : h('p', { class: 'vazio' }, 'Nenhuma no extrato lido.'),
    h('h2', { style: 'margin-top:1.8rem' }, 'Avaliações ruins'), h('p', { class: 'suave' }, 'Até 3 estrelas, nos últimos 90 dias. As de 1 e 2 estrelas contam na taxa acima.'),
    r.avaliacoes.length ? h('ul', { class: 'lista' }, r.avaliacoes.map(x => h('li', { class: 'cartao perdida' }, h('div', { class: 'linha' }, h('span', { class: 'etq atencao' }, x.estrelas === 1 ? '1 estrela' : x.estrelas + ' estrelas'), h('span', { class: 'suave' }, diaMes(x.em))),
      h('span', { class: 'quebra' }, x.texto || 'Sem comentário.'), Number(x.reembolso) > 0 && h('span', { class: 'forte' }, `Já reembolsado: ${reais(x.reembolso)}`), pedido(x))))
      : h('p', { class: 'vazio' }, 'Nenhuma avaliação ruim.'));
}
async function telaPerdidas(pronto) {
  const vez = ++estado.vez;
  if (!pronto) moldura('casos', carregando());
  let r = pronto;
  try { r ||= await api('perdidas'); } catch (e) { if (vez === estado.vez) moldura('casos', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const de = s => r.perdidas.filter(p => p.situacao === s), soma = l => l.reduce((t, p) => t + Number(p.valor), 0), lista = de(grupoPerdidas);
  const linha = p => {
    const s = h('select', { 'aria-label': 'Situação do pagamento do pedido ' + p.pedido, onchange: async () => { s.disabled = true; try { const x = await api('perdidas', { pedido: p.pedido, situacao: s.value }); avisar('Situação salva.'); telaPerdidas(x); } catch (e) { avisar(e.message); s.value = p.situacao; s.disabled = false; } } },
      Object.entries(r.situacoes).map(([v, t]) => h('option', { value: v, selected: v === p.situacao }, t)));
    return h('li', { class: 'cartao perdida' }, h('div', { class: 'linha' }, h('span', { class: 'etq atencao' }, r.tipos[p.tipo]), h('strong', {}, reais(p.valor))),
      h('div', { class: 'com-foto' }, p.imagem && h('img', { src: p.imagem, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'texto' }, h('span', { class: 'forte quebra curto' }, `${p.quantidade}x ${p.nome}`),
        h('span', { class: 'suave' }, `Vendida em ${data(p.vendida_em)}`), h('span', {}, p.coberta ? 'O pedido diz que o Mercado Livre cobriu o reembolso.' : Number(p.reembolso) > 0 ? `Comprador reembolsado: ${reais(p.reembolso)}. Não vi pagamento à Pliar.` : 'O comprador não foi reembolsado: a venda segue paga.'))),
      h('div', { class: 'linha rastreio' }, h('a', { class: 'elo', href: `https://www.mercadolivre.com.br/vendas/${p.pedido}/detalhe`, target: '_blank', rel: 'noopener noreferrer' }, 'Abrir a venda ', p.pedido), h('button', { class: 'elo', onclick: () => copiar(p.pedido) }, 'Copiar')), s,
      p.por && h('span', { class: 'suave' }, `Marcada por ${p.por} em ${hora(p.marcada_em)}`));
  };
  moldura('casos', h('h1', {}, 'Perdidas no transporte'), visaoCasos('casos/perdidas'),
    h('p', { class: 'suave' }, `Vendas dos últimos ${r.dias} dias que o Mercado Livre deu como perdidas, roubadas ou danificadas a caminho do comprador. Abra a venda, veja se o valor foi pago e marque aqui. O app só anota: quem cobra é uma pessoa, no site do Mercado Livre.`),
    h('div', { class: 'quadros' }, Object.entries(r.situacoes).map(([s, t]) => h('button', { class: 'cartao numero-grande escolha' + (s === 'conferir' && de(s).length ? ' alerta' : ''), 'aria-pressed': String(s === grupoPerdidas), onclick: () => { grupoPerdidas = s; telaPerdidas(r); } }, h('span', { class: 'forte' }, t), h('strong', {}, String(de(s).length)), h('span', { class: 'suave' }, reais(soma(de(s))))))),
    lista.length ? h('ul', { class: 'lista' }, lista.map(linha)) : h('p', { class: 'vazio' }, r.lida_em ? 'Nenhuma venda nesta situação.' : 'Ainda lendo as vendas do Mercado Livre. Volte em alguns minutos.'));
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
  const naoAchadas = h('div', {});
  const pintarLeituras = r => naoAchadas.replaceChildren(...(r.leituras.length ? [h('h2', {}, `Códigos que não achei (${r.leituras.length})`), h('p', { class: 'suave' }, 'Ficam guardados e o app procura de novo a cada leitura dos canais.'),
    h('ul', { class: 'lista', style: 'margin-bottom:1.5rem' }, r.leituras.map(x => {
      const tirar = h('button', { class: 'elo', onclick: () => com(tirar, 'Tirando', async () => pintarLeituras(await api('leituras', { codigo: x.codigo }))) }, 'Tirar da lista');
      return h('li', { class: 'cartao' }, h('div', { class: 'linha' }, h('span', { class: 'forte quebra' }, x.codigo), x.id || x.pedido ? h('span', { class: 'etq boa' }, 'Achei agora') : h('span', { class: 'etq' }, 'Procurando')),
        h('p', { class: 'suave' }, `${x.por}, ${hora(x.em)}`), h('div', { class: 'linha-botoes' }, (x.id || x.pedido) && h('button', { class: 'botao cheio', onclick: () => { if (x.id) location.hash = 'devolucao/' + x.id; else { campo.value = x.codigo; buscar(x.codigo); scrollTo(0, 0); } } }, 'Abrir'), tirar));
    }))] : []));
  api('leituras').then(r => { if (vez === estado.vez) pintarLeituras(r); }, () => { /* a lista volta na próxima abertura */ });
  if (matchMedia('(pointer:fine)').matches) campo.focus(); // no computador o leitor USB digita direto aqui
  try {
    const d = await api('devolucoes?filtro=conferir');
    if (vez !== estado.vez) return;
    estado.usuario = d.usuario;
    corpo.replaceChildren(naoAchadas, h('h2', {}, `Entregues esperando conferência (${d.devolucoes.length})`), d.devolucoes.length ? h('ul', { class: 'lista' }, d.devolucoes.map(d => cartao(d))) : h('p', { class: 'vazio' }, VAZIO.conferir));
  } catch (e) { if (vez === estado.vez) corpo.replaceChildren(h('p', { class: 'nota urgente' }, e.message)); }
}
// A foto pode ser lida errado: mostra o que leu e a pessoa confirma tocando na devolução.
function mostrarEtiqueta(r, onde) {
  const caixa = h('div', {});
  if (r.devolucoes.length === 1 && r.devolucoes[0].estado) mostrarBusca(r, caixa);
  else if (r.devolucoes.length) caixa.append(h('p', {}, h('strong', {}, r.devolucoes.length === 1 ? 'É esta devolução? ' : 'Qual destas é a sua? '), 'Confira o pedido com a etiqueta e toque para abrir.'), h('ul', { class: 'lista' }, r.devolucoes.map(d => cartao(d))));
  else mostrarBusca(r, caixa);
  onde.replaceChildren(h('section', { style: 'margin-bottom:1.2rem' }, r.lidos.length > 0 && h('p', { class: 'nota boa' }, 'Li na etiqueta: ', h('span', { class: 'forte quebra' }, r.lidos.join(' · ')), '. Se estiver errado, corrija no campo acima e busque.'), caixa));
}
function mostrarBusca(r, onde) {
  const um = r.devolucoes.length === 1 && r.devolucoes[0];
  if (um?.estado) { onde.replaceChildren(h('section', { style: 'margin-bottom:1rem' }, h('p', { class: 'nota urgente', role: 'status' }, h('strong', {}, 'Este pacote já foi recebido. '), `${um.conferida_por} conferiu em ${hora(um.recebida_em)}. A data não muda.`), h('ul', { class: 'lista' }, cartao(um)))); return; }
  if (r.devolucoes.length === 1) { location.hash = 'devolucao/' + r.devolucoes[0].id; return; }
  if (r.devolucoes.length) { onde.replaceChildren(h('h2', {}, 'Este código tem mais de uma devolução'), h('ul', { class: 'lista', style: 'margin-bottom:1rem' }, r.devolucoes.map(d => cartao(d)))); return; }
  if (r.venda) {
    const v = r.venda;
    const b = h('button', { class: 'botao cheio', onclick: () => com(b, 'Registrando', async () => { location.hash = 'devolucao/' + (await api('nova', { pedido: v.pedido })).id; }) }, 'Receber esta devolução');
    onde.replaceChildren(h('section', { class: 'cartao', style: 'margin-bottom:1rem' }, h('h2', {}, v.nao_entregue ? 'Pacote da venda que voltou' : 'Achei a venda, mas sem devolução aberta no canal'), v.nao_entregue && h('p', { class: 'suave' }, 'A etiqueta é a da venda. O pacote voltou sem devolução aberta no canal.'),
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
const CULPA = { transporte: ['Avaria no transporte', 'Vai para a lista de contestar.'], cliente: ['Erro do cliente no pedido de devolução', 'Vai para a lista de contestar.'],
  pliar: ['Erro da PLIAR', 'Não contesta. O app soma quanto custou.'], ninguem: ['Sem erro, o cliente desistiu', 'Nada a contestar.'], nao_sei: ['Ainda não sei', 'Dá para marcar depois.'] };
// De quem foi o erro. Só no erro da PLIAR pergunta qual foi.
function escolhaCulpa(opcoes, causa, aoMudar) {
  const culpaDe = c => Object.keys(opcoes.culpas).find(k => opcoes.culpas[k].includes(c));
  let culpa = culpaDe(causa);
  const qual = h('div', {}), destino = h('p', { class: 'suave', role: 'status' });
  const pintar = () => {
    destino.textContent = culpa ? CULPA[culpa][1] : '';
    qual.replaceChildren(...(culpa === 'pliar' ? [grupo('erro', 'Qual foi o nosso erro', Object.fromEntries(opcoes.culpas.pliar.map(c => [c, opcoes.causas[c]])), causa, v => { causa = v; aoMudar(v); })] : []));
  };
  pintar();
  return h('div', { id: 'culpa' }, grupo('culpa', 'De quem foi o erro', Object.fromEntries(Object.entries(CULPA).map(([k, [t]]) => [k, t])), culpa, v => {
    culpa = v; causa = v === 'pliar' ? undefined : opcoes.culpas[v][0]; aoMudar(causa); pintar();
  }), destino, qual);
}
// Reclamação em que o produto não volta: a pessoa marca a culpa sem conferência.
function blocoCulpa(r, resultado) {
  const d = r.devolucao;
  let causa = d.causa || undefined;
  const b = h('button', { class: 'botao cheio', onclick: () => {
    if (!causa) { avisar('Marque de quem foi o erro.'); return; }
    com(b, 'Salvando', async () => { desenharDetalhe(await api(`devolucoes/${d.id}/culpa`, { causa }), resultado); avisar('Salvo.'); });
  } }, 'Salvar');
  return h('section', { class: 'cartao', id: 'custo' }, h('h2', {}, 'De quem foi o erro?'), escolhaCulpa(r.opcoes, causa, v => { causa = v; }), b, r.custo_erro && h('div', { style: 'margin-top:1.2rem' }, h('h3', {}, 'Quanto custou o nosso erro'), blocoCusto(r, resultado)));
}
function blocoCusto(r, resultado) {
  const d = r.devolucao, x = r.custo_erro, linha = (a, b, forte) => h('tr', {}, h('td', { class: forte && 'forte', style: 'white-space:normal' }, a), h('td', { class: forte && 'forte' }, b));
  const campos = x.itens.map((i, n) => {
    const perdidas = h('input', { id: 'perdidas' + n, inputmode: 'numeric', autocomplete: 'off', value: i.perdidas ?? '', placeholder: '0 a ' + i.quantidade });
    const custo = h('input', { id: 'custo' + n, inputmode: 'decimal', autocomplete: 'off', value: i.custo === null ? '' : i.custo.toFixed(2).replace('.', ','), placeholder: '0,00' });
    return { i, perdidas, custo, bloco: h('fieldset', { class: 'perda' }, h('legend', { class: 'quebra' }, i.nome), h('div', {}, h('label', { for: 'perdidas' + n }, `Unidades perdidas, de ${i.quantidade}`), perdidas), h('div', {}, h('label', { for: 'custo' + n }, 'Custo de cada uma (R$)'), custo)) };
  });
  const b = h('button', { class: 'botao cheio', onclick: () => {
    const ruim = campos.find(c => c.perdidas.value.trim() && !(/^\d+$/.test(c.perdidas.value.trim()) && Number(c.perdidas.value) <= c.i.quantidade));
    if (ruim) { avisar(`Unidades perdidas: use um número de 0 a ${ruim.i.quantidade}.`); ruim.perdidas.focus(); return; }
    com(b, 'Salvando', async () => { desenharDetalhe(await api(`devolucoes/${d.id}/culpa`, { itens: campos.map(c => ({ produto: c.i.produto, perdidas: c.perdidas.value.trim(), custo: c.custo.value })) }), resultado); avisar('Custo salvo.'); });
  } }, 'Salvar custo');
  return h('div', {}, h('table', {}, h('tbody', {}, linha('Frete e taxas cobrados pelo canal', x.canal === null ? 'Não informado' : reais(x.canal)), linha('Produto que não volta à venda', x.produto === null ? 'Custo não informado' : reais(x.produto)),
    x.recuperado > 0 && linha('Recuperado', '− ' + reais(x.recuperado)), linha(x.falta.length ? 'Custo até agora' : 'Custo do erro', reais(x.total), true))),
  x.falta.length > 0 && h('p', { class: 'nota' }, `A conta ainda não fechou: ${x.falta.join(', ')}.`),
  h('p', { class: 'suave' }, `${Number(d.reembolso) > 0 ? `O reembolso de ${reais(d.reembolso)} fica fora: é a venda desfeita. ` : ''}Embalagem, mão de obra e o frete de ida no Mercado Livre também não entram.`),
  campos.map(c => c.bloco), campos.length > 0 && h('p', { class: 'suave' }, 'O custo fica guardado para as próximas vezes deste produto.'), campos.length > 0 && b);
}
// Foto grande e variação do que foi vendido, para bater o olho e comparar com o que veio.
function blocoComprado(d) {
  const itens = d.comprado?.length ? d.comprado : d.itens;
  return h('div', { class: 'comprados' }, itens.map(i => h('div', { class: 'comprado' },
    i.imagem && h('a', { href: i.imagem, target: '_blank', rel: 'noopener noreferrer', 'aria-label': 'Abrir a foto do anúncio' }, h('img', { src: i.imagem, alt: 'Foto do anúncio', referrerpolicy: 'no-referrer' })),
    h('div', {}, i.variacao && h('div', { class: 'variacao' }, h('span', {}, 'Variação comprada'), h('strong', { class: 'quebra' }, i.variacao)),
      h('p', { class: 'quebra' }, h('strong', { class: 'qtd' }, `${i.quantidade} un.`), ' ', i.nome), i.sku && h('p', { class: 'suave quebra' }, 'Código ' + i.sku)))));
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
  // produto perfeito com queixa de defeito ou falta: o erro foi do cliente no pedido. Sem queixa, ele só desistiu
  const PADRAO = { perfeito: [['avariado', 'defeito', 'faltando', 'errado'].includes(d.grupo_motivo) ? 'comprador' : 'desistiu', 'venda'], errado: ['separacao', 'venda'], incompleto: ['nao_sei', 'analise'], avariado: ['transporte', 'analise'], trocado: ['comprador', 'analise'], vazio: ['nao_sei', 'nada'] };
  const pintar = () => {
    blocoCausa.replaceChildren(escolhaCulpa(r.opcoes, f.causa, v => { f.causa = v; }));
    blocoDestino.replaceChildren(grupo('destino', 'Destino do produto', r.opcoes.destinos, f.destino, v => { f.destino = v; }));
  };
  pintar();
  salvar.onclick = () => {
    if (!f.estado) { avisar('Marque o estado do produto.'); return; }
    if (!f.causa) { avisar('Marque qual foi o nosso erro.'); blocoCausa.scrollIntoView({ behavior: 'smooth' }); return; }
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
  if (c && c.estado !== 'vazio' && (!r.nota_devolucao || (r.emissao && !['transmitida', 'pendente'].includes(r.emissao.estado)))) {
    const ver = h('button', { class: 'botao cheio', onclick: () => com(ver, 'Montando', async () => { blocoNota.replaceChildren(notaPreenchida(await api(`devolucoes/${d.id}/nota`), d.id, resultado)); }) }, 'Fazer nota de devolução');
    blocoNota.append(ver);
  }
  const es = r.estoque;
  if (es.estado === 'lancada') blocoNota.append(h('p', { class: 'nota boa' }, `Entrada no estoque feita em ${hora(es.em)}. ${es.detalhe}`));
  if (es.estado === 'mao') blocoNota.append(h('p', { class: 'nota boa' }, `Estoque resolvido no Olist, anotado em ${hora(es.em)}.`));
  if (es.estado === 'lancada' && es.impede) blocoNota.append(h('p', { class: 'nota urgente' }, 'O produto já entrou no estoque, mas agora não poderia: ' + es.impede + ' Estorne o estoque da nota no Olist.'));
  if (es.estado === 'lancada' && es.esperando && estado.usuario?.admin) {
    const ok = h('button', { class: 'botao cheio', onclick: () => com(ok, 'Salvando', async () => { await api('estoque', { primeira: true }); desenharDetalhe(await api('devolucoes/' + d.id), resultado); avisar('As próximas entram sozinhas.'); }) }, 'Entrou uma vez só, pode seguir');
    blocoNota.append(h('p', { class: 'nota' }, 'Esta é a primeira entrada feita pelo app. Confira o estoque desta nota no Olist. As próximas só entram depois da sua confirmação.'), ok);
  }
  if (es.aberto && (es.impede || es.estado)) {
    const mao = h('button', { class: 'botao', onclick: () => com(mao, 'Salvando', async () => { await api('estoque', { id: d.id }); desenharDetalhe(await api('devolucoes/' + d.id), resultado); }) }, 'Já resolvi o estoque no Olist');
    blocoNota.append(h('p', { class: 'nota urgente' }, es.estado === 'andamento' ? 'Entrada no estoque em andamento.' : 'Não entrou no estoque. ' + (es.detalhe || es.impede)), es.estado === 'andamento' ? '' : mao);
  } else if (es.aberto) blocoNota.append(h('p', { class: 'nota' }, 'Produto perfeito e nota autorizada: o app dá entrada no estoque em alguns minutos.'));
  // reclamação sem devolução: não há pacote para conferir, a não ser que ele apareça
  const semPacote = d.tipo === 'reclamacao' && !c && d.etapa !== 'chegou';
  const talvezFechado = bloco => semPacote ? h('details', {}, h('summary', {}, 'O pacote chegou mesmo assim?'), bloco) : bloco;
  const linhaTab = (nome, valor) => valor && h('tr', {}, h('td', {}, nome), h('td', { style: 'white-space:normal' }, valor));
  moldura(semPacote ? 'casos' : 'receber',
    h('p', {}, h('button', { class: 'botao', onclick: () => history.length > 1 ? history.back() : (location.hash = 'lista') }, 'Voltar')),
    d.compensar_ate && new Date(d.compensar_ate) > new Date() && !r.resultado && h('p', { class: 'nota urgente' }, d.canal === 'Shein' ? `A Shein cobrou o frete da devolução e aceita recurso até ${hora(d.compensar_ate)}. Se a culpa não foi da Pliar, recorra no site da Shein e anote abaixo o que foi feito.` : `A Shopee reembolsou o comprador. Peça a compensação no site da Shopee até ${hora(d.compensar_ate)} e anote abaixo o que foi feito.`),
    blocoFase(r),
    !semPacote && h('ol', { class: 'passos' }, [['Conferir', c, 'conferencia'], d.canal === 'Amazon FBA Onsite' && ['Registrar no T-REX', c?.registrada_em, 'registro'],
      ['Nota de devolução', r.nota_devolucao && !['Pendente', 'Rejeitada'].includes(r.nota_devolucao.situacao), 'nota'], ['Resultado', r.resultado && r.resultado.contestacao !== 'aberta', 'resultado']]
      .filter(Boolean).map(([t, feito, alvo], i) => h('li', { class: feito ? 'feito' : null }, h('button', { onclick: () => document.getElementById(alvo).scrollIntoView({ behavior: 'smooth' }) }, h('b', {}, feito ? icone('certo') : String(i + 1)), t, feito && h('span', { class: 'so-leitor' }, ', feito'))))),
    r.sugestao && h('div', { class: 'nota ' + ({ contestar: 'urgente', registrar: '' }[r.sugestao.tipo] ?? 'boa') }, h('strong', {}, `Conferida por ${c.conferida_por} em ${hora(c.recebida_em)}`), h('p', {}, r.sugestao.texto,
      r.sugestao.tipo === 'contestar' && d.prazo && new Date(d.prazo) > new Date() ? ` Prazo: ${hora(d.prazo)}.` : '')),
    c && blocoRegistro,
    h('div', { class: 'duas' },
      h('div', { class: 'pilha' },
        h('section', { class: 'cartao' },
          h('div', { class: 'linha' }, selo(d.canal), prazoEtq(d)),
          h('h1', { style: 'margin:.3rem 0' }, d.motivo),
          blocoComprado(d),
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
      semPacote ? h('div', { class: 'pilha' }, blocoCulpa(r, resultado), resultado) : null, talvezFechado(h('section', { class: 'cartao', id: 'conferencia' },
        h('h2', {}, 'Confira e fotografe'), h('p', { class: 'suave' }, 'Mostre a etiqueta, o pacote fechado e o produto. Vídeo sem cortes vale mais na contestação. Se o produto não estiver perfeito, a foto é obrigatória.'),
        fotos, enviando,
        h('div', { class: 'arquivos', style: 'margin-bottom:1.2rem' }, escolher('Tirar foto', { accept: 'image/*', capture: 'environment' }), escolher('Gravar vídeo', { accept: 'video/*', capture: 'environment' }), escolher('Escolher arquivos', { accept: 'image/*,video/*', multiple: true })),
        grupo('estado', 'Como o produto chegou', r.opcoes.estados, f.estado, v => { f.estado = v; [f.causa, f.destino] = PADRAO[v]; pintar(); }),
        blocoCausa, blocoDestino,
        d.canal === 'Amazon FBA Onsite' && [grupo('lacre', 'Lacre do produto (o T-REX pergunta)', r.opcoes.lacres, f.lacre, v => { f.lacre = v; }), grupo('embalagem', 'Embalagem do produto (o T-REX pergunta)', r.opcoes.embalagens, f.embalagem, v => { f.embalagem = v; })],
        h('label', { for: 'obs' }, 'Observação'), obs, h('div', { style: 'margin-top:1rem' }, r.fechada && h('p', { class: 'nota' }, `Conferência fechada: ${r.fechada}. ${estado.usuario?.admin ? 'Se mudar algo, acerte também no Olist.' : 'Só um administrador pode mudar.'}`), (!r.fechada || estado.usuario?.admin) && salvar)))),
    !c && blocoRegistro,
    !semPacote && r.custo_erro && h('div', { style: 'margin-top:1rem' }, h('section', { class: 'cartao', id: 'custo' }, h('h2', {}, 'Quanto custou o nosso erro'), blocoCusto(r, resultado))),
    h('div', { style: 'margin-top:1rem' }, blocoContestacao(r)),
    !semPacote && h('div', { class: 'duas', style: 'margin-top:1rem' }, h('section', { class: 'cartao', id: 'nota' }, h('h2', {}, 'Nota de devolução'), blocoNota), resultado));
}
function notaPreenchida(n, id, resultado) {
  const ciente = n.avisos.length > 0 && h('input', { type: 'checkbox', id: 'ciente' });
  const acao = h('div', { style: 'margin-top:1rem' });
  const inicio = () => {
    const b = h('button', { class: 'botao cheio grande', onclick: () => {
      if (ciente && !ciente.checked) { avisar('Leia os avisos e marque que está de acordo.'); return; }
      const sim = h('button', { class: 'botao cheio' }, 'Sim, criar a nota'), nao = h('button', { class: 'botao', onclick: inicio }, 'Voltar');
      sim.onclick = async () => {
        nao.disabled = true;
        await com(sim, 'Criando', async () => {
          let r;
          try { r = await api(`devolucoes/${id}/nota/transmitir`, { confirmo: true, total: n.total, ciente: !!ciente?.checked }); }
          catch (e) { acao.replaceChildren(h('p', { class: 'nota urgente', role: 'alert' }, e.message), h('button', { class: 'botao', onclick: () => telaDetalhe(id) }, 'Atualizar')); return; }
          desenharDetalhe(r, resultado); document.getElementById('nota').scrollIntoView(); avisar(`Nota ${r.nota_devolucao.numero}: ${r.nota_devolucao.situacao}.`);
        });
      };
      acao.replaceChildren(h('div', { class: 'nota', role: 'alert' }, h('strong', {}, `Criar esta nota de ${reais(n.total)} no Olist?`), h('p', {}, 'Ela fica pendente e nada vai à Sefaz. Confira e autorize pelo Olist.'), h('div', { class: 'linha', style: 'justify-content:flex-start' }, sim, nao)));
    } }, 'Criar a nota pendente no Olist');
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
// Texto da contestação com os fatos já registrados. O app não envia: a pessoa confere, copia e cola no site do canal.
function textoContestacao(r) {
  const d = r.devolucao, c = r.conferencia, it = d.comprado?.length ? d.comprado : d.itens, n = r.midias.length;
  const achado = { errado: 'O produto que voltou não é o que foi vendido.', incompleto: 'O produto voltou incompleto.', avariado: 'O produto voltou avariado ou com defeito.', trocado: 'O produto voltou usado ou trocado.', vazio: 'O pacote voltou vazio.', perfeito: 'O produto voltou em perfeito estado, sem o problema relatado.' }[c.estado];
  const falta = (c.faltando || []).filter(f => f.quantidade).map(f => `${f.quantidade}x ${f.nome}`).join(', ');
  return [`Contestação da devolução do pedido ${d.pedido || '(sem número)'}.`, it.length && `Produto vendido: ${it.map(i => `${i.quantidade}x ${i.nome}${i.variacao ? ` (${i.variacao})` : ''}`).join('; ')}.`,
    `Motivo informado pelo comprador: ${d.motivo}.`, `O pacote foi aberto e conferido em ${hora(c.recebida_em)}. ${achado}`, falta && `Faltam: ${falta}.`, c.observacao && `Detalhes: ${c.observacao}`,
    d.causa === 'transporte' && 'O dano aconteceu no transporte, depois da postagem.', n > 0 && `Seguem ${n} ${n === 1 ? 'arquivo' : 'arquivos'} de foto ou vídeo da conferência.`, 'Pedimos a revisão do caso e o ressarcimento do valor.'].filter(Boolean).join('\n');
}
function blocoContestacao(r) {
  const c = r.conferencia, d = r.devolucao;
  if (!c || !['transporte', 'comprador'].includes(d.causa) || (r.resultado && r.resultado.contestacao !== 'aberta')) return null;
  const t = h('textarea', { id: 'contestacao-texto', rows: 9 }); t.value = textoContestacao(r);
  return h('section', { class: 'cartao' }, h('h2', {}, 'Contestação pronta para copiar'), h('p', { class: 'suave' }, 'Confira o texto antes de usar. O app não envia nada: cole no site do canal, anexe as fotos e anote o resultado abaixo.'),
    d.prazo && new Date(d.prazo) > new Date() && h('p', { class: 'nota urgente' }, `Prazo: ${hora(d.prazo)}.`),
    !r.midias.length && h('p', { class: 'nota' }, 'Esta conferência não tem foto. Sem prova, o canal costuma recusar.'),
    h('label', { for: 'contestacao-texto' }, 'Texto'), t, h('button', { class: 'botao cheio', style: 'margin-top:.8rem', onclick: () => copiar(t.value) }, 'Copiar texto'));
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
const visaoRelatorio = atual => visao('Como ver o relatório', [['Lista', 'dados'], ['Gráficos', 'dados/graficos'], ['Taxa por produto', 'dados/produtos'], ['Nossos erros', 'dados/erros'], ['Custo dos produtos', 'dados/custos']], atual);
async function telaDados() {
  const vez = ++estado.vez;
  moldura('dados', carregando());
  let r;
  try { r = await api('resumo?dias=' + estado.dias); } catch (e) { if (vez === estado.vez) moldura('dados', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const tab = (titulo, linhas, vazio) => h('section', { class: 'cartao' }, h('h2', {}, titulo), linhas.length ? barras(linhas, l => `${l.total} · ${reais(l.valor)}`) : h('p', { class: 'suave' }, vazio));
  moldura('dados',
    h('div', { class: 'cabeca' }, h('h1', {}, `Relatório: ${nDevolucoes(r.total)} em ${r.dias} dias`), h('a', { class: 'botao', style: 'text-decoration:none', href: '/api/devolucoes.xlsx', download: '' }, 'Baixar tudo em Excel')), visaoRelatorio('dados/graficos'),
    h('div', { class: 'abas', role: 'group', 'aria-label': 'Período' }, [7, 30, 60].map(n => h('button', { 'aria-pressed': String(estado.dias === n), onclick: () => { estado.dias = n; telaDados(); } }, `${n} dias`))),
    h('div', { class: 'colunas' }, tab('Por canal', r.canal, 'Sem devoluções no período.'), tab('Por motivo', r.motivo, 'Sem devoluções no período.'), tab('Por causa real', r.causa, 'Aparece depois das primeiras conferências.'), tab('Por produto', r.produto, 'Sem devoluções no período.')));
}

// Quanto custaram os erros da PLIAR, por tipo e um por um.
async function telaErros() {
  const vez = ++estado.vez;
  moldura('dados', carregando());
  let r;
  try { r = await api('erros?dias=' + estado.dias); } catch (e) { if (vez === estado.vez) moldura('dados', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const cel = (nome, ...x) => h('td', { 'data-nome': nome }, ...x), numero = (v, t, a) => h('div', { class: 'cartao numero-grande' }, h('strong', {}, v), h('span', { class: 'forte' }, t), h('span', { class: 'suave' }, a));
  moldura('dados', h('h1', {}, 'Custo dos nossos erros'), visaoRelatorio('dados/erros'),
    h('div', { class: 'abas', role: 'group', 'aria-label': 'Período' }, [7, 30, 60].map(n => h('button', { 'aria-pressed': String(estado.dias === n), onclick: () => { estado.dias = n; telaErros(); } }, `${n} dias`))),
    h('div', { class: 'numeros' }, numero(reais(r.total), 'Custo total', `${r.erros.length} ${r.erros.length === 1 ? 'devolução' : 'devoluções'} por erro da PLIAR`), numero(reais(r.canal), 'Frete e taxas', 'Cobrados pelo canal'), numero(reais(r.produto), 'Produto perdido', 'Custo do que não volta à venda'), numero(reais(r.recuperado), 'Recuperado', 'Já descontado do total')),
    r.incompletas > 0 && h('p', { class: 'nota' }, `${r.incompletas} ${r.incompletas === 1 ? 'devolução está' : 'devoluções estão'} com a conta incompleta. O total real pode ser maior. `, h('a', { class: 'elo', href: '#dados/custos' }, 'Informar o custo dos produtos')),
    h('details', { class: 'conta-taxa' }, h('summary', {}, 'Como a conta é feita'), h('p', { class: 'suave' }, `Soma o frete e as taxas que o canal cobrou da PLIAR com o custo do produto que não volta à venda, e desconta o que foi recuperado. Na Shopee, a cobrança vem do extrato do pedido. No Mercado Livre, vem só o frete da devolução. Na Shein, vem o serviço da devolução. Amazon e TikTok não informam esse valor aqui. Ficam fora o dinheiro devolvido ao comprador (${reais(r.reembolso)}), porque é a venda desfeita, a embalagem e a mão de obra.`)),
    r.tipos.length > 0 && h('section', { class: 'cartao', style: 'margin-bottom:1.2rem' }, h('h2', {}, 'Por tipo de erro'), barras(r.tipos.map(t => ({ nome: t.nome, total: t.valor, n: t.total })), t => `${reais(t.total)} · ${t.n}`)),
    r.erros.length ? h('div', { class: 'rolagem' }, h('table', { class: 'hoje' }, h('thead', {}, h('tr', {}, ['Produto', 'Marketplace', 'Erro', 'Frete e taxas', 'Produto perdido', 'Custo', ''].map(t => h('th', { scope: 'col' }, t || h('span', { class: 'so-leitor' }, 'Abrir'))))),
      h('tbody', {}, r.erros.map(x => h('tr', {}, cel('Produto', h('span', { class: 'com-foto' }, x.foto && h('img', { src: x.foto, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'quebra curto' }, x.produto || 'Produto não informado'))),
        cel('Marketplace', selo(x.canal)), cel('Erro', x.causa), cel('Frete e taxas', x.cobrado === null ? 'Não informado' : reais(x.cobrado)), cel('Produto perdido', x.perda === null ? 'Custo não informado' : reais(x.perda)),
        cel('Custo', h('span', { class: 'forte' }, reais(x.total)), x.falta.length > 0 && h('span', { class: 'suave' }, ` até agora: ${x.falta.join(', ')}`)), h('td', {}, h('a', { class: 'elo', href: '#devolucao/' + x.id }, 'Abrir'))))))) : h('p', { class: 'vazio' }, 'Nenhuma devolução marcada como erro da PLIAR neste período. A marca é feita na conferência, em "De quem foi o erro".'));
}

// Custo de compra, digitado uma vez por produto.
async function telaCustos() {
  const vez = ++estado.vez;
  moldura('dados', carregando());
  let r;
  try { r = await api('custos'); } catch (e) { if (vez === estado.vez) moldura('dados', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const sem = r.produtos.filter(p => p.custo === null), com_ = r.produtos.filter(p => p.custo !== null);
  const linha = p => {
    const v = h('input', { inputmode: 'decimal', autocomplete: 'off', placeholder: 'Custo não informado', 'aria-label': 'Custo de ' + p.nome, value: p.custo === null ? '' : Number(p.custo).toFixed(2).replace('.', ',') });
    const nota = h('span', { class: 'suave', role: 'status' }, p.custo !== null ? `${p.origem}${p.por ? ` por ${p.por}` : ''}` : '');
    v.onchange = async () => { try { await api('custos', { produto: p.produto, custo: v.value }); nota.textContent = v.value.trim() ? 'Salvo' : 'Custo removido'; } catch (e) { nota.textContent = ''; avisar(e.message); } };
    return h('li', { class: 'cartao custo' }, p.imagem && h('img', { src: p.imagem, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }),
      h('span', { class: 'texto' }, h('span', { class: 'forte quebra curto' }, p.nome), h('span', { class: 'suave quebra' }, `${p.sku || 'Sem código'} · ${p.devolvidas} ${p.devolvidas === 1 ? 'devolvida' : 'devolvidas'}`), p.erros > 0 && p.custo === null && h('span', { class: 'etq atencao' }, 'Tem erro da PLIAR esperando este custo')),
      h('span', { class: 'valor' }, h('span', {}, 'R$'), v, nota));
  };
  moldura('dados', h('h1', {}, 'Custo dos produtos'), visaoRelatorio('dados/custos'),
    h('p', { class: 'suave' }, 'Quanto a PLIAR paga por unidade. O app usa este valor para calcular quanto custou um erro nosso quando o produto não volta à venda. No kit, informe o custo do kit inteiro. Digite uma vez por produto: ele fica salvo ao sair do campo.'),
    h('h2', {}, `Sem custo (${sem.length})`), sem.length ? h('ul', { class: 'custos' }, sem.map(linha)) : h('p', { class: 'vazio' }, 'Todos os produtos devolvidos têm custo.'),
    com_.length > 0 && [h('h2', { style: 'margin-top:1.8rem' }, `Com custo (${com_.length})`), h('ul', { class: 'custos' }, com_.map(linha))]);
}

let canalTaxa = '';
async function telaTaxa() {
  const vez = ++estado.vez;
  moldura('dados', carregando());
  let r;
  try { r = await api('taxa?' + new URLSearchParams({ canal: canalTaxa })); } catch (e) { if (vez === estado.vez) moldura('dados', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const pct = v => v === null ? 'Sem venda no período' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + '%', corpo = h('tbody', {});
  // com poucas vendas a taxa engana: 1 devolução em 2 vendas dá 50%
  const poucas = p => p.vendidas < 10, faltam = r.canais.filter(c => !c.vendidas && (!canalTaxa || c.canal === canalTaxa)).map(c => c.canal);
  let ordem = 'devolvidas';
  const cel = (nome, ...x) => h('td', { 'data-nome': nome }, ...x);
  const pintar = () => corpo.replaceChildren(...[...r.produtos].sort((a, b) => ordem === 'devolvidas' ? b.devolvidas - a.devolvidas : poucas(a) - poucas(b) || (b.taxa ?? -1) - (a.taxa ?? -1)).map(p => h('tr', {},
    cel('Produto', h('span', { class: 'com-foto' }, p.imagem && h('img', { src: p.imagem, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'texto' }, h('span', { class: 'quebra curto' }, p.nome), h('span', { class: 'suave quebra' }, `${p.sku} · ${p.canais}`)))),
    cel('Devolvidas', String(p.devolvidas)), cel('Vendidas', p.vendidas ? String(p.vendidas) : 'Nenhuma'),
    cel('Taxa', h('span', { class: 'forte' }, pct(p.taxa)), poucas(p) && p.vendidas > 0 && h('span', { class: 'suave' }, ' poucas vendas')), cel('Motivo mais comum', p.motivo || 'Não informado'))));
  const ordens = h('div', { class: 'abas', role: 'group', 'aria-label': 'Ordem' }, [['devolvidas', 'Mais devolvidas'], ['taxa', 'Maior taxa']].map(([v, t]) => h('button', { 'aria-pressed': String(v === ordem), onclick: ev => { ordem = v; ordens.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b === ev.currentTarget))); pintar(); } }, t)));
  pintar();
  moldura('dados', h('h1', {}, 'Taxa de devolução por produto'), visaoRelatorio('dados/produtos'), chipsDeCanal(r.canais.map(c => c.canal), canalTaxa, c => { canalTaxa = c; telaTaxa(); }),
    faltam.length > 0 && h('p', { class: 'nota' }, `Ainda sem as vendas de ${faltam.join(' e ')}. A taxa desses produtos aparece quando a leitura terminar.`),
    h('div', { class: 'numeros' }, [[String(r.devolvidas), 'Unidades devolvidas', `Últimos ${r.dias} dias`], [r.vendidas ? r.vendidas.toLocaleString('pt-BR') : 'Lendo', 'Unidades vendidas', 'Sem as canceladas antes do envio'], [r.vendidas ? pct(100 * r.devolvidas / r.vendidas) : 'Lendo', 'Taxa geral', 'Devolvidas a cada 100 vendidas']]
      .map(([v, t, a]) => h('div', { class: 'cartao numero-grande' }, h('strong', {}, v), h('span', { class: 'forte' }, t), h('span', { class: 'suave' }, a)))),
    h('details', { class: 'conta-taxa' }, h('summary', {}, 'Como a conta é feita'), h('p', { class: 'suave' }, `Divide as unidades devolvidas nos últimos ${r.dias} dias pelas vendidas no mesmo período. A devolução pode ser de uma venda mais antiga, então a taxa pode passar de 100%. Na Amazon, conta o reembolso, porque ela não lista as devoluções do Onsite. As vendas do TikTok e da Shein ainda não são lidas, então os dois não entram.`)),
    ordens, r.produtos.length ? h('div', { class: 'rolagem' }, h('table', { class: 'hoje taxa' }, h('thead', {}, h('tr', {}, ['Produto', 'Devolvidas', 'Vendidas', 'Taxa', 'Motivo mais comum'].map(t => h('th', { scope: 'col' }, t)))), corpo)) : h('p', { class: 'vazio' }, 'Nenhuma devolução no período.'));
}

// Notas de devolução que faltam, montadas a partir da venda. Aqui só se confere: a transmissão é na tela de cada devolução.
const GRUPOS_NOTA = { pronta: ['Prontas', 'O pedido voltou inteiro, segundo o canal, e a nota de venda permite a devolução.'], espera: ['Esperando conferência', 'Chegaram há poucos dias, ainda dá para contestar ou falta prova de que o pacote voltou. Confira o pacote antes de fazer a nota.'], conferir: ['Conferir antes', 'A nota pode ser feita, mas tem um ponto para olhar.'],
  impedida: ['Impedidas', 'O app não consegue fazer estas notas.'], criada: ['Criadas sem autorização', 'Já existem no Olist, pendentes ou rejeitadas. Não crie outra.'], lendo: ['Preparando', 'O app ainda está lendo a nota de venda.'] };
let grupoNotas = 'pronta';
async function telaNotas(canal, pronto) {
  const vez = ++estado.vez;
  if (!pronto) moldura('lista', carregando());
  let r = pronto;
  try { r ||= await api('notas'); } catch (e) { if (vez === estado.vez) moldura('lista', h('p', { class: 'nota urgente' }, e.message)); return; }
  if (vez !== estado.vez) return;
  const canais = [...new Set(r.notas.map(n => n.canal))].sort(), doCanal = r.notas.filter(n => !canal || n.canal === canal);
  const de = g => doCanal.filter(n => n.grupo === g), soma = l => l.reduce((t, n) => t + Number(n.total || n.valor), 0);
  if (!de(grupoNotas).length) grupoNotas = Object.keys(GRUPOS_NOTA).find(g => de(g).length) || 'pronta';
  const cel = (nome, ...x) => h('td', { 'data-nome': nome }, ...x), lista = de(grupoNotas);
  moldura('lista', h('h1', {}, 'Notas de devolução que faltam'),
    h('p', { class: 'suave' }, 'Devoluções que o canal deu como entregues na Pliar e que não têm nota autorizada.'),
    chipsDeCanal(canais, canal, c => { location.hash = 'notas' + (c ? '/' + encodeURIComponent(c) : ''); }),
    h('div', { class: 'quadros' }, Object.entries(GRUPOS_NOTA).filter(([g]) => de(g).length || g === 'pronta').map(([g, [t]]) => h('button', { class: 'cartao numero-grande escolha', 'aria-pressed': String(g === grupoNotas), onclick: () => { grupoNotas = g; telaNotas(canal, r); } },
      h('span', { class: 'forte' }, t), h('strong', {}, String(de(g).length)), h('span', { class: 'suave' }, reais(soma(de(g))))))),
    h('p', { class: 'suave' }, GRUPOS_NOTA[grupoNotas][1]),
    lista.length ? h('div', { class: 'rolagem' }, h('table', { class: 'hoje' }, h('thead', {}, h('tr', {}, ['Entregue em', 'Produto', 'Marketplace', 'Pedido', 'NF venda', 'Valor da nota', 'Situação', ''].map(t => h('th', { scope: 'col' }, t || h('span', { class: 'so-leitor' }, 'Abrir'))))),
      h('tbody', {}, lista.map(n => h('tr', {}, cel('Entregue em', n.entregue_em ? data(n.entregue_em) : 'Não informado'), cel('Produto', h('span', { class: 'com-foto' }, n.foto && h('img', { src: n.foto, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }), h('span', { class: 'quebra curto' }, n.produto || 'Produto não informado'))),
        cel('Marketplace', selo(n.canal)), cel('Pedido', h('span', { class: 'quebra' }, n.pedido || 'Sem pedido')), cel('NF venda', n.nota_venda || 'Não achada'), cel('Valor da nota', Number(n.total) ? reais(n.total) : 'Sem valor'),
        cel('Situação', n.grupo === 'criada' ? `Nota ${n.nd_numero}, ${n.nd_situacao}` : [...n.impede, ...n.avisos].join(' ') || (n.estado ? `Conferida: ${ESTADO[n.estado]}` : n.grupo === 'pronta' ? 'Pronta para emitir' : 'Falta conferir o pacote')), h('td', {}, h('a', { class: 'elo', href: '#devolucao/' + n.id }, 'Abrir'))))))) : h('p', { class: 'vazio' }, 'Nenhuma nota faltando.'));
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
  moldura('dados', h('div', { class: 'cabeca' }, h('h1', {}, 'Relatório de devoluções'), excel), visaoRelatorio('dados'),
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
    const nome = h('input', { id: 'n', required: true, maxlength: 40, autocomplete: 'off' }), senha = h('input', { id: 's', required: true, minlength: 8, autocomplete: 'off' });
    const b = h('button', { class: 'botao cheio', style: 'margin-top:1rem' }, 'Criar acesso');
    equipe.replaceChildren(h('section', { class: 'cartao' }, h('h2', {}, 'Equipe'), h('table', {}, h('tbody', {}, r.equipe.map(p => {
      const bt = h('button', { class: 'botao', onclick: () => com(bt, 'Salvando', async () => pintar(await api('equipe', { id: p.id, ativo: !p.ativo }))) }, p.ativo ? 'Desativar' : 'Reativar');
      const ad = h('button', { class: 'botao', onclick: () => com(ad, 'Salvando', async () => pintar(await api('equipe', { id: p.id, admin: !p.admin }))) }, p.admin ? 'Tirar de administrador' : 'Tornar administrador');
      const ns = h('input', { minlength: 8, maxlength: 100, required: true, autocomplete: 'off', 'aria-label': 'Senha nova de ' + p.nome, placeholder: 'Senha nova' }), sv = h('button', { class: 'botao cheio' }, 'Salvar');
      const caixa = h('form', { hidden: true, class: 'senha-nova', onsubmit: ev => { ev.preventDefault(); com(sv, 'Salvando', async () => { pintar(await api('equipe', { id: p.id, senha: ns.value })); avisar('Senha trocada. Passe a nova para a pessoa.'); }); } }, ns, sv);
      const nv = h('button', { class: 'botao', type: 'button', onclick: () => { caixa.hidden = !caixa.hidden; if (!caixa.hidden) ns.focus(); } }, 'Nova senha'); nv.caixa = caixa;
      return h('tr', {}, h('td', {}, p.nome), h('td', {}, p.id === r.eu ? 'Administrador (você)' : h('div', { class: 'linha-botoes' }, p.admin && h('span', { class: 'etq boa' }, 'Administrador'), p.ativo && ad, p.ativo && nv, !p.admin && bt), nv.caixa));
    }))),
    h('form', { onsubmit: ev => { ev.preventDefault(); com(b, 'Criando', async () => { pintar(await api('equipe', { nome: nome.value, senha: senha.value })); avisar('Acesso criado. Passe o nome e a senha para a pessoa.'); }); } },
      h('label', { for: 'n' }, 'Nome da pessoa'), nome, h('label', { for: 's' }, 'Senha para ela entrar'), senha, b)),
    h('section', { class: 'cartao', style: 'margin-top:1rem' }, h('h2', {}, 'Responsável por etapa'), h('p', { class: 'suave' }, 'O nome aparece no painel, em cada devolução e no aviso do dia.'),
      FASES.filter(([id]) => id !== 'encerrado').map(([id, rotulo]) => {
        const atual = r.responsaveis.find(x => x.fase === id)?.usuario_id;
        const s = h('select', { id: 'dono-' + id, onchange: () => com(s, '', async () => { await api('responsaveis', { fase: id, usuario: Number(s.value) || null }); avisar('Responsável salvo.'); }) },
          h('option', { value: '' }, 'Sem responsável'), r.equipe.filter(p => p.ativo).map(p => h('option', { value: String(p.id), selected: p.id === atual }, p.nome)));
        return h('div', {}, h('label', { for: 'dono-' + id }, rotulo), s);
      })));
  };
  try { const r = await api('equipe'); if (vez === estado.vez) pintar(r); } catch (e) { avisar(e.message); }
}

function irPara() {
  if (location.hash.startsWith('#primeiro=')) { telaEntrar(); return; }
  const [t, id, canal] = location.hash.slice(1).split('/');
  scrollTo(0, 0);
  if (!estado.alertaEm || Date.now() - estado.alertaEm > 6e4) { estado.alertaEm = Date.now(); lerAlerta(); }
  if (t === 'devolucao' && /^\d+$/.test(id)) telaDetalhe(id);
  else if (t === 'fotos') telaFotos();
  else if (t === 'dados') id === 'graficos' ? telaDados() : id === 'produtos' ? telaTaxa() : id === 'erros' ? telaErros() : id === 'custos' ? telaCustos() : telaRelatorio();
  else if (t === 'casos') id === 'reembolsos' ? telaReembolsos() : id === 'perdidas' ? telaPerdidas() : id === 'amazon' ? telaAmazon() : telaReclamacoes();
  else if (t === 'notas') telaNotas(decodeURIComponent(id || ''));
  else if (t === 'conta') telaConta();
  else if (t === 'receber') telaReceber();
  else if (t === 'chegadas') telaChegadas(decodeURIComponent(id || ''));
  else if (t === 'lista') telaLista(id || 'conferir', decodeURIComponent(canal || ''));
  else telaPainel();
}
addEventListener('hashchange', irPara);
irPara();
