/* =====================================================================
   MacroAutomação — lógica da interface (WebView2 ⇄ Python)

   Funções chamadas pelo Python (não renomear):
     receiveFullState, updateGlobalStatus, updateStepLiveStatus,
     setRunningStep, showLinearDialog, showToast, openUpdateModalUI,
     updateDownloadProgressUI, openLicenseModal, onFailureCaptured,
     askKeepOldSteps, showUndoToast
   ===================================================================== */

const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}
const safeColor = (c) => (/^#[0-9a-f]{3,8}$/i.test(String(c || '')) ? c : '#000000');
const safeB64 = (b) => (/^[A-Za-z0-9+/=]+$/.test(String(b || '')) ? b : '');
const icon = (id) => `<svg><use href="#${id}"/></svg>`;

const HOTKEY_OPTIONS = [
  "F1","F2","F3","F4","F5","F6","F7","F8","F9","F10","F11","F12",
  "INSERT","DELETE","HOME","END","PAGE_UP","PAGE_DOWN","PAUSE","ESC"
];

const THEMES = {
  dark_modern: {
    label: "Azul Noturno",
    vars: {
      "--bg-main": "#0B0F19", "--bg-panel": "#111827", "--bg-input": "#1C2537", "--bg-hover": "#2A3650",
      "--border": "#243049", "--fg-primary": "#F8FAFC", "--fg-secondary": "#CBD5E1", "--fg-muted": "#8B9AB2",
      "--accent": "#3B82F6", "--accent-hover": "#2563EB", "--card-sel-bg": "#14213F"
    }
  },
  win11_graphite: {
    label: "Grafite",
    vars: {
      "--bg-main": "#111113", "--bg-panel": "#19191D", "--bg-input": "#232328", "--bg-hover": "#303038",
      "--border": "#2C2C34", "--fg-primary": "#FAFAFA", "--fg-secondary": "#D4D4D8", "--fg-muted": "#8E8E99",
      "--accent": "#6366F1", "--accent-hover": "#4F46E5", "--card-sel-bg": "#22223A"
    }
  },
  oled_black: {
    label: "Preto Total",
    vars: {
      "--bg-main": "#000000", "--bg-panel": "#0A0D13", "--bg-input": "#141A25", "--bg-hover": "#212A3B",
      "--border": "#1E2635", "--fg-primary": "#FFFFFF", "--fg-secondary": "#D0D7DE", "--fg-muted": "#8B949E",
      "--accent": "#0EA5E9", "--accent-hover": "#0284C7", "--card-sel-bg": "#071E30"
    }
  },
  ocean_blue: {
    label: "Oceano",
    vars: {
      "--bg-main": "#0E1A24", "--bg-panel": "#132330", "--bg-input": "#1B3040", "--bg-hover": "#264257",
      "--border": "#223A4C", "--fg-primary": "#ECFEFF", "--fg-secondary": "#C7D9E0", "--fg-muted": "#8AA3AE",
      "--accent": "#14B8A6", "--accent-hover": "#0D9488", "--card-sel-bg": "#0F3A3F"
    }
  },
  light_clean: {
    label: "Claro",
    vars: {
      "--bg-main": "#EEF2F7", "--bg-panel": "#FFFFFF", "--bg-input": "#F3F6FA", "--bg-hover": "#E2E8F0",
      "--border": "#D9E0EA", "--fg-primary": "#0F172A", "--fg-secondary": "#334155", "--fg-muted": "#64748B",
      "--accent": "#2563EB", "--accent-hover": "#1D4ED8", "--card-sel-bg": "#E8F0FE"
    }
  }
};

const CLICK_LABELS = { left: "Clique esquerdo", right: "Clique direito", double: "Duplo clique", middle: "Clique do meio" };
const LONG_MODE_LABELS = { start_and_end: "Verifica início e fim", ignore_verification: "Sem verificação", start_only: "Verifica início" };
const WAIT_LABELS = { wait_until_appear: "Espera aparecer", skip_after_timeout: "Pula se não aparecer", stop_after_timeout: "Para se não aparecer" };

let appState = {
  version: "0.00",
  theme: "dark_modern",
  hotkeys: { record: "F8", play: "F9", stop: "ESC" },
  isRecording: false,
  isProcessing: false,
  isPlaying: false,
  steps: [],
  selectedIndex: null,
  runningIndex: null,
  currentTab: 0
};

/* ==================== PONTE COM O PYTHON ==================== */
function apiCall(method, ...args) {
  const api = window.pywebview && window.pywebview.api;
  if (api && typeof api[method] === 'function') {
    try { return api[method](...args); } catch (e) { console.error(method, e); }
  }
}

/* ==================== NAVEGAÇÃO ==================== */
const TAB_COUNT = 7;

function switchTab(idx) {
  if (idx !== 1) stopComboCapture();
  appState.currentTab = idx;
  document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', Number(b.dataset.tab) === idx));
  document.querySelectorAll('.page').forEach((p) => p.classList.toggle('active', p.id === `tabPane${idx}`));
  try { localStorage.setItem('macro.tab', String(idx)); } catch (e) {}
  if (idx === 5) loadFailures();
  if (window.crSetActive) window.crSetActive(idx === 6);
}

/* ==================== TOASTS ==================== */
// action (opcional): { label: 'Desfazer', fn: () => ... } — mostra um botão no aviso
function showToast(message, kind = 'info', ms, action) {
  const box = $('toasts');
  if (!box || !message) return;
  const el = document.createElement('div');
  el.className = 'toast ' + (kind || '') + (action ? ' has-action' : '');
  const msg = document.createElement('span');
  msg.className = 'toast-msg';
  msg.textContent = message;
  el.appendChild(msg);
  if (action && action.label) {
    const b = document.createElement('button');
    b.className = 'toast-act';
    b.textContent = action.label;
    b.addEventListener('click', () => { el.remove(); try { action.fn && action.fn(); } catch (e) { console.error(e); } });
    el.appendChild(b);
  }
  box.appendChild(el);
  while (box.children.length > 4) box.firstChild.remove();
  const dur = ms || Math.min(9000, 2600 + String(message).length * 30 + (action ? 3000 : 0));
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 260); }, dur);
}
window.showToast = showToast;

/* ==================== TEMAS ==================== */
function applyThemeVars(themeKey) {
  const t = THEMES[themeKey] || THEMES.dark_modern;
  appState.theme = THEMES[themeKey] ? themeKey : 'dark_modern';
  const root = document.documentElement;
  for (const [k, v] of Object.entries(t.vars)) root.style.setProperty(k, v);
  renderThemeCards();
}

function setTheme(themeKey) {
  applyThemeVars(themeKey);
  apiCall('set_theme', themeKey);
}

function renderThemeCards() {
  const grid = $('themeGrid');
  if (!grid) return;
  grid.innerHTML = Object.entries(THEMES).map(([key, info]) => {
    const v = info.vars;
    return `
      <div class="theme-card${appState.theme === key ? ' active' : ''}" data-theme="${key}">
        <div class="theme-prev" style="background:${v['--bg-main']}">
          <div class="tp-side" style="background:${v['--bg-panel']}">
            <i style="background:${v['--accent']};opacity:1"></i><i style="background:${v['--fg-muted']}"></i><i style="background:${v['--fg-muted']}"></i>
          </div>
          <div class="tp-main">
            <i style="background:${v['--bg-panel']};border:1px solid ${v['--border']}"></i>
            <i style="background:${v['--bg-panel']};border:1px solid ${v['--accent']}"></i>
            <i style="background:${v['--bg-panel']};border:1px solid ${v['--border']}"></i>
          </div>
        </div>
        <div class="theme-name"><span>${info.label}</span>${icon('i-check')}</div>
      </div>`;
  }).join('');
  grid.querySelectorAll('.theme-card').forEach((c) => c.addEventListener('click', () => setTheme(c.dataset.theme)));
}

/* ==================== ATALHOS ==================== */
function populateHotkeySelects() {
  const map = { selHkRecord: 'record', selHkPlay: 'play', selHkStop: 'stop' };
  for (const [id, key] of Object.entries(map)) {
    const sel = $(id);
    if (!sel) continue;
    const current = appState.hotkeys[key];
    const list = HOTKEY_OPTIONS.includes(current) ? HOTKEY_OPTIONS : [current, ...HOTKEY_OPTIONS];
    sel.innerHTML = list.map((k) => `<option value="${escapeHtml(k)}"${k === current ? ' selected' : ''}>${escapeHtml(k)}</option>`).join('');
  }
}

function onSelectHotkey(target, keyName) { apiCall('set_hotkey', target, keyName); }

function startHotkeyCapture(target) {
  const ids = { record: 'btnCapRecord', play: 'btnCapPlay', stop: 'btnCapStop' };
  for (const [t, id] of Object.entries(ids)) {
    const b = $(id);
    b.classList.toggle('capturing', t === target);
    b.textContent = t === target ? 'Aperte uma tecla…' : 'Capturar';
  }
  apiCall('start_hotkey_capture', target);
}

/* ==================== ESTADO COMPLETO ==================== */
window.receiveFullState = function (state) {
  const prevSelected = appState.selectedIndex;
  appState = { ...appState, ...state };
  if (!appState.isPlaying) appState.runningIndex = null;
  if ((appState.isPlaying || appState.isRecording) && dialogAboutSteps) closeDialogModal();
  applyThemeVars(appState.theme);

  const hk = appState.hotkeys;
  const ver = `v${appState.version}`;
  $('brandVersion').textContent = ver;
  $('updTitle').textContent = ver;
  $('kbdRec').textContent = hk.record;
  $('kbdPlay').textContent = hk.play;
  $('kbdStop').textContent = hk.stop;
  $('legRec').textContent = hk.record;
  $('legPlay').textContent = hk.play;
  $('legStop').textContent = hk.stop;
  $('crRunKey').textContent = hk.play;

  renderControls();
  renderLicense();
  populateHotkeySelects();
  ['btnCapRecord', 'btnCapPlay', 'btnCapStop'].forEach((id) => {
    const b = $(id); b.textContent = 'Capturar'; b.classList.remove('capturing');
  });

  if (state.settings) renderSettings(state.settings);

  renderStepsList();
  renderInspector(prevSelected !== appState.selectedIndex);
  renderRunStrip();
  renderUndo();
  renderSchedule();
  renderFailBadge();
};

function renderUndo() {
  const u = appState.undo || {};
  const b = $('btnUndo');
  b.disabled = !u.available;
  b.title = u.available ? `${u.label} (Ctrl+Z)` : 'Nada para desfazer (Ctrl+Z)';
}

function renderControls() {
  const hk = appState.hotkeys;
  const btnRec = $('btnRecord');
  const btnPlay = $('btnPlay');
  btnRec.classList.remove('active', 'processing');
  if (appState.isProcessing) {
    $('lblRecBtn').textContent = 'Processando…';
    btnRec.classList.add('processing');
    $('icoRec').setAttribute('href', '#i-clock');
  } else if (appState.isRecording) {
    $('lblRecBtn').textContent = 'Finalizar';
    btnRec.classList.add('active');
    $('icoRec').setAttribute('href', '#i-stoprec');
  } else {
    $('lblRecBtn').textContent = 'Gravar';
    $('icoRec').setAttribute('href', '#i-rec');
  }

  const rehearsing = !!(appState.isPlaying && appState.isRehearsal);
  const playing = !!(appState.isPlaying && !appState.isRehearsal);
  btnPlay.classList.toggle('active', playing);
  $('lblPlayBtn').textContent = playing ? 'Pausar' : 'Repetir';
  $('icoPlay').setAttribute('href', playing ? '#i-pause' : '#i-play');
  btnPlay.disabled = !!(appState.isRecording || appState.isProcessing || rehearsing);
  btnPlay.title = (appState.steps || []).length ? '' : 'Grave pelo menos um passo antes de repetir';
  $('btnStop').disabled = !(appState.isPlaying || appState.isRecording);

  const btnReh = $('btnRehearse');
  btnReh.classList.toggle('active', rehearsing);
  $('lblRehearseBtn').textContent = rehearsing ? 'Parar ensaio' : 'Ensaiar';
  btnReh.disabled = !!(appState.isRecording || appState.isProcessing || playing);

  if (!appState.isPlaying && !appState.isRecording && !appState.isProcessing) {
    $('lblGlobalSub').textContent = `${hk.record} gravar · ${hk.play} repetir · ${hk.stop} parar`;
  } else if (appState.isRecording) {
    $('lblGlobalSub').textContent = `Aperte ${hk.record} para finalizar`;
  } else if (rehearsing) {
    $('lblGlobalSub').textContent = `Só mostra, não clica · ${hk.stop} para parar`;
  } else if (appState.isPlaying) {
    $('lblGlobalSub').textContent = `Aperte ${hk.stop} para parar`;
  }
}

function renderLicense() {
  const lic = appState.license || {};
  const isLic = !!lic.isLicensed;
  const chip = $('btnLicenseTop');
  chip.classList.toggle('ok', isLic);
  chip.classList.toggle('bad', !isLic);
  const client = (lic.client && lic.client !== 'Vitalícia') ? ` · ${lic.client}` : '';
  $('licChipText').textContent = isLic ? `Licença vitalícia${client}` : 'Ativar licença';
  chip.title = isLic ? 'Licença ativa' : 'Programa não ativado. Clique para ativar.';

  const st = $('menuLicStatus');
  st.textContent = isLic ? `Ativa — vitalícia${client}` : 'Não ativada';
  st.className = 'lic-status ' + (isLic ? 'ok' : 'bad');
  $('licHwidShort').textContent = lic.hwid ? `ID da máquina: ${lic.hwid}` : '';
  if (lic.hwid) $('licMachineHwid').value = lic.hwid;

  if (!isLic && !$('licenseModal').classList.contains('open')) openLicenseModal(true);
}

function renderSettings(s) {
  setSegValue('selSpeedMode', s.speed_mode || 'turbo');
  $('selDefaultLongClickMode').value = s.default_long_click_mode || 'start_and_end';
  $('chkInfiniteLoop').checked = !!s.infinite_loop;
  $('inpRepeatCount').value = s.repeat_count || 10;
  $('inpLoopInterval').value = s.loop_interval || 0.3;
  $('inpTemplateW').value = s.template_w || 96;
  $('inpTemplateH').value = s.template_h || 56;
  $('chkMinimizeOnRecord').checked = !!s.minimize_on_record;
  $('chkRecordKeyboard').checked = s.record_keyboard !== false;
  $('chkFailurePhotos').checked = s.failure_photos !== false;
  updateRepeatFieldState();
}

function updateRepeatFieldState() {
  const inf = $('chkInfiniteLoop').checked;
  $('inpRepeatCount').disabled = inf;
  $('repeatCountField').style.opacity = inf ? .45 : 1;
}

/* ==================== STATUS GLOBAL ==================== */
window.updateGlobalStatus = function (text, color, cycleText) {
  if (text !== null && text !== undefined) {
    $('lblGlobalState').textContent = text;
    $('statusDot').style.setProperty('--c', color || 'var(--accent)');
    const busy = /GRAV|REPRODUZ|ENSAI|PROCESS|Consultando|Pressione/i.test(text);
    $('statusPill').classList.toggle('busy', busy);

    if (appState.isRecording) {
      const m = /(\d+)\s*passo/i.exec(text);
      $('lblCycleCount').textContent = m ? `${m[1]} capturado(s)` : '';
    }
  }
  if (cycleText) $('lblCycleCount').textContent = cycleText;
};

/* ==================== FAIXA DE EXECUÇÃO ==================== */
function renderRunStrip() {
  const strip = $('runStrip');
  const recording = appState.isRecording || appState.isProcessing;
  strip.classList.toggle('show', !!(appState.isPlaying || recording));
  strip.classList.toggle('rec', !!recording);
  strip.classList.toggle('rehearse', !!(appState.isPlaying && appState.isRehearsal));
  document.getElementById('app').classList.toggle('is-playing', !!appState.isPlaying);
  if (appState.isRecording) {
    $('runBadge').textContent = 'GRAVANDO';
    const kb = (appState.settings || {}).record_keyboard !== false;
    $('runText').textContent = kb
      ? `Clique nos botões e digite o que precisar no outro programa. Aperte ${appState.hotkeys.record} para finalizar.`
      : `Clique nos botões que deseja automatizar. Aperte ${appState.hotkeys.record} para finalizar.`;
  } else if (appState.isProcessing) {
    $('runBadge').textContent = 'PROCESSANDO';
    $('runText').textContent = 'Analisando as imagens dos cliques gravados…';
    $('lblCycleCount').textContent = '';
  } else if (appState.isPlaying) {
    $('runBadge').textContent = appState.isRehearsal ? 'ENSAIO · SEM CLICAR' : 'REPETINDO';
    if (appState.runningIndex === null) {
      $('runText').textContent = 'Iniciando…';
      $('runFill').style.width = '0%';
    }
  }
}

window.setRunningStep = function (idx, total, cycle, maxCycles) {
  appState.runningIndex = idx;
  const s = (appState.steps || [])[idx];
  const name = s ? s.name : '';
  $('runText').textContent = `Passo ${idx + 1} de ${total}${name ? ' · ' + name : ''}`;
  $('lblCycleCount').textContent = appState.isRehearsal
    ? 'Verde: clicaria · Amarelo: ainda não está na tela'
    : (maxCycles ? `Ciclo ${cycle} de ${maxCycles}` : `Ciclo ${cycle} · ∞`);
  $('runFill').style.width = `${Math.round((idx / Math.max(1, total)) * 100)}%`;

  document.querySelectorAll('.step-card.running').forEach((c) => c.classList.remove('running'));
  if (idx === 0) document.querySelectorAll('.step-card.done-ok').forEach((c) => c.classList.remove('done-ok'));
  const card = document.querySelector(`.step-card[data-idx="${idx}"]`);
  if (card) {
    card.classList.add('running');
    if (appState.currentTab === 0) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
};

/* ==================== STATUS AO VIVO DE UM PASSO ==================== */
function classifyStatus(text, okState) {
  if (okState === true) return 'ok';
  if (okState === false) return 'fail';
  if (okState === null && text) return 'wait';
  const t = String(text || '');
  if (/^(Clicado|Seleção|Clique Longo|Ajustes salvos|Letras detectadas|Digitado|Apertado|Ensaio: (clicaria|digitaria|apertaria))/i.test(t)) return 'ok';
  if (/^Ensaio: o botão não está/i.test(t)) return 'wait';
  if (/^(Pulado|Parado|Falhou|Atalho não reconhecido)|não (encontr|confirm)/i.test(t)) return 'fail';
  return '';
}

window.updateStepLiveStatus = function (idx, statusText, okState, liveScoresText, liveB64) {
  const step = (appState.steps || [])[idx];
  if (step) {
    step.last_status = statusText;
    if (liveB64) step.last_live_b64 = liveB64;
  }
  const cls = classifyStatus(statusText, okState);
  const st = $(`stepStatus_${idx}`);
  if (st) {
    st.className = 'step-status ' + cls;
    st.lastElementChild.textContent = statusText;
  }
  if (okState === true && appState.isPlaying) {
    const card = document.querySelector(`.step-card[data-idx="${idx}"]`);
    if (card) { card.classList.remove('running'); card.classList.add('done-ok'); }
    const total = (appState.steps || []).length;
    $('runFill').style.width = `${Math.round(((idx + 1) / Math.max(1, total)) * 100)}%`;
  }

  if (appState.selectedIndex === idx) {
    setVerifBanner(statusText, cls);
    if (liveScoresText) setMeters(liveScoresText, step);
    if (liveB64) {
      const pv = $('prevLive');
      pv.innerHTML = `<img src="data:image/png;base64,${safeB64(liveB64)}" />`;
      pv.classList.remove('flash'); void pv.offsetWidth; pv.classList.add('flash');
    }
  }
};

function setVerifBanner(text, cls) {
  ['lblVerifBanner', 'lblKeyBanner'].forEach((id) => {
    const b = $(id);
    if (!b) return;
    b.textContent = text || 'Pronto';
    b.className = 'verif ' + (cls || '');
  });
}

function setMeters(scoresText, step) {
  const pick = (re) => { const m = re.exec(scoresText || ''); return m ? parseFloat(m[1]) : null; };
  const vals = {
    mVis: pick(/Vis[ãa]o:\s*([\d.]+)/i),
    mLet: pick(/Contorno\/Letras:\s*([\d.]+)/i),
    mCol: pick(/Cor:\s*([\d.]+)/i)
  };
  const need = step ? Number(step.min_confidence) || 74 : 74;
  for (const [id, v] of Object.entries(vals)) {
    const fill = $(id), lbl = $(id + 'V');
    if (v === null || isNaN(v)) { fill.style.width = '0%'; lbl.textContent = '--'; continue; }
    fill.style.width = `${Math.max(0, Math.min(100, v))}%`;
    fill.style.background = v >= need ? 'var(--success)' : (v >= need * 0.7 ? 'var(--warn)' : 'var(--danger)');
    lbl.textContent = `${Math.round(v)}%`;
  }
}

/* ==================== LISTA DE PASSOS ==================== */
let lastListHtml = '';
let lastListCount = -1;

function stepTypeIcon(step) {
  if (step.kind === 'keys') return step.key_mode === 'text' ? 'i-text' : 'i-key';
  if (step.is_long_click) {
    const dist = Math.hypot((step.end_x || step.x) - step.x, (step.end_y || step.y) - step.y);
    return dist >= 12 ? 'i-drag' : 'i-hold';
  }
  return 'i-cursor';
}

function shortText(t, n = 38) {
  const s = String(t || '').replace(/\s+/g, ' ').trim();
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

function buildStepActions(step, idx) {
  const last = idx === (appState.steps.length - 1);
  const photo = step.last_fail_id
    ? `<button class="icon-btn photo" data-act="photo" data-photo="${escapeHtml(step.last_fail_id)}" title="Ver a foto da última falha deste passo">${icon('i-camera')}</button>`
    : '';
  return `
      <div class="step-actions">
        ${photo}
        <button class="icon-btn" data-act="up" title="Mover para cima"${idx === 0 ? ' disabled' : ''}>${icon('i-up')}</button>
        <button class="icon-btn" data-act="down" title="Mover para baixo"${last ? ' disabled' : ''}>${icon('i-down')}</button>
        <button class="icon-btn" data-act="edit" title="Editar passo">${icon('i-edit')}</button>
        <button class="icon-btn danger" data-act="del" title="Excluir passo (dá para desfazer)">${icon('i-trash')}</button>
      </div>`;
}

function buildKeyStepCard(step, idx) {
  const isSel = idx === appState.selectedIndex;
  const isRun = idx === appState.runningIndex;
  const isText = step.key_mode === 'text';
  const thumbLabel = isText ? 'Aa' : (step.key_display || '—');
  const chips = [`<span class="chip accent">${isText ? 'Digitar texto' : 'Tecla / atalho'}</span>`];
  if (isText) {
    chips.push(`<span class="chip text" title="${escapeHtml(step.key_text)}">${escapeHtml(shortText(step.key_text) || '(vazio)')}</span>`);
  } else {
    chips.push(`<span class="chip kbd">${escapeHtml(step.key_display || 'sem tecla')}</span>`);
    if ((step.key_repeat || 1) > 1) chips.push(`<span class="chip">×${step.key_repeat}</span>`);
  }
  if (step.delay_locked) chips.push(`<span class="chip" title="Espera fixa antes do passo">espera ${Number(step.delay_before).toFixed(2).replace(/\.?0+$/, '')}s</span>`);
  const cls = classifyStatus(step.last_status);
  return `
    <div class="step-card${isSel ? ' selected' : ''}${isRun ? ' running' : ''}" data-idx="${idx}" style="animation-delay:${Math.min(idx, 12) * 18}ms">
      <div class="step-num">${idx + 1}</div>
      <div class="step-thumb keys"><div class="key-thumb">${icon(isText ? 'i-text' : 'i-key')}<span>${escapeHtml(thumbLabel)}</span></div></div>
      <div class="step-body">
        <div class="step-head"><span class="step-type">${icon(stepTypeIcon(step))}</span><span class="step-title">${escapeHtml(step.name)}</span></div>
        <div class="chips">${chips.join('')}</div>
        <div class="step-status ${cls}" id="stepStatus_${idx}"><span class="sdot"></span><span>${escapeHtml(step.last_status || 'Pronto')}</span></div>
      </div>
      ${buildStepActions(step, idx)}
    </div>`;
}

function buildStepCard(step, idx) {
  if (step.kind === 'keys') return buildKeyStepCard(step, idx);
  const isSel = idx === appState.selectedIndex;
  const isRun = idx === appState.runningIndex;
  const tw = Math.max(1, step.template_w), th = Math.max(1, step.template_h);
  const dotLeft = Math.round((step.click_offset_x / tw) * 100);
  const dotTop = Math.round((step.click_offset_y / th) * 100);
  const thumb = step.template_b64
    ? `<img src="data:image/png;base64,${safeB64(step.template_b64)}" alt="" /><span class="click-dot" style="left:${dotLeft}%;top:${dotTop}%"></span>`
    : '';

  const chips = [];
  if (step.is_long_click) {
    const dist = Math.hypot((step.end_x || step.x) - step.x, (step.end_y || step.y) - step.y);
    const dur = Number(step.hold_duration || 0).toFixed(2);
    chips.push(`<span class="chip accent">${dist >= 12 ? 'Arrastar' : 'Segurar'} ${dur}s</span>`);
    chips.push(`<span class="chip mono">${step.x}, ${step.y}${dist >= 12 ? ` → ${step.end_x}, ${step.end_y}` : ''}</span>`);
    chips.push(`<span class="chip">${LONG_MODE_LABELS[step.long_click_mode] || LONG_MODE_LABELS.start_and_end}</span>`);
  } else {
    chips.push(`<span class="chip accent">${CLICK_LABELS[step.button] || escapeHtml(step.button)}</span>`);
    chips.push(`<span class="chip mono">${step.x}, ${step.y}</span>`);
    if (step.button_text) chips.push(`<span class="chip">"${escapeHtml(step.button_text)}"</span>`);
  }
  chips.push(`<span class="chip" title="Precisão mínima">${Math.round(step.min_confidence)}%</span>`);
  chips.push(`<span class="chip mono" title="Cor do clique"><i style="background:${safeColor(step.pixel_hex)}"></i>${escapeHtml(step.pixel_hex)}</span>`);
  if (step.wait_mode && step.wait_mode !== 'wait_until_appear') chips.push(`<span class="chip">${WAIT_LABELS[step.wait_mode]}</span>`);

  const cls = classifyStatus(step.last_status);
  return `
    <div class="step-card${isSel ? ' selected' : ''}${isRun ? ' running' : ''}" data-idx="${idx}" style="animation-delay:${Math.min(idx, 12) * 18}ms">
      <div class="step-num">${idx + 1}</div>
      <div class="step-thumb">${thumb}</div>
      <div class="step-body">
        <div class="step-head"><span class="step-type">${icon(stepTypeIcon(step))}</span><span class="step-title">${escapeHtml(step.name)}</span></div>
        <div class="chips">${chips.join('')}</div>
        <div class="step-status ${cls}" id="stepStatus_${idx}"><span class="sdot"></span><span>${escapeHtml(step.last_status || 'Pronto')}</span></div>
      </div>
      ${buildStepActions(step, idx)}
    </div>`;
}

function renderStepsList() {
  const container = $('stepsListContainer');
  const steps = appState.steps || [];
  const n = steps.length;
  $('lblStepCount').textContent = n === 1 ? '1 passo' : `${n} passos`;
  $('navStepCount').textContent = n;

  let html;
  if (n === 0) {
    const hk = appState.hotkeys;
    html = `
      <div class="empty">
        <div class="empty-ico">${icon('i-target')}</div>
        <h3>Nenhum passo gravado ainda</h3>
        <p>O programa grava seus cliques e repete tudo sozinho, conferindo se cada botão apareceu na tela antes de clicar.</p>
        <div class="howto">
          <div><span class="n">1</span><p>Aperte <kbd>${escapeHtml(hk.record)}</kbd> e faça os cliques (e o que digitar) no outro programa</p></div>
          <div><span class="n">2</span><p>Aperte <kbd>${escapeHtml(hk.record)}</kbd> de novo para finalizar</p></div>
          <div><span class="n">3</span><p>Aperte <kbd>${escapeHtml(hk.play)}</kbd> para repetir automaticamente</p></div>
        </div>
        <button class="btn btn-primary" onclick="apiCall('toggle_recording')">${icon('i-rec')}Começar a gravar</button>
      </div>`;
  } else {
    html = steps.map(buildStepCard).join('');
  }
  if (html !== lastListHtml) {
    if (n !== lastListCount) {
      container.classList.add('anim');
      clearTimeout(renderStepsList._t);
      renderStepsList._t = setTimeout(() => container.classList.remove('anim'), 700);
      lastListCount = n;
    }
    const scroll = container.parentElement.scrollTop;
    container.innerHTML = html;
    container.parentElement.scrollTop = scroll;
    lastListHtml = html;
  }
}

function onStepsListClick(ev) {
  const card = ev.target.closest('.step-card');
  if (!card) return;
  const idx = Number(card.dataset.idx);
  const actBtn = ev.target.closest('[data-act]');
  if (actBtn) {
    ev.stopPropagation();
    const act = actBtn.dataset.act;
    if (act === 'up') apiCall('move_step', -1, idx);
    else if (act === 'down') apiCall('move_step', 1, idx);
    else if (act === 'edit') selectStepCard(idx, true);
    else if (act === 'del') confirmDeleteStep(idx);
    else if (act === 'photo') openPhotoViewer(actBtn.dataset.photo);
    return;
  }
  selectStepCard(idx, false);
}

function selectStepCard(idx, openEditor) {
  const changed = appState.selectedIndex !== idx;
  appState.selectedIndex = idx;
  apiCall('select_step', idx);
  document.querySelectorAll('.step-card').forEach((c) => c.classList.toggle('selected', Number(c.dataset.idx) === idx));
  lastListHtml = '';  // força atualização na próxima renderização completa
  renderInspector(changed);
  if (openEditor) switchTab(1);
}

function selectRelative(delta) {
  const n = (appState.steps || []).length;
  if (!n) return;
  const cur = appState.selectedIndex ?? -1;
  const next = Math.max(0, Math.min(n - 1, cur + delta));
  if (next !== cur) selectStepCard(next, false);
}

/* ==================== EDITOR DE PASSO ==================== */
const INSPECTOR_FIELDS = [
  'inpStepName', 'inpStepText', 'chkReplayPath', 'chkUseLetters', 'chkIsLongClick', 'selLongClickMode',
  'inpHoldDuration', 'inpEndX', 'inpEndY', 'selStepButton', 'inpStepDelay', 'inpStepConf', 'rngStepConf',
  'inpStepColorTol', 'rngStepColorTol', 'selSearchMode', 'selWaitMode', 'inpStepTimeout', 'chkSkipKeys',
  'chkDelayLocked', 'selAfterPrev', 'selKeyMode', 'inpKeyText', 'inpKeyCombo', 'inpKeyRepeat'
];

function setField(id, value) {
  const el = $(id);
  if (!el || el === document.activeElement) return;  // não sobrescreve o que o usuário está digitando
  if (el.type === 'checkbox') el.checked = !!value; else el.value = value;
  if (el.type === 'range') paintRange(el);
}

function paintRange(el) {
  const min = Number(el.min) || 0, max = Number(el.max) || 100;
  const p = ((Number(el.value) - min) / Math.max(1, max - min)) * 100;
  el.style.setProperty('--p', `${Math.max(0, Math.min(100, p))}%`);
}

function renderInspector(selectionChanged) {
  const steps = appState.steps || [];
  const idx = appState.selectedIndex;
  const has = idx !== null && idx !== undefined && idx >= 0 && idx < steps.length;
  $('editorEmpty').classList.toggle('hidden', has);
  $('editorBody').classList.toggle('hidden', !has);
  if (!has) {
    $('edTitle').textContent = 'Editar passo';
    $('edSub').textContent = 'Selecione um passo na lista';
    return;
  }

  const s = steps[idx];
  const isKeys = s.kind === 'keys';
  $('editorBody').classList.toggle('is-keys', isKeys);
  if (selectionChanged) stopComboCapture();
  $('edTitle').textContent = `Passo ${idx + 1} — ${s.name || ''}`;
  const typeTxt = isKeys
    ? (s.key_mode === 'text' ? 'Teclado · digitar texto' : 'Teclado · tecla ou atalho')
    : (s.is_long_click ? 'Clique longo / arrastar' : (CLICK_LABELS[s.button] || s.button));
  $('edSub').textContent = `${typeTxt} · ${idx + 1} de ${steps.length}`;

  if (isKeys) {
    if (selectionChanged && document.activeElement && $('editorBody').contains(document.activeElement)) {
      document.activeElement.blur();
    }
    setVerifBanner(s.last_status || 'Pronto', classifyStatus(s.last_status));
    setField('inpStepName', s.name || '');
    setField('inpStepDelay', s.delay_before ?? 0.3);
    setField('chkDelayLocked', !!s.delay_locked);
    setSegValue('selKeyMode', s.key_mode || 'combo');
    setField('inpKeyText', s.key_text || '');
    setField('inpKeyCombo', s.key_display || s.key_combo || '');
    setField('inpKeyRepeat', s.key_repeat || 1);
    markQuickKey(s.key_combo || '');
    updateInspectorVisibility();
    return;
  }

  const img = (b64, fallback) => (b64 ? `<img src="data:image/png;base64,${safeB64(b64)}" alt="" />` : fallback);
  $('prevContext').innerHTML = img(s.context_b64, 'Sem imagem');
  $('prevTemplate').innerHTML = img(s.template_b64, 'Sem imagem');
  $('prevLetters').innerHTML = img(s.letters_map_b64, 'Sem imagem');
  $('prevLive').innerHTML = img(s.last_live_b64 || (s.is_long_click ? s.end_template_b64 : ''), 'Teste para ver');

  $('swatchExact').style.background = safeColor(s.pixel_hex);
  $('lblExactColor').textContent = `Cor do clique ${s.pixel_hex}`;
  $('swatchPatch').style.background = safeColor(s.patch_hex);
  $('lblPatchColor').textContent = `Cor do botão ${s.patch_hex}`;
  setVerifBanner(s.last_status || 'Pronto', classifyStatus(s.last_status));
  if (selectionChanged) setMeters('', s);

  const moved = s.is_long_click && ((s.end_x && s.end_x !== s.x) || (s.end_y && s.end_y !== s.y));
  $('lblStepCoords').textContent = moved ? `${s.x}, ${s.y} → ${s.end_x}, ${s.end_y}` : `X ${s.x} · Y ${s.y}`;

  if (selectionChanged && document.activeElement && $('editorBody').contains(document.activeElement)) {
    document.activeElement.blur();
  }
  setField('inpStepName', s.name || '');
  setField('inpStepText', s.button_text || '');
  setField('chkReplayPath', s.replay_mouse_path);
  setField('chkUseLetters', s.use_letters_mode);
  setField('chkIsLongClick', s.is_long_click);
  setField('selLongClickMode', s.long_click_mode || 'start_and_end');
  setField('inpHoldDuration', s.hold_duration ?? 0);
  setField('inpEndX', s.end_x ?? s.x);
  setField('inpEndY', s.end_y ?? s.y);
  setField('selStepButton', s.button || 'left');
  setField('inpStepDelay', s.delay_before ?? 0.25);
  setField('chkDelayLocked', !!s.delay_locked);
  setSegValue('selAfterPrev', s.after_prev_click || 'auto');
  setField('inpStepConf', Math.round(s.min_confidence ?? 74));
  setField('rngStepConf', Math.round(s.min_confidence ?? 74));
  setField('inpStepColorTol', Math.round(s.color_tolerance ?? 45));
  setField('rngStepColorTol', Math.round(s.color_tolerance ?? 45));
  setSegValue('selSearchMode', s.search_mode || 'region');
  setSegValue('selWaitMode', s.wait_mode || 'wait_until_appear');
  setField('inpStepTimeout', s.timeout_seconds ?? 15);
  setField('chkSkipKeys', s.skip_keys_after_skip !== false);
  updateInspectorVisibility();
}

function updateInspectorVisibility() {
  $('longClickPanel').classList.toggle('show', $('chkIsLongClick').checked);
  $('timeoutField').style.display = $('selWaitMode').value === 'wait_until_appear' ? 'none' : '';
  $('skipKeysField').style.display = $('selWaitMode').value === 'skip_after_timeout' ? '' : 'none';
  $('editorBody').dataset.keymode = $('selKeyMode').value || 'combo';
}

/* ---------- Passos de teclado ---------- */
const COMBO_DISPLAY = {
  CTRL: 'Ctrl', ALT: 'Alt', SHIFT: 'Shift', WIN: 'Win', ENTER: 'Enter', TAB: 'Tab', ESC: 'Esc', SPACE: 'Espaço',
  BACKSPACE: 'Backspace', DELETE: 'Delete', INSERT: 'Insert', HOME: 'Home', END: 'End', PAGE_UP: 'Page Up',
  PAGE_DOWN: 'Page Down', UP: '↑', DOWN: '↓', LEFT: '←', RIGHT: '→', CAPS_LOCK: 'Caps Lock', NUM_LOCK: 'Num Lock',
  SCROLL_LOCK: 'Scroll Lock', PAUSE: 'Pause', PRINT_SCREEN: 'Print Screen', MENU: 'Menu',
  MULTIPLY: 'Num Vezes', ADD: 'Num Mais', SUBTRACT: 'Num Menos', DECIMAL: 'Num Vírgula', DIVIDE: 'Num Barra'
};
const CODE_TO_KEY = {
  Enter: 'ENTER', NumpadEnter: 'ENTER', Tab: 'TAB', Escape: 'ESC', Space: 'SPACE', Backspace: 'BACKSPACE',
  Delete: 'DELETE', Insert: 'INSERT', Home: 'HOME', End: 'END', PageUp: 'PAGE_UP', PageDown: 'PAGE_DOWN',
  ArrowUp: 'UP', ArrowDown: 'DOWN', ArrowLeft: 'LEFT', ArrowRight: 'RIGHT', CapsLock: 'CAPS_LOCK',
  PrintScreen: 'PRINT_SCREEN', ContextMenu: 'MENU', Pause: 'PAUSE', ScrollLock: 'SCROLL_LOCK', NumLock: 'NUM_LOCK',
  NumpadAdd: 'ADD', NumpadSubtract: 'SUBTRACT', NumpadMultiply: 'MULTIPLY', NumpadDivide: 'DIVIDE', NumpadDecimal: 'DECIMAL'
};

function comboDisplay(canon) {
  if (!canon) return '';
  if (canon === '+') return '+';
  let parts = canon.split('+');
  if (canon.endsWith('++')) parts = canon.slice(0, -2).split('+').concat(['+']);
  return parts.filter(Boolean).map((p) => COMBO_DISPLAY[p] || (p.startsWith('NUMPAD') ? `Num ${p.slice(6)}` : p)).join('+');
}

function keyFromEvent(ev) {
  const c = ev.code || '';
  let m;
  if ((m = /^Key([A-Z])$/.exec(c))) return m[1];
  if ((m = /^Digit(\d)$/.exec(c))) return m[1];
  if ((m = /^Numpad(\d)$/.exec(c))) return `NUMPAD${m[1]}`;
  if (/^F\d{1,2}$/.test(c)) return c;
  if (CODE_TO_KEY[c]) return CODE_TO_KEY[c];
  if (ev.key && ev.key.length === 1 && ev.key !== '+') return ev.key.toUpperCase();
  return null;
}

let capturingCombo = false;
function toggleComboCapture() {
  if (capturingCombo) { stopComboCapture(); return; }
  capturingCombo = true;
  const b = $('btnCaptureCombo');
  b.classList.add('capturing');
  b.querySelector('span').textContent = 'Aperte o atalho…';
  apiCall('set_ui_key_capture', true);
}

function stopComboCapture() {
  if (!capturingCombo) return;
  capturingCombo = false;
  const b = $('btnCaptureCombo');
  b.classList.remove('capturing');
  b.querySelector('span').textContent = 'Gravar atalho';
  apiCall('set_ui_key_capture', false);
}

function onComboCaptureKey(ev) {
  if (!capturingCombo) return;
  ev.preventDefault();
  ev.stopImmediatePropagation();
  if (['Control', 'Shift', 'Alt', 'Meta', 'AltGraph', 'OS'].includes(ev.key)) return;  // espera a tecla principal
  const main = keyFromEvent(ev);
  if (!main) return;
  const mods = [];
  if (ev.ctrlKey) mods.push('CTRL');
  if (ev.altKey) mods.push('ALT');
  if (ev.shiftKey) mods.push('SHIFT');
  if (ev.metaKey) mods.push('WIN');
  setComboValue(mods.concat([main]).join('+'));
  stopComboCapture();
}

function setComboValue(canon) {
  const inp = $('inpKeyCombo');
  inp.value = comboDisplay(canon);
  markQuickKey(canon);
  inp.dispatchEvent(new Event('change', { bubbles: true }));
}

function markQuickKey(canon) {
  document.querySelectorAll('#quickKeys button').forEach((b) => b.classList.toggle('active', b.dataset.combo === canon));
}

function testKeyStep() {
  clearTimeout(saveTimer);
  stopComboCapture();
  setVerifBanner('Clique no programa onde quer digitar — começa em 3…', 'wait');
  apiCall('test_key_step', collectInspectorPayload());
}

function num(id, fallback, parse = parseFloat) {
  const v = parse($(id).value, 10);
  return Number.isFinite(v) ? v : fallback;
}

function collectInspectorPayload() {
  return {
    index: appState.selectedIndex,
    name: $('inpStepName').value,
    button_text: $('inpStepText').value,
    replay_mouse_path: $('chkReplayPath').checked,
    use_letters_mode: $('chkUseLetters').checked,
    is_long_click: $('chkIsLongClick').checked,
    long_click_mode: $('selLongClickMode').value,
    hold_duration: num('inpHoldDuration', 0),
    end_x: num('inpEndX', 0, parseInt),
    end_y: num('inpEndY', 0, parseInt),
    button: $('selStepButton').value,
    delay_before: num('inpStepDelay', 0.25),
    delay_locked: $('chkDelayLocked').checked,
    after_prev_click: $('selAfterPrev').value,
    min_confidence: num('inpStepConf', 74),
    color_tolerance: num('inpStepColorTol', 45),
    search_mode: $('selSearchMode').value,
    wait_mode: $('selWaitMode').value,
    timeout_seconds: num('inpStepTimeout', 15),
    skip_keys_after_skip: $('chkSkipKeys').checked,
    key_mode: $('selKeyMode').value,
    key_text: $('inpKeyText').value,
    key_combo: $('inpKeyCombo').value,
    key_repeat: num('inpKeyRepeat', 1, parseInt)
  };
}

let saveTimer = null;
let hintTimer = null;
function scheduleInspectorSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(applyStepInspector, 300);
}

function applyStepInspector() {
  clearTimeout(saveTimer);
  if (appState.selectedIndex === null || appState.selectedIndex === undefined) return;
  apiCall('save_step_inspector', collectInspectorPayload());
  const hint = $('saveHint');
  hint.classList.add('show');
  clearTimeout(hintTimer);
  hintTimer = setTimeout(() => hint.classList.remove('show'), 1600);
}

function saveAndTestStep(clickIfFound) {
  clearTimeout(saveTimer);
  setVerifBanner('Testando… o mouse vai se mover até o botão', 'wait');
  apiCall('test_selected_step', collectInspectorPayload(), clickIfFound);
}

/* ==================== CONTROLES SEGMENTADOS ==================== */
function setSegValue(selectId, value) {
  const sel = $(selectId);
  if (sel) sel.value = value;
  document.querySelectorAll(`[data-target="${selectId}"] button`).forEach((b) => b.classList.toggle('active', b.dataset.value === value));
}

function initSegmented() {
  document.querySelectorAll('.segmented[data-target], .radio-cards[data-target]').forEach((group) => {
    group.addEventListener('click', (ev) => {
      const b = ev.target.closest('button[data-value]');
      if (!b) return;
      setSegValue(group.dataset.target, b.dataset.value);
      $(group.dataset.target).dispatchEvent(new Event('change', { bubbles: true }));
    });
  });
}

/* ==================== CONFIGURAÇÕES GLOBAIS ==================== */
function syncGlobalSettings() {
  updateRepeatFieldState();
  apiCall('update_global_settings', {
    speed_mode: $('selSpeedMode').value,
    default_long_click_mode: $('selDefaultLongClickMode').value,
    infinite_loop: $('chkInfiniteLoop').checked,
    repeat_count: num('inpRepeatCount', 10, parseInt),
    loop_interval: num('inpLoopInterval', 0.3),
    template_w: num('inpTemplateW', 96, parseInt),
    template_h: num('inpTemplateH', 56, parseInt),
    minimize_on_record: $('chkMinimizeOnRecord').checked,
    record_keyboard: $('chkRecordKeyboard').checked,
    failure_photos: $('chkFailurePhotos').checked
  });
  showToast('Configuração salva', 'ok', 1400);
}

/* ==================== DIÁLOGOS ==================== */
let dialogOnConfirm = null;
let dialogChoices = [];
let dialogAboutSteps = false; // pergunta sobre os passos: perde o sentido se começar a gravar/repetir

window.showLinearDialog = function (title, message) {
  $('dlgTitle').textContent = title;
  $('dlgMessage').textContent = message;
  $('dlgActions').innerHTML = `<button class="btn btn-primary" onclick="closeDialogModal()">OK</button>`;
  dialogOnConfirm = null;
  dialogAboutSteps = false;
  $('dialogModal').classList.add('open');
  setTimeout(() => $('dlgActions').querySelector('button')?.focus(), 50);
};

function confirmDialog(title, message, okLabel, onConfirm) {
  $('dlgTitle').textContent = title;
  $('dlgMessage').textContent = message;
  $('dlgActions').innerHTML = `
    <button class="btn" onclick="closeDialogModal()">Cancelar</button>
    <button class="btn btn-danger" onclick="runDialogConfirm()">${escapeHtml(okLabel)}</button>`;
  dialogOnConfirm = onConfirm;
  dialogAboutSteps = false;
  $('dialogModal').classList.add('open');
}

// Pergunta com várias respostas: [{ label, cls, fn }]. A última é a principal.
function choiceDialog(title, message, choices) {
  closeDialogModal();
  $('dlgTitle').textContent = title;
  $('dlgMessage').textContent = message;
  $('dlgActions').innerHTML = choices.map((c, i) =>
    `<button class="btn ${c.cls || ''}" onclick="runDialogChoice(${i})">${escapeHtml(c.label)}</button>`).join('');
  dialogChoices = choices;
  dialogAboutSteps = true;
  $('dialogModal').classList.add('open');
}

function runDialogChoice(i) {
  const fn = (dialogChoices[i] || {}).fn;
  closeDialogModal();
  if (fn) fn();
}

function runDialogConfirm() {
  const fn = dialogOnConfirm;
  closeDialogModal();
  if (fn) fn();
}

function closeDialogModal() {
  dialogOnConfirm = null;
  dialogChoices = [];
  dialogAboutSteps = false;
  $('dialogModal').classList.remove('open');
}

const UNDO_ACTION = { label: 'Desfazer', fn: () => apiCall('undo') };

window.showUndoToast = (message) => showToast(message, 'ok', 0, UNDO_ACTION);

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// Depois de gravar com passos já na lista: juntar ou ficar só com os novos?
window.askKeepOldSteps = function (oldCount, newCount) {
  choiceDialog(
    'Juntar com os passos que já existiam?',
    `A lista já tinha ${plural(oldCount, 'passo', 'passos')}. ${newCount === 1 ? 'O passo novo foi colocado' : `Os ${newCount} passos novos foram colocados`} no final.`,
    [
      { label: 'Ficar só com os novos', fn: () => apiCall('keep_only_new_steps') },
      { label: 'Manter todos', cls: 'btn-primary' }
    ]);
};

// Abrir troca a lista inteira: avisa se o que está nela ainda não foi salvo em arquivo
async function openRecording() {
  let unsaved = false;
  try { unsaved = await apiCall('has_unsaved_steps'); } catch (e) { console.error(e); }
  if (!unsaved) { apiCall('load_recording'); return; }
  const n = (appState.steps || []).length;
  choiceDialog(
    'Salvar a gravação atual antes?',
    `${n === 1 ? 'O passo que está na lista ainda não foi salvo' : `Os ${n} passos que estão na lista ainda não foram salvos`} em arquivo. Abrir outra gravação vai colocar os passos dela no lugar.`,
    [
      { label: 'Cancelar' },
      { label: 'Abrir sem salvar', fn: () => apiCall('load_recording') },
      { label: 'Salvar antes', cls: 'btn-primary', fn: () => apiCall('save_then_load_recording') }
    ]);
}

function confirmClearSteps() {
  const n = (appState.steps || []).length;
  if (!n) { showToast('A lista já está vazia'); return; }
  confirmDialog('Limpar todos os passos?', `Os ${n} passo(s) gravados serão apagados. Se mudar de ideia, use Desfazer (Ctrl+Z) logo em seguida.`, 'Apagar tudo',
    () => { apiCall('clear_steps_confirmed'); showToast(`${n} passo(s) apagados`, 'warn', 0, UNDO_ACTION); });
}

// Excluir não pede confirmação: o aviso traz o botão Desfazer (e Ctrl+Z também desfaz)
function confirmDeleteStep(idx) {
  const s = (appState.steps || [])[idx];
  if (!s) return;
  if (appState.isPlaying) { showToast('Pare a repetição antes de excluir passos.', 'warn'); return; }
  apiCall('delete_step', idx);
  showToast(`Passo ${idx + 1} excluído`, 'warn', 0, UNDO_ACTION);
}

function addKeyStep() {
  const after = appState.selectedIndex;
  const p = apiCall('add_key_step', (after === null || after === undefined) ? null : after);
  if (p && p.then) {
    p.then((pos) => {
      if (typeof pos === 'number') { appState.selectedIndex = pos; switchTab(1); }
    });
  }
}

/* ==================== ATUALIZAÇÃO ==================== */
window.openUpdateModalUI = function (localVer, remoteVer, changelog, autoStart) {
  const btn = $('btnUpdateTop');
  btn.dataset.hasUpdate = '1';
  btn.classList.remove('btn-primary');
  btn.classList.add('has-update');
  btn.innerHTML = `${icon('i-cloud')}Atualizar para v${escapeHtml(remoteVer)}`;
  $('navUpdateDot').classList.add('show');

  $('updModalTitle').textContent = `Nova versão disponível: v${remoteVer}`;
  $('updModalSub').textContent = `Você usa a v${localVer}`;
  $('updModalNotes').textContent = changelog || 'Melhorias de estabilidade, velocidade e precisão.';
  $('updModalStatus').textContent = autoStart ? 'Iniciando download automático…' : 'Pronto para atualizar.';
  $('updModalStatus').style.color = '';
  $('updModalBar').style.width = '0%';
  $('btnUpdConfirm').disabled = false;
  $('btnUpdConfirm').textContent = `Atualizar para v${remoteVer}`;
  $('updateModal').classList.add('open');
  if (autoStart) setTimeout(() => apiCall('start_update_download'), 250);
};

window.updateDownloadProgressUI = function (pct, msg, isError) {
  const st = $('updModalStatus');
  st.textContent = msg;
  st.style.color = isError ? 'var(--danger)' : '';
  $('updModalBar').style.width = `${Math.max(0, Math.min(100, pct))}%`;
  $('btnUpdConfirm').disabled = !isError;
  if (isError) $('btnUpdConfirm').textContent = 'Tentar novamente';
};

function closeUpdateModal() { $('updateModal').classList.remove('open'); }

/* ==================== LICENÇA ==================== */
function openLicenseModal(forced = false) {
  const lic = appState.license || {};
  const isLic = !!lic.isLicensed;
  $('licMachineHwid').value = lic.hwid || 'Coletando ID…';
  const msg = $('licFeedbackMsg');
  msg.textContent = '';
  msg.style.color = '';
  $('btnLicClose').style.display = (forced && !isLic) ? 'none' : '';

  const keyInput = $('licKeyInput');
  if (isLic) {
    $('licModalTitle').textContent = 'Licença vitalícia ativa';
    $('licModalSub').textContent = 'Este computador está liberado para usar todas as funções.';
    keyInput.value = 'Acesso vitalício liberado.';
    keyInput.disabled = true;
    $('btnLicActivate').style.display = 'none';
  } else {
    $('licModalTitle').textContent = 'Ativação de licença';
    $('licModalSub').textContent = 'Para usar o MacroAutomação neste computador, ative sua licença.';
    keyInput.value = '';
    keyInput.disabled = false;
    $('btnLicActivate').style.display = '';
  }
  $('licenseModal').classList.add('open');
}

function closeLicenseModal() {
  if (!(appState.license || {}).isLicensed) return;
  $('licenseModal').classList.remove('open');
}

function copyHwidToClipboard() {
  const input = $('licMachineHwid');
  if (!input.value) return;
  const btn = $('btnCopyHwid');
  const done = () => { btn.textContent = 'Copiado!'; setTimeout(() => { btn.textContent = 'Copiar ID'; }, 1800); };
  navigator.clipboard.writeText(input.value).then(done).catch(() => {
    input.select(); document.execCommand('copy'); done();
  });
}

function submitActivation() {
  const key = $('licKeyInput').value.trim();
  const msg = $('licFeedbackMsg');
  if (!key) {
    msg.textContent = 'Cole a chave de licença no campo acima.';
    msg.style.color = 'var(--danger)';
    return;
  }
  msg.textContent = 'Validando assinatura digital…';
  msg.style.color = 'var(--accent)';
  const p = apiCall('activate_license', key);
  if (!p || !p.then) return;
  p.then((res) => {
    if (res && res.success) {
      msg.textContent = res.message;
      msg.style.color = 'var(--success)';
      setTimeout(() => $('licenseModal').classList.remove('open'), 1400);
    } else {
      msg.textContent = (res && res.message) || 'Chave inválida para esta máquina.';
      msg.style.color = 'var(--danger)';
    }
  }).catch((err) => {
    msg.textContent = 'Erro ao processar ativação: ' + err;
    msg.style.color = 'var(--danger)';
  });
}

window.openLicenseModal = openLicenseModal;

/* ==================== AGENDAMENTO ==================== */
function fmtCountdown(ms) {
  const min = Math.max(0, Math.round(ms / 60000));
  if (min < 1) return 'em menos de 1 min';
  if (min < 60) return `daqui a ${min} min`;
  const h = Math.floor(min / 60), m = min % 60;
  return `daqui a ${h} h${m ? ` ${String(m).padStart(2, '0')} min` : ''}`;
}

function renderSchedule() {
  const sc = appState.schedule || {};
  const on = !!(sc.enabled && sc.next_ts);
  const chip = $('schedChip');
  chip.hidden = !on;
  $('navSchedDot').classList.toggle('show', on);
  $('btnSchedCancel').hidden = !on;
  $('btnSchedSet').querySelector('span').textContent = on ? 'Atualizar' : 'Agendar';
  if (sc.time && document.activeElement !== $('inpSchedTime')) $('inpSchedTime').value = sc.time;
  if (document.activeElement !== $('chkSchedDaily')) $('chkSchedDaily').checked = !!sc.daily;
  const st = $('schedStatus');
  st.classList.toggle('on', on);
  if (on) {
    const left = fmtCountdown(sc.next_ts - Date.now());
    chip.querySelector('span').textContent = sc.time;
    chip.title = `Repetição agendada para ${sc.next_label}${sc.daily ? ' (todos os dias)' : ''} — ${left}`;
    st.textContent = `Agendado para ${sc.next_label} (${left})${sc.daily ? ' · repete todos os dias' : ''}.`;
  } else {
    st.textContent = 'Nenhum agendamento.';
  }
}

function applySchedule() {
  const time = String($('inpSchedTime').value || '').slice(0, 5);
  if (!/^\d{2}:\d{2}$/.test(time)) { showToast('Escolha um horário (ex.: 08:30).', 'err'); return; }
  const p = apiCall('set_schedule', { time, daily: $('chkSchedDaily').checked });
  if (p && p.then) p.then((res) => { if (res && !res.ok) showToast(res.message, 'err'); });
}

/* ==================== FOTOS DAS FALHAS ==================== */
let failures = null;          // lista carregada (com miniaturas) ou null
let photoCurrent = null;

function failSeenTs() {
  try { return Number(localStorage.getItem('macro.failSeen')) || 0; } catch (e) { return 0; }
}

function markFailuresSeen() {
  const newest = Math.max(0, ...((appState.failureTimes || []).map(Number)), ...((failures || []).map((f) => Number(f.time))));
  try { localStorage.setItem('macro.failSeen', String(newest)); } catch (e) {}
  renderFailBadge();
}

function renderFailBadge() {
  const seen = failSeenTs();
  const times = (failures ? failures.map((f) => Number(f.time)) : (appState.failureTimes || []).map(Number));
  const unseen = appState.currentTab === 5 ? 0 : times.filter((t) => t > seen).length;
  const b = $('navFailCount');
  b.hidden = unseen === 0;
  b.textContent = unseen > 99 ? '99+' : String(unseen);
}

function fmtWhen(ts) {
  const d = new Date(ts * 1000);
  const today = new Date();
  const hm = d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  if (d.toDateString() === today.toDateString()) return `hoje ${hm}`;
  const y = new Date(today); y.setDate(today.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return `ontem ${hm}`;
  return `${d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })} ${hm}`;
}

const FAIL_KIND = { skipped: 'Pulado', stopped: 'Parou', slow: 'Demorando' };

function renderFailures() {
  const grid = $('failGrid');
  const list = failures || [];
  if (!list.length) {
    grid.innerHTML = `
      <div class="empty fail-empty">
        <div class="empty-ico">${icon('i-camera')}</div>
        <h3>Nenhuma falha registrada</h3>
        <p>Quando um passo for pulado, a repetição parar ou um botão demorar mais de 30 segundos para aparecer, a foto da tela aparece aqui.</p>
      </div>`;
    return;
  }
  const seen = failSeenTs();
  grid.innerHTML = list.map((f) => `
    <div class="fail-card${Number(f.time) > seen ? ' new' : ''}" data-id="${escapeHtml(f.id)}">
      <div class="fail-thumb">${f.thumb_b64 ? `<img src="data:image/jpeg;base64,${safeB64(f.thumb_b64)}" alt="" />` : ''}</div>
      <div class="fail-body">
        <div class="fail-top"><span class="fail-kind ${f.kind === 'slow' ? 'slow' : ''}">${FAIL_KIND[f.kind] || escapeHtml(f.kind_label || f.kind)}</span><span class="fail-time">${fmtWhen(f.time)}</span></div>
        <div class="fail-step">Passo ${Number(f.step_index) + 1} · ${escapeHtml(f.step_name || '')}</div>
        <div class="fail-reason">${escapeHtml(f.reason || '')}</div>
      </div>
    </div>`).join('');
}

function loadFailures() {
  const p = apiCall('get_failures');
  if (!p || !p.then) { failures = failures || []; renderFailures(); return; }
  p.then((list) => {
    failures = Array.isArray(list) ? list : [];
    renderFailures();
    markFailuresSeen();
  });
}

window.onFailureCaptured = function (entry) {
  if (!entry) return;
  appState.failureTimes = [entry.time].concat(appState.failureTimes || []);
  if (failures) failures.unshift(entry);
  const step = (appState.steps || [])[entry.step_index];
  if (step) step.last_fail_id = entry.id;
  if (appState.currentTab === 5) { renderFailures(); markFailuresSeen(); }
  else renderFailBadge();
  lastListHtml = '';
  renderStepsList();
  const label = FAIL_KIND[entry.kind] || 'Falha';
  showToast(`${label} no passo ${Number(entry.step_index) + 1} — foto salva em Falhas`, entry.kind === 'slow' ? 'warn' : 'err', 0,
    { label: 'Ver foto', fn: () => openPhotoViewer(entry.id) });
};

function openPhotoViewer(id) {
  if (!id) return;
  const meta = (failures || []).find((f) => f.id === id) || null;
  photoCurrent = meta || { id };
  $('photoTitle').textContent = meta ? `${FAIL_KIND[meta.kind] || 'Falha'} — Passo ${Number(meta.step_index) + 1}` : 'Foto da falha';
  $('photoSub').textContent = meta ? `${meta.step_name || ''} · ${fmtWhen(meta.time)}` : '';
  $('photoReason').textContent = meta ? (meta.reason || '') : '';
  $('photoReason').style.display = meta && meta.reason ? '' : 'none';
  $('photoFrame').innerHTML = 'Carregando…';
  $('photoModal').classList.add('open');
  const p = apiCall('get_failure_image', id);
  if (p && p.then) {
    p.then((b64) => {
      $('photoFrame').innerHTML = b64 ? `<img src="data:image/jpeg;base64,${safeB64(b64)}" alt="Foto da tela" />` : 'A foto não foi encontrada (pode ter sido apagada).';
    });
  }
  if (!meta && !failures) {
    // Ainda não carregou a lista: completa os detalhes quando chegar
    const q = apiCall('get_failures');
    if (q && q.then) q.then((list) => {
      failures = Array.isArray(list) ? list : [];
      const m = failures.find((f) => f.id === id);
      if (m && photoCurrent && photoCurrent.id === id) {
        photoCurrent = m;
        $('photoTitle').textContent = `${FAIL_KIND[m.kind] || 'Falha'} — Passo ${Number(m.step_index) + 1}`;
        $('photoSub').textContent = `${m.step_name || ''} · ${fmtWhen(m.time)}`;
        $('photoReason').textContent = m.reason || '';
        $('photoReason').style.display = m.reason ? '' : 'none';
      }
    });
  }
}

function closePhotoModal() { $('photoModal').classList.remove('open'); }

function goToPhotoStep() {
  const m = photoCurrent;
  closePhotoModal();
  if (!m || m.step_index === undefined) return;
  const idx = Number(m.step_index);
  if (idx >= 0 && idx < (appState.steps || []).length) selectStepCard(idx, true);
  else showToast('Esse passo não existe mais na lista.', 'warn');
}

function confirmClearFailures() {
  const n = (failures || appState.failureTimes || []).length;
  if (!n) { showToast('Não há fotos para apagar'); return; }
  confirmDialog('Apagar as fotos das falhas?', `As ${n} foto(s) serão apagadas do computador.`, 'Apagar fotos', () => {
    apiCall('clear_failures');
    failures = [];
    appState.failureTimes = [];
    renderFailures();
    renderFailBadge();
    showToast('Fotos apagadas', 'warn');
  });
}

/* ==================== INICIALIZAÇÃO ==================== */
function initEvents() {
  $('stepsListContainer').addEventListener('click', onStepsListClick);
  $('stepsListContainer').addEventListener('dblclick', (ev) => {
    const card = ev.target.closest('.step-card');
    if (card && !ev.target.closest('[data-act]')) selectStepCard(Number(card.dataset.idx), true);
  });

  // Editor: salva automaticamente ao alterar qualquer campo
  const editor = $('editorBody');
  editor.addEventListener('change', (ev) => {
    if (['chkIsLongClick', 'selWaitMode', 'selKeyMode'].includes(ev.target.id)) updateInspectorVisibility();
    // Mudou a espera à mão: passa a valer em qualquer velocidade
    if (ev.target.id === 'inpStepDelay') $('chkDelayLocked').checked = true;
    if (INSPECTOR_FIELDS.includes(ev.target.id)) scheduleInspectorSave();
  });
  editor.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') { ev.target.blur(); }
  });

  // Sliders sincronizados com o campo numérico
  [['rngStepConf', 'inpStepConf'], ['rngStepColorTol', 'inpStepColorTol']].forEach(([r, n]) => {
    $(r).addEventListener('input', () => { $(n).value = $(r).value; paintRange($(r)); });
    $(n).addEventListener('input', () => { $(r).value = $(n).value; paintRange($(r)); });
  });

  // Configurações globais
  ['selSpeedMode', 'selDefaultLongClickMode', 'chkInfiniteLoop', 'inpRepeatCount', 'inpLoopInterval',
   'inpTemplateW', 'inpTemplateH', 'chkMinimizeOnRecord', 'chkRecordKeyboard', 'chkFailurePhotos']
    .forEach((id) => $(id).addEventListener('change', syncGlobalSettings));

  initSegmented();

  // Passos de teclado: atalhos rápidos e captura do atalho (antes de qualquer outro atalho da tela)
  $('quickKeys').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-combo]');
    if (b) setComboValue(b.dataset.combo);
  });
  document.addEventListener('keydown', onComboCaptureKey, true);

  // Fotos das falhas
  $('failGrid').addEventListener('click', (ev) => {
    const card = ev.target.closest('.fail-card');
    if (card) openPhotoViewer(card.dataset.id);
  });
  $('photoModal').addEventListener('mousedown', (ev) => { if (ev.target.id === 'photoModal') closePhotoModal(); });

  // Contagem regressiva do agendamento
  setInterval(renderSchedule, 20000);

  // Teclado: setas navegam entre passos, Enter abre o editor, Esc fecha diálogos, Ctrl+Z desfaz
  document.addEventListener('keydown', (ev) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '');
    if (ev.key === 'Escape') {
      if ($('dialogModal').classList.contains('open')) closeDialogModal();
      else if ($('photoModal').classList.contains('open')) closePhotoModal();
      else if ($('updateModal').classList.contains('open')) closeUpdateModal();
      else if ($('licenseModal').classList.contains('open')) closeLicenseModal();
      return;
    }
    if (typing || document.querySelector('.modal-backdrop.open')) return;
    if (appState.currentTab === 6) return;  // o Criador tem os próprios atalhos (creator.js)
    if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && (ev.key === 'z' || ev.key === 'Z')) {
      ev.preventDefault();
      if ((appState.undo || {}).available) apiCall('undo');
      else showToast('Nada para desfazer');
      return;
    }
    if (appState.currentTab === 0 || appState.currentTab === 1) {
      if (ev.key === 'ArrowDown') { ev.preventDefault(); selectRelative(1); scrollSelectedIntoView(); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); selectRelative(-1); scrollSelectedIntoView(); }
      else if (ev.key === 'Enter' && appState.currentTab === 0 && appState.selectedIndex !== null) switchTab(1);
    }
  });

  // Clique fora fecha modais simples
  ['dialogModal', 'updateModal'].forEach((id) => {
    $(id).addEventListener('mousedown', (ev) => { if (ev.target.id === id) $(id).classList.remove('open'); });
  });
}

function scrollSelectedIntoView() {
  const c = document.querySelector('.step-card.selected');
  if (c) c.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

document.addEventListener('DOMContentLoaded', () => {
  initEvents();
  applyThemeVars(appState.theme);
  renderStepsList();
  renderInspector(true);
  let tab = 0;
  try { tab = Number(localStorage.getItem('macro.tab')) || 0; } catch (e) {}
  switchTab(tab >= 0 && tab < TAB_COUNT ? tab : 0);
});

window.addEventListener('pywebviewready', () => apiCall('init_ui'));
