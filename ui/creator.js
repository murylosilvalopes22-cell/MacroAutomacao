/* =====================================================================
   Criador — desenhar um macro com blocos e olhos (aba 6)
   Usa de app.js: $, escapeHtml, icon, safeB64, showToast, showLinearDialog, comboDisplay, keyFromEvent, apiCall
   ===================================================================== */
(() => {
'use strict';

/* ==================== BLOCOS ==================== */
const B = {
  start: { t: 'Início', i: 'i-play', c: 'start', ports: { out: '' } },
  wait_until: { t: 'Esperar até', i: 'i-eye', c: 'see', ports: { ok: 'aconteceu', timeout: 'demorou' }, alt: 'timeout', d: 'Fica olhando a tela até acontecer.' },
  if: { t: 'Decidir', i: 'i-split', c: 'see', ports: { yes: 'sim', no: 'não' }, alt: 'no', d: 'Olha uma vez e escolhe um dos dois caminhos.' },
  follow: { t: 'Seguir', i: 'i-target', c: 'main', ports: { done: 'acabou', timeout: 'tempo máximo' }, alt: 'timeout', d: 'Mantém uma coisa em cima da outra, como a barra e o peixe.' },
  key: { t: 'Tecla', i: 'i-key', c: 'act', ports: { out: '' }, d: 'Aperta ou segura uma tecla ou um botão do mouse.' },
  click: { t: 'Clicar', i: 'i-cursor', c: 'act', ports: { out: 'clicou', miss: 'não achou' }, alt: 'miss', d: 'Clica no que um olho achou ou em um ponto fixo.' },
  text: { t: 'Digitar', i: 'i-text', c: 'act', ports: { out: '' }, d: 'Digita um texto.' },
  wait: { t: 'Esperar tempo', i: 'i-clock', c: 'ctl', ports: { out: '' }, d: 'Espera um tempo antes de continuar.' },
  loop: { t: 'Repetir', i: 'i-repeat', c: 'ctl', ports: { body: 'cada volta', done: 'terminou' }, alt: 'done', d: 'Ligue o fim da volta de novo neste bloco.' },
  counter: { t: 'Contador', i: 'i-hash', c: 'ctl', ports: { out: '' }, d: 'Guarda um número que o Decidir pode conferir.' },
  notify: { t: 'Avisar', i: 'i-bell', c: 'ctl', ports: { out: '' }, d: 'Mostra um aviso na barrinha.' },
  stop: { t: 'Parar', i: 'i-stop', c: 'ctl', ports: {}, d: 'Termina o macro aqui.' },
};
const PALETTE = [['Ver', ['wait_until', 'if', 'follow']], ['Agir', ['key', 'click', 'text']], ['Controlar', ['wait', 'loop', 'counter', 'notify', 'stop']]];
const TEMPLATES = [
  ['practice', 'Treino de pesca', 'Um joguinho com o macro já pronto. O melhor jeito de entender como funciona.', 'i-fish'],
  ['fishing', 'Pesca (seguir a barra)', 'Lança, espera morder e mantém a barra em cima do peixe. Você marca os olhos no seu jogo.', 'i-target'],
  ['click', 'Clicar quando aparecer', 'Espera um botão aparecer na tela e clica nele.', 'i-cursor'],
  ['low', 'Tecla quando a barra baixar', 'Aperta uma tecla quando a vida ou a energia fica baixa.', 'i-zap'],
  ['blank', 'Em branco', 'Comece do zero.', 'i-plus'],
];
const MOUSE = { MOUSE_LEFT: 'Botão esquerdo do mouse', MOUSE_RIGHT: 'Botão direito do mouse', MOUSE_MIDDLE: 'Botão do meio do mouse' };
const COMMON_KEYS = ['SPACE', 'E', 'F', 'W', 'A', 'S', 'D', 'UP', 'DOWN', 'LEFT', 'RIGHT', 'ENTER'];
const DIRS = { up: 'cima', down: 'baixo', left: 'a esquerda', right: 'a direita' };
const OPPOSITE = { up: 'down', down: 'up', left: 'right', right: 'left' };
const NODE_W = 210;

const S = { m: null, problems: [], sel: null, edge: null, panel: 'block', v: { x: 40, y: 20, z: 1 }, undo: [], undoKey: '', undoAt: 0,
  running: false, active: false, ready: false, saveT: 0, reports: {}, capture: null, photoFor: null };

/** Saídas do bloco. Clicar em ponto fixo não tem como “não achar”. */
const portsOf = (n) => (n.type === 'click' && n.p.at === 'point' ? { out: '' } : B[n.type].ports);
const uid = () => Math.random().toString(36).slice(2, 10);
const node = (id) => S.m.nodes.find((n) => n.id === id);
const eye = (id) => S.m.eyes.find((e) => e.id === id);
const clone = (o) => (Array.isArray(o) ? o.map(clone) : o && typeof o === 'object' ? Object.fromEntries(Object.entries(o).map(([k, v]) => [k, clone(v)])) : o);
const fmt = (n) => String(Math.round(n * 100) / 100).replace('.', ',');
const keyName = (k) => (k ? MOUSE[k] || comboDisplay(k) : 'escolha a tecla');

/** Chama o Python. Retorna undefined se falhou (o aviso já foi mostrado). */
async function call(name, ...args) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api.cr) return undefined;
  let r;
  try { r = await api.cr(name, args); } catch (e) { r = { ok: false, error: String(e) }; }
  if (!r || !r.ok) { showToast((r && r.error) || 'Algo deu errado.', 'err'); return undefined; }
  return r.data;
}

/* ==================== MACRO: ABRIR, MUDAR, SALVAR ==================== */
function setMacro(res) {
  if (!res) return;
  S.m = res.macro; S.problems = res.problems; S.sel = null; S.edge = null; S.undo = []; S.undoKey = ''; S.reports = {};
  renderAll();
  requestAnimationFrame(() => fitView(true));
}

async function openMacro(id) { await flush(); setMacro(await call('load', id)); }
async function newMacro(tpl) {
  await flush();
  if (tpl === 'practice') return openPractice();
  setMacro(await call('new', tpl));
  if (S.m && S.m.eyes.length) setPanel('eyes');
}
async function openPractice() {
  await flush();
  const res = await call('open_practice');
  if (!res) return;
  setMacro(res);
  showToast('Treino aberto. Clique em Rodar e veja o macro pescar sozinho.', 'ok', 7000);
}

/** Guarda como estava, para o Desfazer. Mudanças seguidas no mesmo campo viram uma só. */
function remember(key = '') {
  const now = Date.now();
  if (key && key === S.undoKey && now - S.undoAt < 1500) { S.undoAt = now; return; }
  S.undoKey = key; S.undoAt = now;
  S.undo.push(clone(S.m));
  if (S.undo.length > 60) S.undo.shift();
}
function undo() {
  if (!S.undo.length) { showToast('Nada para desfazer'); return; }
  S.m = S.undo.pop(); S.undoKey = '';
  if (S.sel && !node(S.sel)) S.sel = null;
  S.edge = null;
  changed(); renderAll();
}

function changed() {
  clearTimeout(S.saveT);
  S.saveT = setTimeout(flush, 500);
}
async function flush() {
  if (!S.saveT || !S.m) return;
  clearTimeout(S.saveT); S.saveT = 0;
  const r = await call('save', S.m);
  if (r) { S.problems = r.problems; renderProblems(); }
}

/* ==================== TEXTOS DOS BLOCOS ==================== */
const eyeName = (id) => { const e = eye(id); return e ? `“${e.name}”` : 'um olho'; };
function condText(c) {
  if (c.what === 'see') return `${eyeName(c.eye)} aparecer`;
  if (c.what === 'gone') return `${eyeName(c.eye)} sumir`;
  const op = { '<': 'menor que', '>': 'maior que', '=': 'igual a' }[c.op];
  if (c.what === 'counter') return `contador “${c.counter}” ${op} ${fmt(c.value)}`;
  if (c.what === 'measure') {
    const m = { fill: ['preenchimento', '%'], x: ['posição na horizontal', '%'], y: ['posição na vertical', '%'], w: ['largura', ' px'], h: ['altura', ' px'] }[c.measure];
    return `${m[0]} de ${eyeName(c.eye)} ${op} ${fmt(c.value)}${m[1]}`;
  }
  const rel = { inside: 'em cima de', outside: 'fora de', above: 'acima de', below: 'abaixo de', left: 'à esquerda de', right: 'à direita de' }[c.rel];
  return `${eyeName(c.eye)} ${rel} ${eyeName(c.other)}`;
}
function summary(n) {
  const p = n.p;
  switch (n.type) {
    case 'wait_until': return condText(p.cond) + (p.timeout ? ` (até ${fmt(p.timeout)} s)` : '');
    case 'if': return condText(p.cond) + '?';
    case 'follow': return `${eyeName(p.mover)} acompanha ${eyeName(p.goal)}`;
    case 'key': return { tap: `Apertar ${keyName(p.key)}`, hold: `Segurar ${keyName(p.key)} por ${fmt(p.secs)} s`, down: `Segurar ${keyName(p.key)} (sem soltar)`, up: `Soltar ${keyName(p.key)}` }[p.action]
      + (p.times > 1 && (p.action === 'tap' || p.action === 'hold') ? ` ×${p.times}` : '');
    case 'click': {
      const where = p.at === 'eye' ? `em ${eyeName(p.eye)}` : p.point ? `no ponto ${p.point.x}, ${p.point.y}` : 'em um ponto (marque na tela)';
      return ({ left: 'Clicar ', right: 'Clique direito ', middle: 'Clique do meio ', double: 'Duplo clique ', move: 'Só levar o mouse: ' })[p.button] + where;
    }
    case 'text': return p.text ? `“${p.text}”` : 'escreva o texto';
    case 'wait': return p.max > p.min ? `entre ${fmt(p.min)} e ${fmt(p.max)} s` : `${fmt(p.min)} s`;
    case 'loop': return p.times ? `${p.times} ${p.times === 1 ? 'vez' : 'vezes'}` : 'sem parar';
    case 'counter': return p.op === 'set' ? `“${p.name}” passa a ser ${fmt(p.value)}` : `“${p.name}” ${p.value < 0 ? '−' : '+'} ${fmt(Math.abs(p.value))}`;
    case 'notify': return p.text;
    default: return '';
  }
}

/* ==================== QUADRO ==================== */
function renderAll() {
  $('crName').value = S.m ? S.m.name : '';
  $('crName').disabled = !S.m;
  $('crWelcome').classList.toggle('show', !S.m);
  if (!S.m) { $('crNodes').innerHTML = ''; $('crEdges').innerHTML = ''; $('crPanel').innerHTML = ''; return; }
  renderNodes(); renderPanel(); renderProblems();
}

function nodeHtml(n) {
  const b = B[n.type];
  const ports = Object.entries(portsOf(n)).map(([k, label]) => {
    const linked = S.m.edges.some((e) => e.from === n.id && e.port === k);
    return `<button class="cr-port ${k === b.alt ? 'alt' : ''} ${linked ? 'linked' : ''}" data-port="${k}" tabindex="-1" title="Puxe até outro bloco para ligar">${label}</button>`;
  }).join('');
  return `<div class="cr-node cat-${b.c} ${n.type === 'start' ? 'start' : ''} ${n.id === S.sel ? 'sel' : ''}" data-id="${escapeHtml(n.id)}" style="left:${n.x}px;top:${n.y}px">
    ${n.type === 'start' ? '' : '<div class="cr-in"></div>'}
    <div class="cr-nh">${icon(b.i)}<b>${b.t}</b><span class="warn" hidden>!</span></div>
    ${n.type === 'start' ? '' : `<div class="cr-ns">${escapeHtml(summary(n))}</div>`}
    ${ports ? `<div class="cr-ports">${ports}</div>` : ''}</div>`;
}
const nodeEl = (id) => [...$('crNodes').children].find((el) => el.dataset.id === id);

function renderNodes() {
  $('crNodes').innerHTML = S.m.nodes.map(nodeHtml).join('');
  renderEdges(); applyView(); renderProblems();
}
/** Atualiza só um bloco (sem tirar o foco do painel). */
function refreshNode(id) {
  const n = node(id), el = nodeEl(id);
  if (n && el) { el.outerHTML = nodeHtml(n); renderEdges(); renderProblems(); }
}

function portPos(n, port) {
  const keys = Object.keys(portsOf(n)), el = nodeEl(n.id);
  return [n.x + NODE_W * (keys.indexOf(port) + .5) / keys.length, n.y + (el ? el.offsetHeight : 80)];
}
function edgePath(x1, y1, x2, y2, a, b) {
  if (y2 > y1 + 26) {
    const k = Math.min(90, (y2 - y1) / 2);
    return `M${x1},${y1 + 6} C${x1},${y1 + k} ${x2},${y2 - k} ${x2},${y2 - 9}`;
  }
  // Volta para cima: contorna os blocos pelo lado mais perto da saída
  const left = Math.min(a.x, b.x) - 34, right = Math.max(a.x, b.x) + NODE_W + 34;
  const goLeft = x1 < a.x + NODE_W / 2 - 1 || (Math.abs(x1 - a.x - NODE_W / 2) <= 1 && x1 - left < right - x1);
  const sx = goLeft ? left - (y1 - y2) * .03 : right + (y1 - y2) * .03, d = goLeft ? 1 : -1, r = 14;
  const yb = y1 + 24, yt = y2 - 26, s2 = x2 > sx ? 1 : -1;
  return `M${x1},${y1 + 6} V${yb - r} Q${x1},${yb} ${x1 - d * r},${yb} H${sx + d * r} Q${sx},${yb} ${sx},${yb - r} V${yt + r} Q${sx},${yt} ${sx + s2 * r},${yt} H${x2 - s2 * r} Q${x2},${yt} ${x2},${yt + r} V${y2 - 9}`;
}
function renderEdges(extra = '') {
  const parts = S.m.edges.map((e, i) => {
    const a = node(e.from), b = node(e.to);
    const [x1, y1] = portPos(a, e.port);
    const d = edgePath(x1, y1, b.x + NODE_W / 2, b.y, a, b);
    const sel = S.edge === i, alt = B[a.type].alt === e.port;
    return `<path class="cr-edge-hit" data-edge="${i}" d="${d}"/><path class="cr-edge ${alt ? 'alt' : ''} ${sel ? 'sel' : ''}" marker-end="url(#crArrow${sel ? 'S' : alt ? 'A' : ''})" d="${d}"/>`;
  });
  const arrow = (id, color) => `<marker id="${id}" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 Z" style="fill:${color}"/></marker>`;
  $('crEdges').innerHTML = `<defs>${arrow('crArrow', 'var(--fg-muted)')}${arrow('crArrowA', 'var(--warn)')}${arrow('crArrowS', 'var(--accent)')}</defs>${parts.join('')}${extra}`;
}

function applyView() {
  const { x, y, z } = S.v;
  $('crWorld').style.transform = `translate(${x}px,${y}px) scale(${z})`;
  $('crBoard').style.backgroundSize = `${20 * z}px ${20 * z}px`;
  $('crBoard').style.backgroundPosition = `${x}px ${y}px`;
  $('crZoomLbl').textContent = `${Math.round(z * 100)}%`;
}
function zoomAt(f, cx, cy) {
  const z = Math.min(1.8, Math.max(.3, S.v.z * f));
  S.v.x = cx - (cx - S.v.x) * z / S.v.z; S.v.y = cy - (cy - S.v.y) * z / S.v.z; S.v.z = z;
  applyView();
}
function bounds() {
  const xs = S.m.nodes.map((n) => n.x), ys = S.m.nodes.map((n) => n.y);
  return [Math.min(...xs) - 60, Math.min(...ys) - 24, Math.max(...xs) + NODE_W + 60, Math.max(...S.m.nodes.map((n) => n.y + (nodeEl(n.id)?.offsetHeight || 90))) + 40];
}
/** Mostra o desenho. Ao abrir, um desenho comprido começa pelo topo em tamanho legível. */
function fitView(opening) {
  if (!S.m) return;
  const r = $('crBoard').getBoundingClientRect();
  if (!r.width) return;
  const [x1, y1, x2, y2] = bounds();
  const full = Math.min(1, r.width / (x2 - x1), r.height / (y2 - y1));
  const z = Math.max(.3, opening ? Math.max(full, Math.min(.85, r.width / (x2 - x1))) : full);
  S.v = { z, x: (r.width - (x2 - x1) * z) / 2 - x1 * z, y: Math.max(0, (r.height - (y2 - y1) * z) / 2) - y1 * z };
  applyView();
}
function toWorld(ev) {
  const r = $('crBoard').getBoundingClientRect();
  return [(ev.clientX - r.left - S.v.x) / S.v.z, (ev.clientY - r.top - S.v.y) / S.v.z];
}

function select(id, edge = null) {
  if (S.sel === id && S.edge === edge) return;
  stopCapture();
  S.sel = id; S.edge = edge;
  [...$('crNodes').children].forEach((el) => el.classList.toggle('sel', el.dataset.id === id));
  renderEdges();
  if (id) S.panel = 'block';
  renderPanel();
}

const snap = (v) => Math.round(v / 10) * 10;
function defaults(type) {
  const e = S.m.eyes[0] ? S.m.eyes[0].id : '';
  const cond = { what: 'see', eye: e, measure: 'fill', op: '<', value: 50, rel: 'inside', other: '', counter: 'contador' };
  return { start: {}, wait_until: { cond, stable: .1, timeout: 0 }, if: { cond },
    follow: { mover: e, goal: S.m.eyes[1] ? S.m.eyes[1].id : '', mode: 'hold', push: 'up', key: 'MOUSE_LEFT', key2: '', slack: 10, delay_ms: 40, end_eye: '', lost: .8, max: 0 },
    key: { key: 'SPACE', action: 'tap', secs: 1, times: 1, gap: .1 }, click: { at: 'eye', eye: e, point: null, button: 'left', dx: 0, dy: 0 },
    text: { text: '' }, wait: { min: 1, max: 1 }, loop: { times: 10 }, counter: { name: 'contador', op: 'add', value: 1 },
    notify: { text: 'Aviso do macro', beep: true }, stop: {} }[type];
}
function link(from, port, to) {
  S.m.edges = S.m.edges.filter((e) => !(e.from === from && e.port === port));
  S.m.edges.push({ from, port, to });
}
/** Cria um bloco. Sem posição, entra logo abaixo do selecionado e já ligado a ele. */
function addNode(type, x, y, from) {
  if (!S.m) return;
  remember();
  const n = { id: uid(), type, p: defaults(type), x: 0, y: 0 };
  let src = from || null;
  if (x === undefined) {
    const base = node(S.sel) || (S.m.nodes.length === 1 ? S.m.nodes[0] : null);
    const free = base && Object.keys(portsOf(base)).find((p) => !S.m.edges.some((e) => e.from === base.id && e.port === p));
    if (base) {
      if (free) src = { id: base.id, port: free };
      x = base.x + (free && free === B[base.type].alt ? NODE_W + 50 : 0);
      y = base.y + nodeEl(base.id).offsetHeight + 46;
    } else { const r = $('crBoard').getBoundingClientRect(); [x, y] = [(r.width / 2 - S.v.x) / S.v.z - NODE_W / 2, (r.height / 2 - S.v.y) / S.v.z]; }
    while (S.m.nodes.some((o) => Math.abs(o.x - x) < NODE_W && Math.abs(o.y - y) < 90)) y += 100;
  }
  n.x = snap(x); n.y = snap(y);
  S.m.nodes.push(n);
  if (src) link(src.id, src.port, n.id);
  S.sel = null; changed(); renderNodes(); select(n.id); reveal(n);
}
function reveal(n) {
  const r = $('crBoard').getBoundingClientRect(), z = S.v.z, h = (nodeEl(n.id).offsetHeight + 30) * z;
  const sx = n.x * z + S.v.x, sy = n.y * z + S.v.y;
  if (sx < 10) S.v.x += 30 - sx; else if (sx + NODE_W * z > r.width - 10) S.v.x -= sx + NODE_W * z - r.width + 30;
  if (sy < 10) S.v.y += 30 - sy; else if (sy + h > r.height - 10) S.v.y -= sy + h - r.height + 30;
  applyView();
}
function removeSelected() {
  if (S.edge !== null) {
    remember(); S.m.edges.splice(S.edge, 1); S.edge = null; changed(); renderNodes(); renderPanel(); return;
  }
  const n = node(S.sel);
  if (!n) return;
  if (n.type === 'start') { showToast('O Início não pode ser apagado.'); return; }
  remember();
  // Quem chegava nele passa a ir para o próximo: o desenho não fica cortado
  const main = Object.keys(B[n.type].ports)[0];
  const out = S.m.edges.find((e) => e.from === n.id && e.port === main && e.to !== n.id);
  S.m.edges = S.m.edges.filter((e) => e.from !== n.id)
    .flatMap((e) => (e.to !== n.id ? [e] : out ? [{ ...e, to: out.to }] : []));
  S.m.nodes = S.m.nodes.filter((o) => o.id !== n.id);
  S.sel = null; changed(); renderNodes(); renderPanel();
}
function duplicateNode() {
  const n = node(S.sel);
  if (!n || n.type === 'start') return;
  remember();
  const c = { ...clone(n), id: uid(), x: n.x + 40, y: n.y + 40 };
  S.m.nodes.push(c); changed(); renderNodes(); select(c.id);
}

function onBoardDown(ev) {
  if (!S.m || ev.target.closest('.cr-zoom, .cr-welcome') || (ev.button !== 0 && ev.button !== 1)) return;
  $('crBoard').focus({ preventScroll: true });
  const board = $('crBoard'), port = ev.target.closest('.cr-port'), el = ev.target.closest('.cr-node'), hit = ev.target.closest('.cr-edge-hit');
  const start = [ev.clientX, ev.clientY];
  let move, up;
  if (port && ev.button === 0) {
    const from = node(el.dataset.id), key = port.dataset.port, [x1, y1] = portPos(from, key);
    let over = null;
    move = (e) => {
      const [x, y] = toWorld(e);
      const t = document.elementFromPoint(e.clientX, e.clientY)?.closest('.cr-node');
      over = t && node(t.dataset.id).type !== 'start' ? t.dataset.id : null;
      [...$('crNodes').children].forEach((c) => c.classList.toggle('drop', c.dataset.id === over));
      renderEdges(`<path class="cr-edge sel" marker-end="url(#crArrowS)" d="M${x1},${y1 + 6} C${x1},${y1 + 60} ${x},${y - 60} ${x},${y}"/>`);
    };
    up = (e) => {
      if (over) { remember(); link(from.id, key, over); changed(); renderNodes(); } else {
        renderNodes();
        if (Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 25 && e.target.closest('#crBoard')) {
          const [x, y] = toWorld(e);
          openMenu(e.clientX, e.clientY, PALETTE.flatMap((g) => g[1]).map((t) => ({ label: B[t].t, icon: B[t].i, fn: () => addNode(t, x - NODE_W / 2, y, { id: from.id, port: key }) })));
        }
      }
    };
  } else if (el && ev.button === 0) {
    const n = node(el.dataset.id), ox = n.x, oy = n.y;
    let moved = false;
    select(n.id);
    move = (e) => {
      const dx = e.clientX - start[0], dy = e.clientY - start[1];
      if (!moved && Math.hypot(dx, dy) < 4) return;
      if (!moved) { remember(); moved = true; }
      n.x = snap(ox + dx / S.v.z); n.y = snap(oy + dy / S.v.z);
      const cur = nodeEl(n.id); cur.style.left = n.x + 'px'; cur.style.top = n.y + 'px';
      renderEdges();
    };
    up = () => { if (moved) changed(); };
  } else if (hit && ev.button === 0) {
    select(null, Number(hit.dataset.edge)); return;
  } else {
    const { x, y } = S.v;
    let moved = false;
    board.classList.add('panning');
    move = (e) => { moved = moved || Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 3; S.v.x = x + e.clientX - start[0]; S.v.y = y + e.clientY - start[1]; applyView(); };
    up = () => { board.classList.remove('panning'); if (!moved) select(null); };
  }
  ev.preventDefault();
  drag(move, up);
}
function drag(move, up) {
  const end = (e) => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', end);
    up(e);
  };
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', end); window.addEventListener('pointercancel', end);
}
function onPaletteDown(ev) {
  const b = ev.target.closest('button[data-type]');
  if (!b || !S.m || ev.button !== 0) return;
  const start = [ev.clientX, ev.clientY];
  let ghost = null;
  drag((e) => {
    if (!ghost && Math.hypot(e.clientX - start[0], e.clientY - start[1]) < 6) return;
    if (!ghost) { ghost = document.createElement('div'); ghost.className = 'cr-ghost'; ghost.textContent = B[b.dataset.type].t; document.body.appendChild(ghost); }
    ghost.style.left = e.clientX + 'px'; ghost.style.top = e.clientY + 'px';
  }, (e) => {
    if (!ghost) { addNode(b.dataset.type); return; }
    ghost.remove();
    if (document.elementFromPoint(e.clientX, e.clientY)?.closest('#crBoard')) { const [x, y] = toWorld(e); addNode(b.dataset.type, x - NODE_W / 2, y - 20); }
  });
}

/* ==================== MENUS E AVISOS ==================== */
let menuEl = null;
function closeMenu() { if (menuEl) { menuEl.remove(); menuEl = null; } }
function openMenu(x, y, items, empty = '') {
  closeMenu();
  menuEl = document.createElement('div');
  menuEl.className = 'cr-menu';
  menuEl.innerHTML = items.map((it, i) => `<button data-i="${i}" class="${it.cls || ''}">${it.icon ? icon(it.icon) : ''}<span>${escapeHtml(it.label)}${it.sub ? `<small>${escapeHtml(it.sub)}</small>` : ''}</span></button>`).join('')
    || `<div class="none">${escapeHtml(empty)}</div>`;
  const el = menuEl;
  el.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) { closeMenu(); items[Number(b.dataset.i)].fn(); } });
  document.body.appendChild(el);
  el.style.left = Math.max(6, Math.min(x, innerWidth - el.offsetWidth - 8)) + 'px';
  el.style.top = Math.max(6, Math.min(y, innerHeight - el.offsetHeight - 8)) + 'px';
}
const under = (btn) => { const r = btn.getBoundingClientRect(); return [r.left, r.bottom + 5]; };

function renderProblems() {
  if (!S.m) { $('crProblem').classList.remove('show'); return; }
  const bad = Object.fromEntries(S.problems.map((p) => [p.node, p.msg]));
  [...$('crNodes').children].forEach((el) => {
    const msg = bad[el.dataset.id];
    el.classList.toggle('bad', !!msg);
    const w = el.querySelector('.warn'); w.hidden = !msg; w.title = msg || '';
  });
  const chip = $('crProblem');
  chip.classList.toggle('show', S.problems.length > 0);
  if (S.problems.length) chip.firstElementChild.textContent = S.problems.length === 1 ? S.problems[0].msg : `Falta acertar ${S.problems.length} blocos`;
  const warn = $('crPanel').querySelector('.cr-warn');
  if (warn) { warn.textContent = bad[S.sel] || ''; warn.hidden = !bad[S.sel]; }
}
function goToProblem() {
  const p = S.problems[0];
  if (p && node(p.node)) { select(p.node); reveal(node(p.node)); }
}

/* ==================== PAINEL DA DIREITA ==================== */
const field = (label, html, hint) => `<div class="field"><label>${label}</label>${html}${hint ? `<div class="hint">${hint}</div>` : ''}</div>`;
const options = (map, cur) => Object.entries(map).map(([k, v]) => `<option value="${escapeHtml(k)}" ${k === String(cur) ? 'selected' : ''}>${escapeHtml(v)}</option>`).join('');
const sel = (path, map, cur) => `<select class="input" data-k="${path}">${options(map, cur)}</select>`;
const num = (path, v, unit, min = 0, step = 'any') => `<div class="field-row"><input class="input input-num" type="number" min="${min}" step="${step}" data-k="${path}" data-t="num" value="${v}" /><span class="unit">${unit}</span></div>`;
function eyeSel(path, cur, none) {
  const map = {};
  if (none || !eye(cur)) map[''] = none || 'Escolha…';
  S.m.eyes.forEach((e) => { map[e.id] = e.name; });
  map.__new = '+ Criar um olho novo…';
  return `<div class="field-row">${sel(path, map, eye(cur) ? cur : '')}${eye(cur) ? `<button class="icon-btn" data-edit-eye="${escapeHtml(cur)}" title="Abrir este olho">${icon('i-eye')}</button>` : ''}</div>`;
}
function keySel(path, cur) {
  const map = cur ? {} : { '': 'Escolha…' };
  Object.assign(map, MOUSE);
  COMMON_KEYS.forEach((k) => { map[k] = comboDisplay(k); });
  if (cur && !map[cur]) map[cur] = comboDisplay(cur);
  map.__cap = 'Outra tecla: aperte no teclado…';
  return `<select class="input cr-key" data-k="${path}">${options(map, cur)}</select>`;
}
function condFields(c, title) {
  const what = { see: 'um olho achar algo', gone: 'um olho não achar mais', measure: 'uma medida de um olho', relation: 'a posição entre dois olhos', counter: 'o valor de um contador' };
  let h = field(title, sel('cond.what', what, c.what));
  const op = sel('cond.op', { '<': 'for menor que', '>': 'for maior que', '=': 'for igual a' }, c.op);
  if (c.what === 'counter') return h + field('Contador', `<input class="input" data-k="cond.counter" value="${escapeHtml(c.counter)}" />`) + field('Quando', op + num('cond.value', c.value, '', -1e9));
  h += field(c.what === 'relation' ? 'Primeiro olho' : 'Olho', eyeSel('cond.eye', c.eye));
  if (c.what === 'measure') {
    h += field('O que medir', sel('cond.measure', { fill: 'quanto está preenchido (%)', y: 'posição vertical (0 = topo, 100 = baixo)', x: 'posição horizontal (0 = esquerda, 100 = direita)', h: 'altura (pixels)', w: 'largura (pixels)' }, c.measure))
      + field('Quando', op + num('cond.value', c.value, c.measure === 'w' || c.measure === 'h' ? 'px' : '%'));
  }
  if (c.what === 'relation') {
    h += field('Estar', sel('cond.rel', { inside: 'em cima de', outside: 'fora de', above: 'acima de', below: 'abaixo de', left: 'à esquerda de', right: 'à direita de' }, c.rel))
      + field('Segundo olho', eyeSel('cond.other', c.other));
  }
  return h;
}
function blockFields(n) {
  const p = n.p;
  switch (n.type) {
    case 'wait_until': return condFields(p.cond, 'Esperar até') + field('Por pelo menos', num('stable', p.stable, 's'), 'Evita reagir a algo que só piscou na tela.')
      + field('Desistir depois de', num('timeout', p.timeout, 's'), '0 = espera o tempo que for. Ao desistir, segue por “demorou”.');
    case 'if': return condFields(p.cond, 'Ir para “sim” se');
    case 'follow': return followFields(n);
    case 'key': return field('Tecla ou botão', keySel('key', p.key))
      + field('O que fazer', sel('action', { tap: 'Apertar e soltar', hold: 'Segurar por um tempo', down: 'Segurar e não soltar', up: 'Soltar' }, p.action), p.action === 'down' ? 'Fica apertada até um bloco “Soltar” ou até o macro terminar.' : '')
      + (p.action === 'hold' ? field('Segurar por', num('secs', p.secs, 's')) : '')
      + (p.action === 'tap' || p.action === 'hold' ? field('Quantas vezes', num('times', p.times, 'vez(es)', 1, 1)) + (p.times > 1 ? field('Intervalo entre elas', num('gap', p.gap, 's')) : '') : '');
    case 'click': return field('Onde', sel('at', { eye: 'No que um olho achar', point: 'Em um ponto fixo' }, p.at))
      + (p.at === 'eye' ? field('Olho', eyeSel('eye', p.eye), 'Clica no meio do que ele achar.')
        : field('Ponto', `<button class="btn" data-act="point">${icon('i-target')}${p.point ? `${p.point.x}, ${p.point.y} · trocar` : 'Marcar na tela'}</button>`, p.point && p.point.win ? 'Acompanha a janela se ela mudar de lugar.' : ''))
      + field('Botão', sel('button', { left: 'Esquerdo', right: 'Direito', middle: 'Do meio', double: 'Duplo clique', move: 'Só levar o mouse até lá' }, p.button))
      + (p.at === 'eye' ? `<details><summary>Clicar um pouco ao lado</summary>${field('Para a direita', num('dx', p.dx, 'px', -5000, 1))}${field('Para baixo', num('dy', p.dy, 'px', -5000, 1))}</details>` : '');
    case 'text': return field('Texto', `<textarea class="input textarea" rows="4" data-k="text">${escapeHtml(p.text)}</textarea>`);
    case 'wait': return field('Esperar no mínimo', num('min', p.min, 's')) + field('E no máximo', num('max', p.max, 's'), 'Se forem diferentes, sorteia um tempo entre os dois.');
    case 'loop': return field('Quantas voltas', num('times', p.times, 'voltas', 0, 1), '0 = sem parar.');
    case 'counter': return field('Nome', `<input class="input" data-k="name" value="${escapeHtml(p.name)}" />`)
      + field('O que fazer', sel('op', { add: 'Somar', set: 'Mudar para' }, p.op)) + field('Valor', num('value', p.value, '', -1e9));
    case 'notify': return field('Mensagem', `<input class="input" data-k="text" value="${escapeHtml(p.text)}" />`)
      + `<label class="switch-row"><input type="checkbox" data-k="beep" data-t="bool" ${p.beep ? 'checked' : ''} /><span class="switch"></span><span class="switch-text"><b>Tocar um som</b></span></label>`;
    default: return '';
  }
}
function followFields(n) {
  const p = n.p, push = { up: 'para cima', down: 'para baixo', left: 'para a esquerda', right: 'para a direita' };
  return reportHtml(n.id) + field('O que você controla', eyeSel('mover', p.mover), 'Exemplo: a barra verde.') + field('O que ele deve seguir', eyeSel('goal', p.goal), 'Exemplo: o peixe.')
    + field('Como se controla', sel('mode', { hold: 'Segura para ir, solta para voltar', two: 'Uma tecla para cada lado' }, p.mode))
    + field('A tecla empurra', sel('push', push, p.push)) + field(p.mode === 'two' ? `Tecla para ${DIRS[p.push]}` : 'Tecla ou botão', keySel('key', p.key))
    + (p.mode === 'two' ? field(`Tecla para ${DIRS[OPPOSITE[p.push]]}`, keySel('key2', p.key2)) : '')
    + field('Acaba quando sumir', eyeSel('end_eye', p.end_eye, 'qualquer um dos dois')) + field('Sumido por', num('lost', p.lost, 's'))
    + `<details><summary>Ajuste fino</summary>${field('Folga', num('slack', p.slack, '%'), 'Maior = menos toques na tecla. Menor = mais colado no alvo.')}`
    + `${field('Atraso do jogo', num('delay_ms', p.delay_ms, 'ms'), 'Aumente se a barra sempre passa do ponto.')}${field('Tempo máximo', num('max', p.max, 's'), '0 = sem limite.')}</details>`;
}
function reportHtml(id) {
  const r = S.reports[id];
  if (!r) return '';
  const s = r.samples, T = Math.max(.1, s[s.length - 1][0]), X = (t) => (t / T * 260).toFixed(1), Y = (v) => (v * 1.1).toFixed(1);
  const band = s.map((q) => `${X(q[0])},${Y(q[1] - q[3] / 2)}`).concat([...s].reverse().map((q) => `${X(q[0])},${Y(q[1] + q[3] / 2)}`)).join(' ');
  return `<div class="field"><label>Última vez: ${r.inside}% do tempo em cima <em>(${fmt(r.secs)} s, ${r.fps} olhadas por segundo)</em></label>
    <svg class="cr-chart" viewBox="0 0 260 110" preserveAspectRatio="none"><polygon points="${band}" fill="var(--play)" opacity=".35"/><polyline points="${s.map((q) => `${X(q[0])},${Y(q[2])}`).join(' ')}" fill="none" stroke="var(--warn)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <div class="cr-legend"><span><i style="background:var(--play);opacity:.5"></i>o que você controla</span><span><i style="background:var(--warn)"></i>o alvo</span></div></div>`;
}

function eyeThumb(e) {
  if (e.kind === 'image' && safeB64(e.image_b64)) return `<span class="th" style="background-image:url(data:image/png;base64,${e.image_b64})"></span>`;
  if (e.kind === 'color' && e.colors.length) return `<span class="th">${e.colors.map((c) => `<i style="background:${escapeHtml(c)}"></i>`).join('')}</span>`;
  return `<span class="th">${icon('i-eye')}</span>`;
}
function eyeStatus(e) {
  if (e.kind === 'color' ? !e.colors.length : !e.image_b64) return ['no', e.kind === 'color' ? 'falta escolher a cor' : 'falta recortar a imagem'];
  return ['', `${e.kind === 'color' ? 'por cor' : 'por imagem'}${e.area ? '' : ', na tela toda'}`];
}
function setPanel(p) { S.panel = p; stopCapture(); renderPanel(); }
function renderPanel() {
  document.querySelectorAll('.cr-tabs button').forEach((b) => b.classList.toggle('on', b.dataset.panel === S.panel));
  $('crEyeCount').textContent = S.m && S.m.eyes.length ? `(${S.m.eyes.length})` : '';
  const box = $('crPanel');
  if (!S.m) { box.innerHTML = ''; return; }
  if (S.panel === 'eyes') {
    box.innerHTML = `<h3>Olhos</h3><div class="desc">Cada olho procura uma coisa em um pedaço da tela. Os blocos usam o que eles veem.</div>`
      + S.m.eyes.map((e) => { const [cls, st] = eyeStatus(e); return `<button class="cr-eye" data-edit-eye="${escapeHtml(e.id)}">${eyeThumb(e)}<div><b>${escapeHtml(e.name)}</b><small class="${cls}">${st}</small></div>${icon('i-right')}</button>`; }).join('')
      + `<button class="btn btn-primary" data-act="new-eye">${icon('i-plus')}Novo olho</button>`;
    return;
  }
  const n = node(S.sel);
  if (S.edge !== null) {
    box.innerHTML = `<h3>Ligação</h3><div class="desc">Mostra o que roda depois.</div><button class="btn btn-ghost-danger" data-act="del">${icon('i-trash')}Apagar ligação</button>`;
  } else if (!n) {
    box.innerHTML = `<h3>Desenhe o macro</h3><div class="hint">Clique em um bloco à esquerda para colocá-lo no desenho, já ligado ao selecionado.</div>
      <div class="hint">Puxe da bolinha de baixo de um bloco até outro para ligar. O macro segue as setas a partir do Início.</div>
      <div class="hint">Para ele enxergar algo, crie um olho na aba Olhos.</div>
      <div class="hint">Alguns jogos online proíbem macros e podem punir a conta. Confira as regras do jogo.</div>`;
  } else {
    box.innerHTML = `<h3>${B[n.type].t}</h3><div class="desc">${B[n.type].d || 'O macro começa aqui.'}</div><div class="cr-warn" hidden></div>${blockFields(n)}`
      + (n.type === 'start' ? '' : `<div class="cr-foot"><button class="btn btn-sm" data-act="dup">Duplicar</button><button class="btn btn-sm btn-ghost-danger" data-act="del">${icon('i-trash')}Apagar</button></div>`);
    renderProblems();
  }
}
function setPath(obj, path, v) { const ks = path.split('.'), last = ks.pop(); ks.reduce((o, k) => o[k], obj)[last] = v; }

function onPanelInput(ev) {
  const el = ev.target, n = node(S.sel), k = el.dataset.k;
  if (!k || !n) return;
  const isSel = el.tagName === 'SELECT', t = el.dataset.t;
  if (ev.type === 'input' && (isSel || t === 'bool')) return;       // esses mudam no "change"
  if (ev.type === 'change' && !isSel && t !== 'bool') {             // terminou de digitar
    if (t === 'num' && el.value === '') renderPanel(); else if (k === 'times') renderPanel();
    return;
  }
  let v = t === 'num' ? parseFloat(el.value) : t === 'bool' ? el.checked : el.value;
  if (t === 'num' && !Number.isFinite(v)) return;
  if (v === '__new') { editEye(null, (id) => { remember(); setPath(n.p, k, id); changed(); refreshNode(n.id); renderPanel(); }); renderPanel(); return; }
  if (v === '__cap') { startCapture(k, el); return; }
  remember(`${n.id}.${k}`);
  setPath(n.p, k, v);
  if (k === 'at') S.m.edges = S.m.edges.filter((e) => e.from !== n.id || portsOf(n)[e.port] !== undefined);
  if (n.type === 'wait' && k === 'min' && n.p.max < v) { n.p.max = v; const mx = $('crPanel').querySelector('[data-k="max"]'); if (mx) mx.value = v; }
  changed(); refreshNode(n.id);
  if (isSel) renderPanel();
}

/* ---------- capturar uma tecla ---------- */
function startCapture(path, el) {
  S.capture = { path, id: S.sel };
  el.classList.add('capturing');
  el.innerHTML = '<option>Aperte a tecla agora…</option>';
  el.blur();
  apiCall('set_ui_key_capture', true);
}
function stopCapture() {
  if (!S.capture) return;
  S.capture = null;
  apiCall('set_ui_key_capture', false);
}
function onCaptureKey(ev) {
  if (!S.capture) return;
  ev.preventDefault(); ev.stopImmediatePropagation();
  const only = { ShiftLeft: 'SHIFT', ShiftRight: 'SHIFT', ControlLeft: 'CTRL', ControlRight: 'CTRL', AltLeft: 'ALT' }[ev.code];
  if (ev.type === 'keydown' && only) return;            // espera: pode ser um atalho
  let key;
  if (ev.type === 'keyup') { if (!only) return; key = only; } else {
    const main = keyFromEvent(ev);
    if (!main) return;
    key = [ev.ctrlKey && 'CTRL', ev.altKey && 'ALT', ev.shiftKey && 'SHIFT', main].filter(Boolean).join('+');
  }
  const { path, id } = S.capture;
  stopCapture();
  const n = node(id);
  if (n) { remember(); setPath(n.p, path, key); changed(); refreshNode(id); }
  renderPanel();
}

/* ==================== FOTO DA TELA ==================== */
async function takePhoto(purpose) {
  S.photoFor = purpose;
  const r = await call('photo_start');
  if (r && !r.ok) showToast(r.msg, 'warn');
}
window.crPhotoReady = async (ok) => {
  const purpose = S.photoFor;
  S.photoFor = null;
  if (!ok || !purpose) return;
  const p = await call('get_photo');
  if (!p) return;
  const cv = await toCanvas(p.b64);
  if (!cv) return;
  if (p.black) showToast('A foto saiu preta. Coloque o jogo em modo janela ou “tela cheia sem borda” e tente de novo.', 'warn', 9000);
  ED.photo = { cv, x: p.x, y: p.y, win: p.win };
  if (purpose.point) { openPoint(purpose.point); return; }
  setTool('area');
};
function toCanvas(b64) {
  return new Promise((res) => {
    const im = new Image();
    im.onload = () => { const c = document.createElement('canvas'); c.width = im.width; c.height = im.height; c.getContext('2d', { willReadFrequently: true }).drawImage(im, 0, 0); res(c); };
    im.onerror = () => res(null);
    im.src = 'data:image/png;base64,' + b64;
  });
}
const toB64 = (cv) => cv.toDataURL('image/png').split(',')[1];
/** A janela fotografada, se o ponto estiver dentro dela: assim a área acompanha a janela. */
function winAt(x, y) {
  const w = ED.photo && ED.photo.win;
  return w && x >= w.x && y >= w.y && x < w.x + w.w && y < w.y + w.h ? w : null;
}

/* ==================== EDITOR DO OLHO ==================== */
const ED = { open: false, eye: null, isNew: false, done: null, photo: null, snap: null, tool: 'area', z: 1, x: 0, y: 0, res: null, mask: null, box: null, live: false, point: null, hover: null, sent: null, testT: 0 };
const newEye = () => ({ id: uid(), name: `Olho ${S.m.eyes.length + 1}`, kind: 'color', area: null, colors: [], tol: 10, min_size: 12, pieces: 'join', image_b64: '', min_conf: 70, snap_b64: '' });

async function editEye(id, done) {
  Object.assign(ED, { open: true, eye: id ? clone(eye(id)) : newEye(), isNew: !id, done, point: null, snap: null, res: null, mask: null, box: null, sent: null });
  if (ED.eye.snap_b64) ED.snap = await toCanvas(ED.eye.snap_b64);
  $('crEdBody').classList.remove('solo');
  $('crEyeModal').classList.add('open');
  setTool(ED.snap ? (ED.eye.kind === 'color' ? 'pick' : 'crop') : 'area');
  test();
}
function openPoint(id) {
  Object.assign(ED, { open: true, eye: null, point: id, snap: null, res: null, mask: null, box: null });
  $('crEdBody').classList.add('solo');
  $('crEyeModal').classList.add('open');
  setTool('point');
}
function closeEditor() {
  setLive(false);
  ED.open = false; ED.photo = null; ED.snap = null; ED.eye = null;
  $('crEyeModal').classList.remove('open');
}
function saveEye() {
  setLive(false);
  const e = ED.eye;
  e.name = e.name.trim() || 'Olho';
  e.snap_b64 = ED.snap ? toB64(ED.snap) : e.snap_b64;
  const done = ED.done;
  if (!done) remember();
  const i = S.m.eyes.findIndex((o) => o.id === e.id);
  if (i >= 0) S.m.eyes[i] = e; else S.m.eyes.push(e);
  closeEditor();
  if (done) done(e.id);
  changed(); renderNodes(); renderPanel();
}
function deleteEye() {
  const id = ED.eye.id;
  closeEditor();
  if (!eye(id)) return;
  remember(); S.m.eyes = S.m.eyes.filter((e) => e.id !== id);
  changed(); renderNodes(); renderPanel();
  showToast('Olho apagado.', 'info', 0, { label: 'Desfazer', fn: undo });
}

const TIPS = {
  area: 'Arraste em volta do lugar onde ele deve procurar. Quanto menor a área, mais rápido e certeiro.',
  pick: 'Clique em cima da cor que ele deve achar. Se a cor muda durante o jogo, clique em cada uma.',
  crop: 'Arraste em volta do desenho que ele deve achar, bem justo.',
  point: 'Clique no lugar exato.',
};
function setTool(t) {
  ED.tool = t;
  renderEditor(); fitImage(); draw();
}
const viewImg = () => (ED.tool === 'area' || ED.tool === 'point' ? ED.photo && ED.photo.cv : ED.snap);

function renderEditor() {
  const pt = !!ED.point, e = ED.eye, tool = (t, label) => `<button class="${ED.tool === t ? 'active' : ''}" data-tool="${t}" ${t !== 'area' && !ED.snap ? 'disabled' : ''}>${label}</button>`;
  $('crEdHead').innerHTML = pt
    ? `<div class="modal-title">Marque onde clicar</div><button class="btn" data-ed="photo">${icon('i-camera')}Outra foto</button><button class="btn" data-ed="cancel">Cancelar</button>`
    : `<div class="modal-title">${ED.isNew ? 'Novo olho' : 'Olho'}</div><button class="btn" data-ed="photo">${icon('i-camera')}Fotografar a tela</button>
       <div class="segmented">${tool('area', '1. Área')}${e.kind === 'color' ? tool('pick', '2. Cor') : tool('crop', '2. Imagem')}</div>
       <button class="btn ${ED.live ? 'btn-primary' : ''}" data-ed="live" title="Mostra o que este olho está vendo na tela agora">${icon('i-eye')}${ED.live ? 'Congelar' : 'Ao vivo'}</button>
       <button class="btn" data-ed="cancel">Cancelar</button><button class="btn btn-primary" data-ed="save">Pronto</button>`;
  const empty = !viewImg();
  $('crViewEmpty').classList.toggle('show', empty);
  if (empty) {
    $('crViewEmpty').innerHTML = `<p>${ED.eye && ED.eye.area && ED.tool === 'area' ? 'Este olho já tem uma área marcada. Tire outra foto para trocar.' : `A janela vai se esconder. Deixe na tela o que ele deve ver e aperte <b>${escapeHtml($('kbdRec').textContent)}</b> para tirar a foto.`}</p><button class="btn btn-primary" data-ed="photo">${icon('i-camera')}Fotografar a tela</button>`;
  }
  $('crTip').textContent = empty || ED.live ? (ED.live ? 'Ao vivo. Clique em Congelar quando aparecer o que você quer marcar.' : '') : TIPS[ED.tool];
  if (pt) return;
  const a = e.area;
  $('crEdSide').innerHTML = `<div class="cr-res" id="crRes"></div>`
    + field('Nome', `<input class="input" data-e="name" maxlength="60" value="${escapeHtml(e.name)}" />`)
    + field('Procurar por', `<div class="segmented"><button data-kind="color" class="${e.kind === 'color' ? 'active' : ''}">Cor</button><button data-kind="image" class="${e.kind === 'image' ? 'active' : ''}">Imagem</button></div>`,
      e.kind === 'color' ? 'Bom para barras, marcadores e vida.' : 'Bom para ícones e botões que não mudam de tamanho.')
    + field('Área', `<div class="hint">${a ? `${a.w} × ${a.h} pixels${a.win ? `, presa à janela “${escapeHtml((a.win.title || a.win.exe).slice(0, 40))}”` : ''}` : 'Ainda não marcada: ele procura na tela toda, o que é mais lento.'}</div>`)
    + (e.kind === 'color'
      ? field('Cores', e.colors.length ? `<div class="cr-swatches">${e.colors.map((c, i) => `<button data-color="${i}" title="Tirar esta cor"><i style="background:${escapeHtml(c)}"></i>${escapeHtml(c)} ×</button>`).join('')}</div>` : '<div class="hint">Nenhuma ainda. Clique na cor dentro da imagem.</div>')
        + field(`Tolerância: <span id="crTolV">${fmt(e.tol)}</span>%`, `<input type="range" class="range" min="1" max="40" step="1" data-e="tol" value="${e.tol}" />`, 'Aumente se falha em achar. Diminua se pega coisa errada. O rosa mostra tudo o que foi aceito.')
        + `<details><summary>Ajuste fino</summary>${field('Ignorar manchas menores que', `<div class="field-row"><input class="input input-num" type="number" min="1" data-e="min_size" value="${e.min_size}" /><span class="unit">pixels</span></div>`)}
          ${field('Se houver vários pedaços', `<select class="input" data-e="pieces">${options({ join: 'Juntar (algo passa na frente)', largest: 'Usar só o maior' }, e.pieces)}</select>`)}</details>`
      : field('Imagem', safeB64(e.image_b64) ? `<img class="cr-crop" alt="" src="data:image/png;base64,${e.image_b64}" />` : '<div class="hint">Nenhuma ainda. Recorte o desenho dentro da área.</div>')
        + field(`Semelhança mínima: <span id="crConfV">${fmt(e.min_conf)}</span>%`, `<input type="range" class="range" min="30" max="99" step="1" data-e="min_conf" value="${e.min_conf}" />`, 'Diminua se falha em achar. Aumente se confunde com outra coisa.'))
    + (ED.isNew ? '' : `<div class="cr-foot"><button class="btn btn-sm btn-ghost-danger" data-ed="delete">${icon('i-trash')}Apagar olho</button></div>`);
  $('crEdSide').querySelectorAll('.range').forEach(paintRange);
  renderResult();
}
function renderResult() {
  const el = $('crRes'), r = ED.res, e = ED.eye;
  if (!el || !e) return;
  const missing = e.kind === 'color' ? !e.colors.length : !e.image_b64;
  el.className = 'cr-res' + (missing || !r ? '' : r.found ? ' ok' : ' no');
  el.textContent = !ED.snap ? 'Comece fotografando a tela.' : missing ? (e.kind === 'color' ? 'Agora clique na cor.' : 'Agora recorte a imagem.') : !r ? 'Procurando…'
    : e.kind === 'image' ? `${r.found ? 'Achou' : 'Não achou'}: ${r.conf}% parecido (mínimo ${fmt(e.min_conf)}%)`
      : r.found ? `Achou: ${Math.round(r.w)} × ${Math.round(r.h)} pixels, área ${r.fill}% preenchida` : 'Não achou nada com essa cor.';
}

/* ---------- testar na foto ou ao vivo ---------- */
const bare = () => ({ ...ED.eye, snap_b64: '' });
async function setResult(r) {
  ED.res = r;
  ED.mask = r && r.mask ? await toCanvas(r.mask) : null;
  renderResult(); draw();
}
function test() {
  clearTimeout(ED.testT);
  ED.testT = setTimeout(async () => {
    if (!ED.open || !ED.snap || ED.live || !ED.eye) return;
    if (ED.sent !== ED.snap) { ED.sent = ED.snap; await call('set_test_image', toB64(ED.snap)); }
    if (!ED.eye) return;
    const r = await call('eye_test', bare());
    if (ED.open && ED.eye && !ED.live && r) setResult(r);
  }, 90);
}
async function setLive(on) {
  if (on === ED.live) return;
  if (on && !ED.eye.area) { showToast('Marque a área primeiro.', 'warn'); return; }
  ED.live = on;
  await call('set_live', on);
  if (!on) { if (ED.open) { ED.sent = null; renderEditor(); test(); } return; }
  if (ED.tool === 'area') setTool(ED.eye.kind === 'color' ? 'pick' : 'crop'); else renderEditor();
  while (ED.live && ED.open) {
    const r = await call('eye_live', bare());
    if (!r) { ED.live = false; call('set_live', false); renderEditor(); break; }
    if (!ED.live || !ED.open) break;
    const first = !ED.snap;
    ED.snap = await toCanvas(r.img);
    if (first) { renderEditor(); fitImage(); }
    await setResult(r);
    await new Promise((res) => setTimeout(res, 60));
  }
}

/* ---------- imagem com zoom ---------- */
function fitImage() {
  const im = viewImg(), r = $('crView').getBoundingClientRect();
  if (!im || !r.width) return;
  ED.z = Math.min(8, (r.width - 24) / im.width, (r.height - 24) / im.height);
  ED.x = (r.width - im.width * ED.z) / 2; ED.y = (r.height - im.height * ED.z) / 2;
}
function draw() {
  const cv = $('crCanvas'), r = $('crView').getBoundingClientRect(), k = window.devicePixelRatio || 1, im = viewImg();
  if (!r.width) return;
  const w = Math.round(r.width * k), h = Math.round(r.height * k);
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const c = cv.getContext('2d');
  c.setTransform(k, 0, 0, k, 0, 0); c.clearRect(0, 0, r.width, r.height);
  if (!im) return;
  c.imageSmoothingEnabled = ED.z < 1;
  c.drawImage(im, ED.x, ED.y, im.width * ED.z, im.height * ED.z);
  const box = (b, color, dash) => { c.setLineDash(dash || []); c.lineWidth = 2; c.strokeStyle = color; c.strokeRect(ED.x + b.x * ED.z, ED.y + b.y * ED.z, b.w * ED.z, b.h * ED.z); c.setLineDash([]); };
  const inSnap = im === ED.snap;
  if (inSnap && ED.mask) c.drawImage(ED.mask, ED.x, ED.y, im.width * ED.z, im.height * ED.z);
  if (inSnap && ED.res && ED.res.found) box({ x: ED.res.left, y: ED.res.top, w: ED.res.w, h: ED.res.h }, '#22c55e');
  if (ED.tool === 'area' && ED.eye && ED.eye.area && ED.photo && !ED.box) box({ x: ED.eye.area.x - ED.photo.x, y: ED.eye.area.y - ED.photo.y, w: ED.eye.area.w, h: ED.eye.area.h }, '#38bdf8');
  if (ED.box) box(ED.box, '#ffffff', [6, 4]);
  if (ED.hover && ED.tool === 'pick') {
    const [px, py, hex] = ED.hover, x = Math.min(px + 14, r.width - 104), y = Math.max(8, py - 40);
    c.fillStyle = 'rgba(0,0,0,.8)'; c.fillRect(x, y, 96, 28); c.fillStyle = hex; c.fillRect(x + 4, y + 4, 20, 20);
    c.fillStyle = '#fff'; c.font = '12px Consolas, monospace'; c.fillText(hex, x + 30, y + 18);
  }
}
function imgPos(ev) { const r = $('crView').getBoundingClientRect(); return [(ev.clientX - r.left - ED.x) / ED.z, (ev.clientY - r.top - ED.y) / ED.z]; }
function pixel(im, x, y) {
  const d = im.getContext('2d').getImageData(Math.floor(x), Math.floor(y), 1, 1).data;
  return '#' + [d[0], d[1], d[2]].map((v) => v.toString(16).padStart(2, '0')).join('');
}
const inside = (im, x, y) => x >= 0 && y >= 0 && x < im.width && y < im.height;
function crop(im, b) { const c = document.createElement('canvas'); c.width = b.w; c.height = b.h; c.getContext('2d', { willReadFrequently: true }).drawImage(im, b.x, b.y, b.w, b.h, 0, 0, b.w, b.h); return c; }

function onViewDown(ev) {
  const im = viewImg();
  if (!im || ED.live) return;
  ev.preventDefault();
  const [x0, y0] = imgPos(ev);
  if (ev.button !== 0) {
    const sx = ev.clientX, sy = ev.clientY, { x, y } = ED;
    drag((e) => { ED.x = x + e.clientX - sx; ED.y = y + e.clientY - sy; draw(); }, () => {});
    return;
  }
  if (ED.tool === 'pick') {
    if (!inside(im, x0, y0)) return;
    const hex = pixel(im, x0, y0);
    if (ED.eye.colors.includes(hex)) return;
    if (ED.eye.colors.length >= 8) { showToast('São no máximo 8 cores. Tire uma antes.', 'warn'); return; }
    ED.eye.colors.push(hex); renderEditor(); test();
    return;
  }
  if (ED.tool === 'point') {
    if (!inside(im, x0, y0)) return;
    const x = Math.floor(x0) + ED.photo.x, y = Math.floor(y0) + ED.photo.y, n = node(ED.point);
    if (n) { remember(); n.p.point = { x, y, win: winAt(x, y) }; changed(); refreshNode(n.id); }
    closeEditor(); renderPanel();
    return;
  }
  const lim = (v, hi) => Math.min(hi, Math.max(0, v));
  drag((e) => {
    const [x1, y1] = imgPos(e);
    const l = Math.floor(lim(Math.min(x0, x1), im.width)), t = Math.floor(lim(Math.min(y0, y1), im.height));
    ED.box = { x: l, y: t, w: Math.ceil(lim(Math.max(x0, x1), im.width)) - l, h: Math.ceil(lim(Math.max(y0, y1), im.height)) - t };
    draw();
  }, () => {
    const b = ED.box;
    ED.box = null;
    if (!b || b.w < 4 || b.h < 4) { draw(); return; }
    if (ED.tool === 'area') {
      const x = b.x + ED.photo.x, y = b.y + ED.photo.y;
      ED.eye.area = { x, y, w: b.w, h: b.h, win: winAt(x + b.w / 2, y + b.h / 2) };
      ED.snap = crop(im, b); ED.res = null; ED.mask = null;
      setTool(ED.eye.kind === 'color' ? 'pick' : 'crop');
    } else { ED.eye.image_b64 = toB64(crop(im, b)); renderEditor(); }
    test();
  });
}

function onEditorClick(ev) {
  const b = ev.target.closest('button');
  if (!b) return;
  const act = b.dataset.ed;
  if (act === 'photo') { setLive(false); takePhoto(ED.point ? { point: ED.point } : { eye: true }); }
  else if (act === 'cancel') closeEditor();
  else if (act === 'save') saveEye();
  else if (act === 'live') setLive(!ED.live);
  else if (act === 'delete') deleteEye();
  else if (b.dataset.tool) setTool(b.dataset.tool);
  else if (b.dataset.kind && b.dataset.kind !== ED.eye.kind) {
    ED.eye.kind = b.dataset.kind; ED.res = null; ED.mask = null;
    setTool(ED.tool === 'area' ? 'area' : ED.eye.kind === 'color' ? 'pick' : 'crop'); test();
  } else if (b.dataset.color) { ED.eye.colors.splice(Number(b.dataset.color), 1); ED.res = null; ED.mask = null; renderEditor(); draw(); test(); }
}
function onEditorInput(ev) {
  const k = ev.target.dataset.e;
  if (!k || !ED.eye) return;
  if (ev.target.type === 'range') paintRange(ev.target);
  if (k === 'name' || k === 'pieces') ED.eye[k] = ev.target.value;
  else { const v = parseFloat(ev.target.value); if (!Number.isFinite(v)) return; ED.eye[k] = v; }
  if (k === 'tol') $('crTolV').textContent = fmt(ED.eye.tol);
  if (k === 'min_conf') $('crConfV').textContent = fmt(ED.eye.min_conf);
  if (k !== 'name') test();
}

/* ==================== RODAR ==================== */
async function run() {
  if (!S.m || S.running || ED.open || document.querySelector('.modal-backdrop.open')) return;
  await flush();
  S.running = true;
  const r = await call('run', S.m);
  if (r && r.ok) return;
  S.running = false;
  if (!r) return;
  if (r.problems.length) { S.problems = r.problems; renderProblems(); goToProblem(); }
  showToast(r.msg, 'warn');
}
window.crRunHotkey = run;
window.crRunEnded = (res) => {
  S.running = false;
  (res.follows || []).forEach((f) => { S.reports[f.node] = f; });
  const f = (res.follows || []).slice(-1)[0];
  if (f && S.m && node(f.node)) { S.sel = f.node; S.edge = null; S.panel = 'block'; renderNodes(); reveal(node(f.node)); }
  if (S.m) renderPanel();
  if (res.reason === 'error') { showLinearDialog('O macro parou', res.msg || 'Algo deu errado.'); return; }
  const how = { end: 'O macro chegou ao fim', stop: 'O macro chegou ao bloco Parar', user: 'Macro parado' }[res.reason];
  const count = Object.entries(res.counters || {}).map(([k, v]) => `, ${k}: ${fmt(v)}`).join('');
  showToast(`${how} (${fmt(res.secs)} s${count}).${f ? ` Ficou ${f.inside}% do tempo em cima do alvo.` : ''}`, 'ok');
};

/* ==================== INÍCIO ==================== */
window.crSetActive = (on) => {
  S.active = on;
  document.getElementById('app').classList.toggle('creator', on);
  closeMenu();
  if (!on) { stopCapture(); flush(); }
  call('set_active', on);
  if (on) { if (!S.ready) boot(); else requestAnimationFrame(applyView); }
};
async function boot() {
  const l = await call('list');
  if (!l) return;
  S.ready = true;
  const id = l.last || (l.items[0] && l.items[0].id);
  if (id) setMacro(await call('load', id)); else renderAll();
}
async function openList(ev) {
  const [x, y] = under(ev.currentTarget);
  await flush();
  const l = await call('list');
  if (l) openMenu(x, y, l.items.map((i) => ({ label: i.name, icon: 'i-flow', cls: S.m && i.id === S.m.id ? 'on' : '', fn: () => openMacro(i.id) })), 'Nenhum macro ainda.');
}
async function removeMacro() {
  const { id, name } = S.m;
  clearTimeout(S.saveT); S.saveT = 0;
  if ((await call('delete', id)) === undefined) return;
  S.m = null; S.problems = [];
  await boot();
  showToast(`“${name}” foi apagado.`, 'info', 9000, { label: 'Desfazer', fn: async () => setMacro(await call('restore', id)) });
}
function moreMenu(ev) {
  const items = S.m ? [
    { label: 'Duplicar este macro', icon: 'i-plus', fn: async () => { await flush(); setMacro(await call('duplicate', S.m.id)); } },
    { label: 'Exportar para um arquivo', icon: 'i-save', sub: 'Para guardar ou mandar a alguém', fn: async () => { await flush(); call('export_dialog', S.m.id); } }] : [];
  items.push({ label: 'Importar de um arquivo', icon: 'i-folder', fn: async () => { await flush(); setMacro(await call('import_dialog')); } });
  if (S.m) items.push({ label: 'Apagar este macro', icon: 'i-trash', cls: 'danger', fn: removeMacro });
  openMenu(...under(ev.currentTarget), items);
}

document.addEventListener('DOMContentLoaded', () => {
  $('crPal').innerHTML = PALETTE.map(([g, ts]) => `<h4>${g}</h4>` + ts.map((t) => `<button class="cat-${B[t].c}" data-type="${t}" title="${B[t].t}: ${B[t].d}">${icon(B[t].i)}<span>${B[t].t}</span></button>`).join('')).join('');
  $('crWelcome').innerHTML = `<h2>Desenhe um macro que enxerga a tela</h2><p>Ele olha uma parte da tela, decide e age. Dá para seguir uma barra de pesca, clicar quando algo aparecer ou apertar uma tecla quando a vida baixar.</p><div class="cr-tpls">${TEMPLATES.map(([k, t, d, i], n) => `<button data-tpl="${k}" class="${n ? '' : 'first'}"><b>${icon(i)}${t}</b><span>${d}</span></button>`).join('')}</div>`;
  $('crWelcome').addEventListener('click', (e) => { const b = e.target.closest('button[data-tpl]'); if (b) newMacro(b.dataset.tpl); });
  $('crNew').addEventListener('click', (e) => openMenu(...under(e.currentTarget), TEMPLATES.map(([k, t, d, i]) => ({ label: t, sub: d, icon: i, fn: () => newMacro(k) }))));
  $('crOpen').addEventListener('click', openList);
  $('crMore').addEventListener('click', moreMenu);
  $('crUndo').addEventListener('click', () => S.m && undo());
  $('crRun').addEventListener('click', run);
  $('crPractice').addEventListener('click', openPractice);
  $('crProblem').addEventListener('click', goToProblem);
  $('crName').addEventListener('input', (e) => { if (S.m) { remember('name'); S.m.name = e.target.value; changed(); } });
  $('crName').addEventListener('keydown', (e) => { if (e.key === 'Enter') e.target.blur(); });
  document.querySelector('.cr-tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b && S.m) setPanel(b.dataset.panel); });

  $('crBoard').addEventListener('pointerdown', onBoardDown);
  $('crBoard').addEventListener('wheel', (e) => {
    if (!S.m) return;
    e.preventDefault();
    const r = $('crBoard').getBoundingClientRect();
    zoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  document.querySelector('.cr-zoom').addEventListener('click', (e) => {
    const z = e.target.dataset.z, r = $('crBoard').getBoundingClientRect();
    if (z === 'fit') fitView(); else if (z) zoomAt(z === 'in' ? 1.2 : 1 / 1.2, r.width / 2, r.height / 2);
  });
  $('crPal').addEventListener('pointerdown', onPaletteDown);
  $('crPal').addEventListener('click', (e) => { const b = e.target.closest('button[data-type]'); if (b && e.detail === 0) addNode(b.dataset.type); });

  const panel = $('crPanel');
  panel.addEventListener('input', onPanelInput);
  panel.addEventListener('change', onPanelInput);
  panel.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.editEye) editEye(b.dataset.editEye);
    else if (b.dataset.act === 'new-eye') editEye(null);
    else if (b.dataset.act === 'del') removeSelected();
    else if (b.dataset.act === 'dup') duplicateNode();
    else if (b.dataset.act === 'point') takePhoto({ point: S.sel });
  });

  $('crEyeModal').addEventListener('click', onEditorClick);
  $('crEdSide').addEventListener('input', onEditorInput);
  const view = $('crView');
  view.addEventListener('pointerdown', (e) => { if (e.target.id === 'crCanvas') onViewDown(e); });
  view.addEventListener('contextmenu', (e) => e.preventDefault());
  view.addEventListener('pointermove', (e) => {
    if (ED.tool !== 'pick' || ED.live) return;
    const im = viewImg(), [x, y] = imgPos(e), r = view.getBoundingClientRect();
    ED.hover = im && inside(im, x, y) ? [e.clientX - r.left, e.clientY - r.top, pixel(im, x, y)] : null;
    draw();
  });
  view.addEventListener('pointerleave', () => { ED.hover = null; draw(); });
  view.addEventListener('wheel', (e) => {
    if (!viewImg()) return;
    e.preventDefault();
    const r = view.getBoundingClientRect(), cx = e.clientX - r.left, cy = e.clientY - r.top, z = Math.min(24, Math.max(.05, ED.z * (e.deltaY < 0 ? 1.2 : 1 / 1.2)));
    ED.x = cx - (cx - ED.x) * z / ED.z; ED.y = cy - (cy - ED.y) * z / ED.z; ED.z = z; draw();
  }, { passive: false });
  new ResizeObserver(() => { if (ED.open) { fitImage(); draw(); } }).observe(view);

  document.addEventListener('pointerdown', (e) => { if (menuEl && !e.target.closest('.cr-menu')) closeMenu(); }, true);
  document.addEventListener('keydown', onCaptureKey, true);
  document.addEventListener('keyup', onCaptureKey, true);
  document.addEventListener('keydown', (e) => {
    if (!S.active) return;
    if (e.key === 'Escape') { if (menuEl) closeMenu(); else if (ED.open) closeEditor(); return; }
    if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '') || document.querySelector('.modal-backdrop.open') || !S.m) return;
    const ctrl = e.ctrlKey || e.metaKey, k = e.key.toLowerCase();
    if (ctrl && k === 'z') { e.preventDefault(); undo(); }
    else if (ctrl && k === 'd') { e.preventDefault(); duplicateNode(); }
    else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); removeSelected(); }
  });
});
window.addEventListener('pywebviewready', () => { if (S.active) { call('set_active', true); boot(); } });
window.__cr = { S, ED };
})();
