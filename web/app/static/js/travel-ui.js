// Small behaviours of the trip pages: the warning / info pop dialog and the "more" menus.
// [data-pop] buttons open #pop-dialog with data-pop-title and the JSON list of lines in data-pop;
// <details class="row-menu"> closes on an outside click, on Escape and after a choice;
// [data-copy] buttons put their value (a booking reference) on the clipboard.
function initTravelUi() {
  const dialog = document.getElementById('pop-dialog');
  if (dialog) {
    const title = document.getElementById('pop-title');
    const body = document.getElementById('pop-body');
    document.addEventListener('click', (event) => {
      const button = event.target.closest('[data-pop]');
      if (!button) return;
      event.preventDefault();
      let lines = [];
      try { lines = JSON.parse(button.dataset.pop); } catch (err) { return; }
      title.textContent = button.dataset.popTitle || '';
      body.replaceChildren(...lines.map((line) => {
        const p = document.createElement('p');
        p.textContent = line;
        return p;
      }));
      dialog.showModal();
    });
    document.getElementById('pop-close').addEventListener('click', () => dialog.close());
  }

  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = 'Copied';
    setTimeout(() => { button.textContent = button.dataset.copy; }, 1500);
  });

  const menus = () => document.querySelectorAll('details.row-menu[open]');
  document.addEventListener('click', (event) => {
    menus().forEach((menu) => {
      const choice = event.target.closest('.row-menu-pop a, .row-menu-pop button');
      if (!menu.contains(event.target) || (choice && menu.contains(choice))) menu.open = false;
    });
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') menus().forEach((menu) => { menu.open = false; });
  });
}
