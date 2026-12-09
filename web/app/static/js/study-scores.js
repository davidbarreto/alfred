// The score dialog of the study plan page: view an item's score, edit its alphaTex with a live preview, upload or
// remove a score file. Item data comes from the page (#study-items-data).
// Imported with this file's ?v= cache key, so a deploy never pairs a new page script with a stale helper.
const { alphatexBlock, createScore, loadItemScore, renderTex, texError, withAlphatexBlock } =
  await import('./score-view.js' + new URL(import.meta.url).search);

const items = JSON.parse(document.getElementById('study-items-data')?.textContent || '{}');
const dialog = document.getElementById('score-dialog');
let view = null;
let current = null;
let timer = null;

function error(message) {
  dialog.querySelector('.form-error').textContent = message || '';
}

async function ensureView() {
  view ??= await createScore(dialog.querySelector('[data-score-view]'));
  return view;
}

async function preview(tex) {
  const problem = await texError(tex);
  error(problem ? `alphaTex: ${problem}` : '');
  if (!problem) renderTex(await ensureView(), tex);
}

async function openScore(itemId) {
  current = items[itemId];
  error('');
  dialog.querySelector('[data-title]').textContent = current.description;
  const editor = dialog.querySelector('textarea[name=alphatex]');
  editor.value = alphatexBlock(current.material);
  dialog.querySelector('[data-file-state]').textContent = current.score === 'file' ? 'A file is uploaded (it wins over the notation).' : 'No file.';
  dialog.querySelector('[data-remove-file]').classList.toggle('hidden', current.score !== 'file');
  dialog.querySelector('input[type=file]').value = '';
  dialog.showModal();
  try {
    const format = await loadItemScore(await ensureView(), itemId);
    dialog.querySelector('[data-empty]').classList.toggle('hidden', format !== null);
  } catch (e) {
    error(e.message);
  }
}

async function send(url, options, fallback) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || fallback);
  return data;
}

async function saveNotation() {
  const tex = dialog.querySelector('textarea[name=alphatex]').value;
  if (tex.trim()) {
    const problem = await texError(tex);
    if (problem) return error(`alphaTex: ${problem}`);
  }
  try {
    await send(`/study/items/${current.id}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ material: withAlphatexBlock(current.material, tex) || null }),
    }, 'Could not save the notation.');
    location.reload();
  } catch (e) {
    error(e.message);
  }
}

async function uploadFile() {
  const input = dialog.querySelector('input[type=file]');
  if (!input.files.length) return error('Choose a file first.');
  const body = new FormData();
  body.append('file', input.files[0]);
  try {
    await send(`/study/items/${current.id}/score`, { method: 'PUT', body }, 'Could not upload the score.');
    location.reload();
  } catch (e) {
    error(e.message);
  }
}

async function removeFile() {
  if (!confirm('Remove the uploaded score file?')) return;
  try {
    await send(`/study/items/${current.id}/score`, { method: 'DELETE' }, 'Could not remove the score.');
    location.reload();
  } catch (e) {
    error(e.message);
  }
}

if (dialog) {
  dialog.querySelector('textarea[name=alphatex]').addEventListener('input', (event) => {
    clearTimeout(timer);
    const tex = event.target.value;
    if (tex.trim()) timer = setTimeout(() => preview(tex), 500);
  });
  dialog.querySelector('[data-save-notation]').addEventListener('click', saveNotation);
  dialog.querySelector('[data-upload]').addEventListener('click', uploadFile);
  dialog.querySelector('[data-remove-file]').addEventListener('click', removeFile);
  window.openScore = openScore;
}
