// The practice page (/study/session): a score player or a metronome per item, and one-tap logging.
// Logged value (bpm and % items): the card's tempo field. It follows the metronome's BPM (once started), the score's
// tempo x speed (bpm items, once the score is open) or the speed % (% items with a score), until the user types a
// value of their own; clearing the field hands it back. Source: session.
const { createScore, loadItemScore } = await import('./score-view.js' + new URL(import.meta.url).search);

// ---- metronome (Web Audio, scheduled ahead so clicks stay steady) --------------------------------------------
let audio = null;

class Metronome {
  constructor() { this.bpm = 80; this.timer = null; this.next = 0; this.beat = 0; }

  start(onBeat) {
    audio ??= new AudioContext();
    audio.resume();
    this.next = audio.currentTime + 0.05;
    this.beat = 0;
    this.timer = setInterval(() => this._schedule(onBeat), 25);
  }

  stop() { clearInterval(this.timer); this.timer = null; }

  get running() { return this.timer !== null; }

  _schedule(onBeat) {
    while (this.next < audio.currentTime + 0.1) {
      const osc = audio.createOscillator();
      const gain = audio.createGain();
      osc.frequency.value = this.beat % 4 === 0 ? 1500 : 1000;
      gain.gain.setValueAtTime(0.6, this.next);
      gain.gain.exponentialRampToValueAtTime(0.001, this.next + 0.05);
      osc.connect(gain).connect(audio.destination);
      osc.start(this.next);
      osc.stop(this.next + 0.06);
      onBeat?.(this.beat);
      this.next += 60 / this.bpm;
      this.beat += 1;
    }
  }
}

// ---- per-card state ------------------------------------------------------------------------------------------
const cards = new Map();  // item id -> { el, metronome, used, view }
let active = null;  // the card whose score player is mounted (one at a time: each one runs an audio worker)

function state(el) {
  const id = Number(el.dataset.sessionItem);
  if (!cards.has(id)) cards.set(id, { el, id, metronome: null, used: false, view: null, tempo: null, typed: false });
  return cards.get(id);
}

function speed(card) {
  return Number(card.el.querySelector('[data-speed]')?.value || 100);
}

function unitOf(card) {
  return (card.el.dataset.targetUnit || '').toLowerCase();
}

function suggested(card) {
  const unit = unitOf(card);
  if (card.el.dataset.score) {
    if (unit === '%') return speed(card);
    if (unit === 'bpm' && card.tempo) return Math.round(card.tempo * speed(card) / 100);
    return null;
  }
  if (unit === 'bpm' && card.used) return card.metronome.bpm;
  return null;
}

function valueFor(card) {
  const input = card.el.querySelector('[data-value-input]');
  const value = Number(input?.value);
  return input && input.value !== '' && value > 0 ? value : null;
}

function showValue(card) {
  const input = card.el.querySelector('[data-value-input]');
  if (!input || card.typed) return;
  const value = suggested(card);
  input.value = value === null ? '' : value;
}

function unitLabel(card) {
  return unitOf(card) === '%' ? '%' : ' BPM';
}

// ---- metronome cards -----------------------------------------------------------------------------------------
function setupMetronome(card) {
  const box = card.el.querySelector('[data-metronome]');
  if (!box) return;
  card.metronome = new Metronome();
  const target = Number(card.el.dataset.target);
  if (unitOf(card) === 'bpm' && target > 0) card.metronome.bpm = Math.max(30, Math.round(target * 0.8));
  const label = box.querySelector('[data-bpm-label]');
  const render = () => { label.textContent = `${card.metronome.bpm} BPM`; showValue(card); };
  box.querySelectorAll('[data-bpm-step]').forEach((btn) => btn.addEventListener('click', () => {
    card.metronome.bpm = Math.min(300, Math.max(30, card.metronome.bpm + Number(btn.dataset.bpmStep)));
    render();
  }));
  const toggle = box.querySelector('[data-tick]');
  toggle.addEventListener('click', () => {
    if (card.metronome.running) {
      card.metronome.stop();
    } else {
      for (const other of cards.values()) if (other.metronome?.running) { other.metronome.stop(); setTick(other, false); }
      active?.view?.api.pause();  // one sound source at a time
      card.metronome.start();
      card.used = true;
    }
    setTick(card, card.metronome.running);
    render();
  });
  render();
}

function setTick(card, running) {
  const button = card.el.querySelector('[data-tick]');
  if (!button) return;
  button.querySelector('span').textContent = running ? 'Stop' : 'Start';
  button.querySelector('i').className = running ? 'ti ti-player-stop' : 'ti ti-player-play';
}

// ---- score cards ---------------------------------------------------------------------------------------------
function setOpenLabel(card, open) {
  card.el.querySelector('[data-open-score] span').textContent = open ? 'Close score' : 'Open score';
}

function unmount(card) {
  setOpenLabel(card, false);
  card.view?.api.destroy();
  card.view = null;
  const box = card.el.querySelector('[data-score-view]');
  box.innerHTML = '';
  box.classList.add('hidden');
  card.el.querySelector('[data-play]').classList.add('hidden');
  card.el.querySelector('[data-player-hint]').classList.add('hidden');
}

async function mount(card) {
  if (active && active !== card) unmount(active);
  for (const other of cards.values()) if (other.metronome?.running) { other.metronome.stop(); setTick(other, false); }
  active = card;
  setOpenLabel(card, true);
  const box = card.el.querySelector('[data-score-view]');
  box.classList.remove('hidden');
  const play = card.el.querySelector('[data-play]');
  play.classList.remove('hidden');
  play.disabled = true;
  card.el.querySelector('[data-player-hint]').classList.remove('hidden');
  try {
    card.view = await createScore(box, { player: true });
    const { api } = card.view;
    api.scoreLoaded.on((score) => { card.tempo = score.tempo; showValue(card); });
    api.playerReady.on(() => { play.disabled = false; applyControls(card); });
    api.playbackRangeChanged.on((e) => {  // a dragged passage loops by default; clearing it unticks Loop
      card.el.querySelector('[data-loop]').checked = Boolean(e.playbackRange);
      applyControls(card);
    });
    api.playerStateChanged.on((e) => {
      play.querySelector('span').textContent = e.state === 1 ? 'Pause' : 'Play';
      play.querySelector('i').className = e.state === 1 ? 'ti ti-player-pause' : 'ti ti-player-play';
    });
    await loadItemScore(card.view, card.id);
  } catch (e) {
    card.el.querySelector('[data-error]').textContent = e.message;
  }
}

function applyControls(card) {
  const api = card.view?.api;
  if (!api) return;
  api.playbackSpeed = speed(card) / 100;
  api.isLooping = card.el.querySelector('[data-loop]').checked;
  api.metronomeVolume = card.el.querySelector('[data-click]').checked ? 1 : 0;
  api.countInVolume = card.el.querySelector('[data-count-in]').checked ? 1 : 0;
}

function setupPlayer(card) {
  const box = card.el.querySelector('[data-player]');
  if (!box) return;
  box.querySelector('[data-open-score]').addEventListener('click', () => (card.view ? unmount(card) : mount(card)));
  box.querySelector('[data-play]').addEventListener('click', () => card.view?.api.playPause());
  const slider = box.querySelector('[data-speed]');
  slider.addEventListener('input', () => {
    box.querySelector('[data-speed-label]').textContent = `${slider.value}%`;
    applyControls(card);
    showValue(card);
  });
  box.querySelectorAll('[data-loop], [data-click], [data-count-in]').forEach((el) => el.addEventListener('change', () => applyControls(card)));
  showValue(card);
}

// ---- logging -------------------------------------------------------------------------------------------------
async function post(url, body) {
  const res = await fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Could not save it.');
  return data;
}

function finish(card, text) {
  card.metronome?.stop();
  setTick(card, false);
  if (card.view) { card.view.api.stop(); }
  card.el.classList.add('opacity-50');
  card.el.querySelectorAll('[data-log], [data-skip], [data-value-input]').forEach((b) => { b.disabled = true; });
  card.el.querySelector('[data-done-label]').textContent = text;
}

function setupLogging(card) {
  const input = card.el.querySelector('[data-value-input]');
  input?.addEventListener('input', () => {
    card.typed = input.value !== '';
    if (!card.typed) showValue(card);
  });
  card.el.querySelectorAll('[data-log]').forEach((button) => button.addEventListener('click', async () => {
    const body = { rating: Number(button.dataset.log), source: 'session' };
    const value = valueFor(card);
    if (value !== null) body.value = value;
    try {
      await post(`/study/items/${card.id}/log`, body);
      finish(card, value === null ? 'Logged' : `Logged at ${value}${unitLabel(card)}`);
    } catch (e) {
      card.el.querySelector('[data-error]').textContent = e.message;
    }
  }));
  card.el.querySelector('[data-skip]').addEventListener('click', async () => {
    try {
      await post(`/study/items/${card.id}/skip`);
      finish(card, 'Skipped until tomorrow');
    } catch (e) {
      card.el.querySelector('[data-error]').textContent = e.message;
    }
  });
}

document.querySelectorAll('[data-session-item]').forEach((el) => {
  const card = state(el);
  setupMetronome(card);
  setupPlayer(card);
  setupLogging(card);
});
