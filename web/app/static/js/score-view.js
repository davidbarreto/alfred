// alphaTab 1.9.0, self-hosted (MPL-2.0; its "alphaTab.net" mark in rendered scores stays visible).
// Shared by the study plan page (score dialog) and the session page (player).
const BASE = '/static/vendor/alphatab/1.9.0/';
let library = null;

function alphaTab() {
  library ??= import(BASE + 'alphaTab.min.mjs');
  return library;
}

function isDark() {
  return document.documentElement.getAttribute('data-theme') === 'dark';
}

// Score colours for the portal theme (alphaTab draws on a canvas/SVG, so CSS variables don't reach it).
function resources() {
  const dark = isDark();
  return {
    mainGlyphColor: dark ? '#e5e7eb' : '#111827',
    secondaryGlyphColor: dark ? '#9ca3af' : '#6b7280',
    staffLineColor: dark ? '#4b5563' : '#9ca3af',
    barSeparatorColor: dark ? '#6b7280' : '#6b7280',
    barNumberColor: dark ? '#9ca3af' : '#6b7280',
    scoreInfoColor: dark ? '#e5e7eb' : '#111827',
  };
}

// A score view in `element`. With `player`, playback uses the bundled SoundFont through alphaTab's audio worker.
export async function createScore(element, { player = false, scrollElement = null } = {}) {
  const lib = await alphaTab();
  const api = new lib.AlphaTabApi(element, {
    core: { fontDirectory: BASE + 'font/', useWorkers: true },
    display: { layoutMode: 'Page', scale: window.innerWidth < 640 ? 0.75 : 0.9, resources: resources() },
    player: {
      playerMode: player ? 'EnabledSynthesizer' : 'Disabled',
      soundFont: BASE + 'soundfont/sonivox.sf3',
      scrollElement: scrollElement || 'html,body',
      enableCursor: player,
      enablePlaybackRangeSelection: player,
    },
  });
  return { api, lib };
}

// Fetch an item's score through the portal: the uploaded file, or alphaTex from its material.
// Returns the format ('gp', 'musicxml', 'alphatex') or null when the item has none.
export async function loadItemScore(view, itemId) {
  const res = await fetch(`/study/items/${itemId}/score`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error('Could not load the score.');
  const format = res.headers.get('X-Score-Format');
  if (format === 'alphatex') view.api.tex(await res.text());
  else view.api.load(new Uint8Array(await res.arrayBuffer()));
  return format;
}

export function renderTex(view, tex) {
  view.api.tex(tex);
}

// Parse alphaTex without rendering it, so an editor can say what is wrong before saving.
export async function texError(tex) {
  const lib = await alphaTab();
  const importer = new lib.importer.AlphaTexImporter();
  importer.initFromString(tex, new lib.Settings());
  try {
    importer.readScore();
    return null;
  } catch (e) {
    for (const bag of ['lexerDiagnostics', 'parserDiagnostics', 'semanticDiagnostics']) {
      const first = e.cause?.[bag] ? [...e.cause[bag]][0] : null;
      if (first) return `line ${first.start.line}, column ${first.start.col}: ${first.message}`;
    }
    return e.message || 'Invalid alphaTex';
  }
}

// The ```alphatex block of a markdown material, and the material with that block replaced (or added, or removed).
const FENCE = /^```[ \t]*alphatex[ \t]*\n([\s\S]*?)^```[ \t]*$/im;

export function alphatexBlock(material) {
  const match = (material || '').match(FENCE);
  return match ? match[1] : '';
}

export function withAlphatexBlock(material, tex) {
  const text = material || '';
  const block = tex.trim() ? '```alphatex\n' + tex.trim() + '\n```' : '';
  if (FENCE.test(text)) return text.replace(FENCE, block).replace(/\n{3,}/g, '\n\n').trim();
  if (!block) return text;
  return text.trim() ? text.trim() + '\n\n' + block : block;
}
