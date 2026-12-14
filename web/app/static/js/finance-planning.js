/* Goal and loan forms. A <form data-plan-form data-method="POST|PATCH|PUT" action="..." data-mode="create|edit">
   sends its named fields as JSON and then reloads (or goes to data-redirect). Field types: data-type="number"
   (decimal), "int", otherwise text. An empty field is left out when creating and sent as null when editing, which
   clears it. Fields inside a hidden [data-kind-field] block are disabled and so never sent. */
(function () {
  function typed(input) {
    const raw = input.value.trim();
    if (raw === "") return null;
    if (input.dataset.type === "number") return Number(raw);
    if (input.dataset.type === "int") return parseInt(raw, 10);
    return raw;
  }

  function payload(form) {
    const editing = form.dataset.mode === "edit";
    const body = {};
    for (const input of form.querySelectorAll("[name]")) {
      if (input.disabled) continue;
      const value = typed(input);
      if (value === null && !editing) continue;
      body[input.name] = value;
    }
    return body;
  }

  function showKind(form) {
    const select = form.querySelector("[data-kind-select]");
    if (!select) return;
    for (const block of form.querySelectorAll("[data-kind-field]")) {
      const on = block.dataset.kindField.split(" ").includes(select.value);
      block.classList.toggle("hidden", !on);
      for (const input of block.querySelectorAll("[name]")) input.disabled = !on;
    }
  }

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const error = form.querySelector("[data-form-error]");
    error.classList.add("hidden");
    const body = payload(form);
    if ("balance_left" in body && ("balance_as_of" in body) && (body.balance_left === null) !== (body.balance_as_of === null)) {
      error.textContent = "The statement balance and its date go together: fill both or neither.";
      error.classList.remove("hidden");
      return;
    }
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    try {
      const response = await fetch(form.action, {
        method: form.dataset.method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || "Could not save.");
      if (form.dataset.redirect === "result" && result.id) window.location.href = form.dataset.redirectBase + result.id;
      else window.location.reload();
    } catch (exc) {
      error.textContent = exc.message;
      error.classList.remove("hidden");
      button.disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    for (const form of document.querySelectorAll("form[data-plan-form]")) {
      form.addEventListener("submit", submit);
      const select = form.querySelector("[data-kind-select]");
      if (select) select.addEventListener("change", () => showKind(form));
      showKind(form);
    }
  });
})();
