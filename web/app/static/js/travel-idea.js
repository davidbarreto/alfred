// The trip idea page: edit, status changes, booking, prices and delete (templates/travel_idea.html).
function initIdea() {
  const idea = JSON.parse(document.getElementById('idea-data').textContent);

  async function send(method, url, body) {
    const res = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, data };
  }

  function dialog(id, buttonId, onSubmit) {
    const modal = document.getElementById(id);
    const form = modal.querySelector('form');
    const error = form.querySelector('.form-error');
    document.getElementById(buttonId)?.addEventListener('click', () => { error.textContent = ''; modal.showModal(); });
    form.querySelector('[data-close]').addEventListener('click', () => modal.close());
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      error.textContent = '';
      const message = await onSubmit(new FormData(form));
      if (message) error.textContent = message;
    });
  }

  const text = (form, key) => (form.get(key) || '').trim() || null;
  const number = (form, key) => (form.get(key) === '' || form.get(key) === null ? null : Number(form.get(key)));

  dialog('edit-dialog', 'edit-idea', async (form) => {
    const body = {
      title: text(form, 'title'), cities: form.get('cities') || '', region: text(form, 'region'),
      window_start: text(form, 'window_start'), window_end: text(form, 'window_end'),
      nights_min: number(form, 'nights_min'), nights_max: number(form, 'nights_max'),
      season: text(form, 'season'), year: number(form, 'year'), strategy: form.get('strategy'),
      travelers: text(form, 'travelers'), budget_eur: text(form, 'budget_eur'),
      target_price_eur: text(form, 'target_price_eur'), target_discount_pct: number(form, 'target_discount_pct'),
      estimated_cost_eur: text(form, 'estimated_cost_eur'), estimated_on: text(form, 'estimated_on'),
      estimate_breakdown: text(form, 'estimate_breakdown'), notes: text(form, 'notes'),
      tags: (form.get('tags') || '').split(',').map((t) => t.trim()).filter(Boolean),
      airports: text(form, 'airports'), max_flight_hours: number(form, 'max_flight_hours'),
      direct_only: form.get('direct_only') === '' ? null : form.get('direct_only') === 'true',
      likes: text(form, 'likes'), dislikes: text(form, 'dislikes'), profile_notes: text(form, 'profile_notes'),
    };
    const { ok, data } = await send('PATCH', `/travel/ideas/${idea.id}`, body);
    if (!ok) return data.error || 'Something went wrong.';
    location.reload();
  });

  dialog('price-dialog', 'log-price', async (form) => {
    const body = { source: form.get('source') };
    for (const key of ['flights_eur', 'stay_eur', 'other_eur', 'depart_date', 'return_date', 'observed_on', 'url', 'note']) {
      if (text(form, key)) body[key] = text(form, key);
    }
    const { ok, data } = await send('POST', `/travel/ideas/${idea.id}/prices`, body);
    if (!ok) return data.error || 'Something went wrong.';
    location.reload();
  });

  dialog('book-dialog', 'book-idea', async (form) => {
    const trip = { name: text(form, 'name'), start_date: form.get('start_date'), end_date: form.get('end_date'), tags: idea.tags };
    if (idea.travelers) trip.travelers = idea.travelers;
    const created = await send('POST', '/travel/trips', trip);
    if (!created.ok) return created.data.error || 'Could not create the trip.';
    const booked = await send('POST', `/travel/ideas/${idea.id}/book`, { trip_id: created.data.id });
    if (!booked.ok) return `The trip was created (${created.data.id}) but the idea could not be marked booked: ${booked.data.error || 'try again'}`;
    location.href = `/travel/${created.data.id}`;
  });

  document.querySelectorAll('[data-status]').forEach((button) => button.addEventListener('click', async () => {
    const { ok, data } = await send('PATCH', `/travel/ideas/${idea.id}`, { status: button.dataset.status });
    if (!ok) { alert(data.error || 'Could not change the status.'); return; }
    location.reload();
  }));

  document.getElementById('drop-idea')?.addEventListener('click', async () => {
    const reason = prompt('Why drop it? (optional)');
    if (reason === null) return;
    const { ok, data } = await send('PATCH', `/travel/ideas/${idea.id}`, { status: 'dropped', dropped_reason: reason.trim() || null });
    if (!ok) { alert(data.error || 'Could not drop the idea.'); return; }
    location.reload();
  });

  document.querySelectorAll('.delete-price').forEach((button) => button.addEventListener('click', async () => {
    if (!confirm('Delete this price?')) return;
    const { ok, data } = await send('DELETE', `/travel/ideas/${idea.id}/prices/${button.dataset.id}`);
    if (!ok) { alert(data.error || 'Could not delete the price.'); return; }
    location.reload();
  }));

  document.getElementById('delete-idea')?.addEventListener('click', async () => {
    if (!confirm('Delete this idea with its prices and links?')) return;
    const { ok, data } = await send('DELETE', `/travel/ideas/${idea.id}`);
    if (!ok) { alert(data.error || 'Could not delete the idea.'); return; }
    location.href = '/travel/ideas';
  });
}
