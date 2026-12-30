/*
 * Filters of the tasks page. Every open task is already on the page, so filtering happens here:
 * rows that do not match are hidden, the group counts follow, and a change of filter opens the
 * closed groups that have a match.
 *
 * Where, Repeats and tags are remembered in the browser; the search text is not, so a forgotten
 * search never hides tasks. A link with ?where=, ?repeats= or ?tag= replaces what is remembered.
 */
(function () {
  const STORAGE_KEY = "tasks.filters";

  function initialState(search, stored) {
    const params = new URLSearchParams(search);
    let saved = {};
    if (["where", "repeats", "tag"].some((name) => params.has(name))) {
      saved = { where: params.get("where"), repeats: params.get("repeats"), tags: params.getAll("tag") };
    } else {
      try { saved = JSON.parse(stored) || {}; } catch (e) { saved = {}; }
    }
    return {
      text: "",
      where: saved.where || "",
      repeats: saved.repeats || "",
      tags: Array.isArray(saved.tags) ? saved.tags.filter(Boolean) : [],
    };
  }

  function isActive(filters) {
    return Boolean(filters.text.trim() || filters.where || filters.repeats || filters.tags.length);
  }

  // `task` is what a row says about itself: { title, where, repeats, tags }.
  function matches(task, filters) {
    const text = filters.text.trim().toLowerCase();
    const tags = task.tags.map((t) => t.toLowerCase());
    if (text && ![task.title.toLowerCase(), ...tags].some((value) => value.includes(text))) return false;
    if (filters.where && task.where !== filters.where) return false;
    if (filters.repeats === "recurring" ? task.repeats === "one-off"
      : filters.repeats && task.repeats !== filters.repeats) return false;
    // Any of the picked tags, as the task search does.
    return !filters.tags.length || filters.tags.some((tag) => tags.includes(tag.toLowerCase()));
  }

  function bind(bar, list) {
    const field = (name) => bar.querySelector(`[data-filter="${name}"]`);
    const clear = bar.querySelector("[data-filter-clear]");
    const forced = new Set();  // groups the filter opened, closed again when it is cleared

    const read = () => ({
      text: field("text").value,
      where: field("where").value,
      repeats: field("repeats").value,
      tags: field("tags").value.split(",").map((t) => t.trim()).filter(Boolean),
    });

    function write(filters) {
      field("text").value = filters.text;
      field("where").value = filters.where;
      field("repeats").value = filters.repeats;
      field("tags").value = filters.tags.join(", ");
    }

    // The picker offers the tags of open tasks, and keeps the picked ones so they can be removed.
    function offerTags(picked) {
      const source = list.querySelector("[data-open-tags]");
      if (!source) return;
      const known = JSON.parse(source.dataset.openTags);
      picked.forEach((tag) => { if (!known.includes(tag)) known.push(tag); });
      field("tags").dataset.known = JSON.stringify(known);
    }

    function apply(openMatches) {
      const filters = read();
      const active = isActive(filters);
      let total = 0;
      offerTags(filters.tags);
      list.querySelectorAll("details[data-group]").forEach((group) => {
        let shown = 0;
        group.querySelectorAll("[data-task-row]").forEach((row) => {
          row.hidden = !matches({
            title: row.dataset.title,
            where: row.dataset.where,
            repeats: row.dataset.repeats,
            tags: JSON.parse(row.dataset.tags),
          }, filters);
          if (!row.hidden) shown += 1;
        });
        total += shown;
        const key = group.dataset.group;
        group.querySelector("[data-group-count]").textContent = shown;
        const rows = group.querySelector("[data-group-rows]");
        if (rows) rows.hidden = !shown;
        // Done stays: it holds the link to the older completed tasks.
        group.hidden = active && !shown && key !== "done";
        if (active && openMatches && shown && !group.open) {
          group.open = true;
          forced.add(key);
        } else if ((!active || !shown) && forced.delete(key)) {
          group.open = false;
        }
      });
      const none = list.querySelector("[data-no-match]");
      if (none) none.hidden = !active || total > 0;
      clear.hidden = !active;
    }

    let last;
    function changed() {
      const { text, ...remembered } = read();
      const now = JSON.stringify([text, remembered]);
      if (now === last) return;
      last = now;
      try { localStorage.setItem(STORAGE_KEY, JSON.stringify(remembered)); } catch (e) { /* private mode */ }
      // Or a reload would bring back the filters of the link that was followed.
      if (location.search) history.replaceState(null, "", location.pathname);
      apply(true);
    }

    let stored = null;
    try { stored = localStorage.getItem(STORAGE_KEY); } catch (e) { /* private mode */ }
    const first = initialState(location.search, stored);
    offerTags(first.tags);
    write(first);
    const { text, ...remembered } = read();
    last = JSON.stringify([text, remembered]);
    apply(true);

    bar.addEventListener("input", changed);
    bar.addEventListener("change", changed);
    clear.addEventListener("click", () => {
      write({ text: "", where: "", repeats: "", tags: [] });
      changed();
    });
    // A group the user opens or closes is theirs from then on.
    list.addEventListener("click", (e) => {
      const summary = e.target.closest("summary");
      if (summary) forced.delete(summary.parentElement.dataset.group);
    });

    return { refresh: () => apply(false) };
  }

  const api = { initialState, isActive, matches, bind };
  if (typeof module !== "undefined") module.exports = api;
  else window.TaskFilters = api;
})();
