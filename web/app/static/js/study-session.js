// The practice page (/study/session): a score per item (driven from one practice bar pinned to the bottom of the
// screen) or a metronome, and one-tap logging.
// Logged value (bpm and % items): the card's tempo field. It follows the metronome's BPM (once started), the score's
// playback tempo (bpm items, once the score is open) or the speed % (% items with a score), until the user types a
// value of their own; clearing the field hands it back. Source: session.
const { createScore, loadItemScore } = await import('./score-view.js' + new URL(import.meta.url).search);

const MIN_SPEED = 25;
const MAX_SPEED = 200;
const VIEWS = { both: 1, score: 2, tab: 3 };  // alphaTab StaveProfile: ScoreTab, Score, Tab
const VIEW_KEY = 'study.scoreView';
const SYNC_KEY = 'study.syncDelayMs';  // per device: the speaker or headphones decide the latency
const SYNC_MAX = 500;

// ---- audio on phones ----------------------------------------------------------------------------------------
// iOS mutes Web Audio (the score player and the metronome) while the ring/silent switch is on silent, until the page
// counts as a media player: then it plays like a music app. Called from the tap that starts playback.
let unlocked = false;

function silentWav() {
  const samples = 800;  // 0.1 s of silence, 8 kHz mono 8-bit
  const view = new DataView(new ArrayBuffer(44 + samples));
  const text = (offset, value) => [...value].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  text(0, 'RIFF'); view.setUint32(4, 36 + samples, true); text(8, 'WAVEfmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, 8000, true); view.setUint32(28, 8000, true); view.setUint16(32, 1, true); view.setUint16(34, 8, true);
  text(36, 'data'); view.setUint32(40, samples, true);
  for (let i = 0; i < samples; i++) view.setUint8(44 + i, 128);
  return URL.createObjectURL(new Blob([view], { type: 'audio/wav' }));
}

function unlockAudio() {
  if (unlocked) return;
  unlocked = true;
  if (navigator.audioSession) navigator.audioSession.type = 'playback';  // Safari 16.4+
  const element = new Audio(silentWav());  // older iOS: a media element switches the session to playback
  element.setAttribute('playsinline', '');
  element.play().catch(() => {});
}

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
const cards = new Map();  // item id -> card state
const bar = document.getElementById('practice-bar');
let active = null;  // the card whose score is open (one at a time: each one runs an audio worker)

function state(el) {
  const id = Number(el.dataset.sessionItem);
  if (!cards.has(id)) {
    cards.set(id, {
      el, id, metronome: null, used: false, view: null, tempo: null, typed: false,
      speed: unitOf({ el }) === '%' ? 70 : 100, beat: null, loopA: null, loopB: null,
    });
  }
  return cards.get(id);
}

function unitOf(card) {
  return (card.el.dataset.targetUnit || '').toLowerCase();
}

function suggested(card) {
  const unit = unitOf(card);
  if (card.el.dataset.score) {
    if (unit === '%') return card.speed;
    if (unit === 'bpm' && card.tempo) return Math.round(card.tempo * card.speed / 100);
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

function stopMetronomes() {
  for (const other of cards.values()) if (other.metronome?.running) { other.metronome.stop(); setTick(other, false); }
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
      stopMetronomes();
      active?.view?.api.pause();  // one sound source at a time
      unlockAudio();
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

// ---- the practice bar (drives the open score) ----------------------------------------------------------------
function q(selector) {
  return bar.querySelector(selector);
}

function renderTempo() {
  if (!active) return;
  const label = q('[data-tempo-label]');
  label.textContent = active.tempo
    ? `${Math.round(active.tempo * active.speed / 100)} BPM · ${active.speed}%`
    : `${active.speed}%`;
  showValue(active);
}

function setSpeed(card, speed) {
  card.speed = Math.min(MAX_SPEED, Math.max(MIN_SPEED, Math.round(speed)));
  if (card.view) card.view.api.playbackSpeed = card.speed / 100;
  renderTempo();
}

function stepTempo(step) {
  if (!active) return;
  if (!active.tempo) { setSpeed(active, active.speed + step); return; }
  const bpm = Math.round(active.tempo * active.speed / 100) + step;
  setSpeed(active, bpm / active.tempo * 100);
}

function applyControls(card) {
  const api = card?.view?.api;
  if (!api) return;
  api.playbackSpeed = card.speed / 100;
  api.isLooping = q('[data-loop]').checked;
  api.metronomeVolume = q('[data-click]').checked ? 1 : 0;
  api.countInVolume = q('[data-count-in]').checked ? 1 : 0;
}

function setPlayState(playing) {
  const play = q('[data-play]');
  play.querySelector('span').textContent = playing ? 'Pause' : 'Play';
  play.querySelector('i').className = playing ? 'ti ti-player-pause' : 'ti ti-player-play';
}

function preferredView() {
  return localStorage.getItem(VIEW_KEY) in VIEWS ? localStorage.getItem(VIEW_KEY) : 'tab';
}

function applyView(card, view) {
  const api = card?.view?.api;
  if (!api) return;
  api.settings.display.staveProfile = VIEWS[view];
  api.updateSettings();
  api.render();
}

// The stringed tracks first: a file's first track is often vocals or a melody line (rests where the guitar plays).
function fillTracks(card, score) {
  const select = q('[data-track]');
  select.innerHTML = '';
  score.tracks.forEach((track, index) => {
    const option = document.createElement('option');
    option.value = index;
    option.textContent = track.name || `Track ${index + 1}`;
    select.append(option);
  });
  const many = score.tracks.length > 1;
  q('[data-track-box]').classList.toggle('hidden', !many);
  q('[data-solo-box]').classList.toggle('hidden', !many);
  q('[data-solo]').checked = false;
  const first = score.tracks.findIndex((track) => track.staves.some((staff) => staff.isStringed));
  select.value = String(Math.max(0, first));
  if (first > 0) card.view.api.renderTracks([score.tracks[first]]);
}

function selectedTrack(card) {
  return card.view?.api.score?.tracks[Number(q('[data-track]').value)] ?? null;
}

function applySolo(card) {
  const api = card?.view?.api;
  const track = selectedTrack(card);
  if (!api || !track) return;
  api.changeTrackSolo(api.score.tracks, false);
  if (q('[data-solo]').checked) api.changeTrackSolo([track], true);
}

function clearLoop(card) {
  card.loopA = null;
  card.loopB = null;
  const api = card.view?.api;
  if (api) { api.clearPlaybackRangeHighlight(); api.playbackRange = null; }
  q('[data-loop]').checked = false;
  applyControls(card);
  renderLoop(card);
}

function renderLoop(card) {
  q('[data-loop-a]').classList.toggle('btn-active', card.loopA !== null);
  q('[data-loop-b]').classList.toggle('btn-active', card.loopB !== null);
}

function setLoopPoint(which) {
  const card = active;
  if (!card?.view || !card.beat) return;
  card[which] = card.beat;
  if (card.loopA && card.loopB) {
    const { api } = card.view;
    api.highlightPlaybackRange(card.loopA, card.loopB);  // alphaTab swaps them when B comes first
    api.applyPlaybackRangeFromHighlight();
    q('[data-loop]').checked = true;
    applyControls(card);
  }
  renderLoop(card);
}

function setupBar() {
  if (!bar) return;
  q('[data-play]').addEventListener('click', () => { unlockAudio(); stopMetronomes(); active?.view?.api.playPause(); });
  bar.querySelectorAll('[data-tempo-step]').forEach((btn) => btn.addEventListener('click', () => stepTempo(Number(btn.dataset.tempoStep))));
  q('[data-loop-a]').addEventListener('click', () => setLoopPoint('loopA'));
  q('[data-loop-b]').addEventListener('click', () => setLoopPoint('loopB'));
  q('[data-loop-clear]').addEventListener('click', () => active && clearLoop(active));
  bar.querySelectorAll('[data-loop], [data-click], [data-count-in]').forEach((el) => el.addEventListener('change', () => applyControls(active)));
  const view = q('[data-view]');
  view.value = preferredView();
  view.addEventListener('change', () => { localStorage.setItem(VIEW_KEY, view.value); applyView(active, view.value); });
  q('[data-track]').addEventListener('change', () => {
    const track = selectedTrack(active);
    if (track) { active.view.api.renderTracks([track]); applySolo(active); }
  });
  q('[data-solo]').addEventListener('change', () => applySolo(active));
  q('[data-bar-close]').addEventListener('click', () => active && unmount(active));
  bar.querySelectorAll('[data-sync-step]').forEach((btn) => btn.addEventListener('click', () => stepSync(Number(btn.dataset.syncStep))));
  q('[data-sync-auto]').addEventListener('click', () => { localStorage.removeItem(SYNC_KEY); renderSync(); });
  q('[data-bar-more]').addEventListener('click', (e) => {
    const open = q('[data-bar-options]').classList.toggle('hidden') === false;
    e.currentTarget.setAttribute('aria-expanded', String(open));
    e.currentTarget.querySelector('i').className = open ? 'ti ti-chevron-down' : 'ti ti-chevron-up';
  });
}

// ---- cursor sync ---------------------------------------------------------------------------------------------
// alphaTab moves the cursor as samples are handed to the audio system, not as they are heard. Phones (and Bluetooth
// headphones) add 50-300 ms of output latency, so the cursor runs ahead of the sound: its position updates are
// delayed by that latency. Measured from the AudioContext; on touch devices at least 100 ms (Safari under-reports),
// adjustable under More and kept per device.
function autoSyncDelay(card) {
  const context = card?.view?.api.player?.output?.context;
  const measured = Math.round(((context?.outputLatency || 0) + (context?.baseLatency || 0)) * 1000);
  // Safari reports no outputLatency and only a few ms of baseLatency, far below what an iPhone speaker adds.
  return matchMedia('(pointer: coarse)').matches ? Math.max(measured, 100) : measured;
}

function syncDelay(card) {
  const saved = localStorage.getItem(SYNC_KEY);
  return saved === null ? autoSyncDelay(card) : Number(saved);
}

function renderSync() {
  const saved = localStorage.getItem(SYNC_KEY) !== null;
  q('[data-sync-label]').textContent = `${syncDelay(active)} ms${saved ? '' : ' (auto)'}`;
}

function stepSync(step) {
  const value = Math.min(SYNC_MAX, Math.max(0, syncDelay(active) + step));
  localStorage.setItem(SYNC_KEY, String(value));
  renderSync();
}

function installSync(card) {
  const event = card.view.api.player?.output?.samplesPlayed;
  if (!event || card.dropPending) return;
  const trigger = event.trigger.bind(event);
  const pending = new Set();
  event.trigger = (samples) => {
    const delay = syncDelay(card);
    if (delay <= 0) { trigger(samples); return; }
    const id = setTimeout(() => { pending.delete(id); trigger(samples); }, delay);
    pending.add(id);
  };
  card.dropPending = () => { pending.forEach(clearTimeout); pending.clear(); };
}

// ---- score cards ---------------------------------------------------------------------------------------------
function setOpenLabel(card, open) {
  card.el.querySelector('[data-open-score] span').textContent = open ? 'Close score' : 'Open score';
}

function unmount(card) {
  setOpenLabel(card, false);
  card.view?.api.destroy();
  card.dropPending?.();
  card.dropPending = null;
  card.view = null;
  card.beat = null;
  card.loopA = null;
  card.loopB = null;
  const box = card.el.querySelector('[data-score-view]');
  box.innerHTML = '';
  box.classList.add('hidden');
  if (active === card) { active = null; bar.classList.add('hidden'); }
}

async function mount(card) {
  if (active && active !== card) unmount(active);
  stopMetronomes();
  active = card;
  setOpenLabel(card, true);
  const box = card.el.querySelector('[data-score-view]');
  box.classList.remove('hidden');
  q('[data-bar-title]').textContent = card.el.querySelector('.card-body p').textContent.trim();
  q('[data-play]').disabled = true;
  q('[data-loop]').checked = false;
  setPlayState(false);
  renderLoop(card);
  renderTempo();
  bar.classList.remove('hidden');
  try {
    card.view = await createScore(box, { player: true, scrollElement: document.querySelector('main') });
    const { api } = card.view;
    api.settings.display.staveProfile = VIEWS[preferredView()];
    api.updateSettings();
    api.scoreLoaded.on((score) => {
      card.tempo = score.tempo;
      fillTracks(card, score);
      renderTempo();
    });
    api.playerReady.on(() => { q('[data-play]').disabled = false; applyControls(card); installSync(card); renderSync(); });
    api.playerStateChanged.on((e) => {
      if (e.state !== 1) card.dropPending?.();  // paused or stopped: no late cursor moves
      if (active === card) setPlayState(e.state === 1);
    });
    api.playerPositionChanged.on((e) => { if (e.isSeek) card.dropPending?.(); });
    api.playedBeatChanged.on((beat) => { card.beat = beat; });
    api.beatMouseDown.on((beat) => { card.beat = beat; });
    api.playbackRangeChanged.on((e) => {  // a dragged passage loops by default; clearing it unticks Loop
      if (active !== card) return;
      q('[data-loop]').checked = Boolean(e.playbackRange);
      applyControls(card);
    });
    await loadItemScore(card.view, card.id);
  } catch (e) {
    card.el.querySelector('[data-error]').textContent = e.message;
  }
}

function setupPlayer(card) {
  const box = card.el.querySelector('[data-player]');
  if (!box) return;
  box.querySelector('[data-open-score]').addEventListener('click', () => (card.view ? unmount(card) : mount(card)));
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
  if (card.view) card.view.api.stop();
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

// Leaving the page (another tab, the phone's lock screen) pauses everything, so nothing plays when it comes back.
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) return;
  active?.view?.api.pause();
  stopMetronomes();
});

setupBar();
document.querySelectorAll('[data-session-item]').forEach((el) => {
  const card = state(el);
  setupMetronome(card);
  setupPlayer(card);
  setupLogging(card);
});

// An item opened from a plan (?item=) or a /study link (#session-item-<id>): scroll to it and open its score.
const hashId = Number((location.hash.match(/^#session-item-(\d+)$/) || [])[1]);
const focus = document.querySelector('[data-focus]') || (hashId ? document.getElementById(`session-item-${hashId}`) : null);
if (focus) {
  focus.scrollIntoView({ block: 'start' });
  const card = state(focus);
  if (card.el.dataset.score) mount(card);
}
