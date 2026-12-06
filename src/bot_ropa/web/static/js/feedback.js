// Valorar el último outfit elegido («me quedo con este»). Se pregunta al volver a abrir la app.

import { api, h, toast } from "./core.js";

const SNOOZE_KEY = "vestia-feedback-later";
const THERMAL_ICONS = { "-2": "🥶", "-1": "🧣", 0: "👌", 1: "😅", 2: "🥵" };
const COMBO_ICONS = { encanta: "😍", bien: "🙂", regular: "😐", mal: "🙁" };

function snoozed(id) {
  try { return sessionStorage.getItem(SNOOZE_KEY) === id; } catch { return false; }
}

/** Si hay un outfit pendiente de valorar, abre la ventana. */
export async function askForFeedback() {
  let data;
  try { data = await api("/feedback/pending"); } catch { return; }
  const o = data?.outfit;
  if (!o || snoozed(o.id)) return;
  open(o, data.options);
}

function open(o, options) {
  const state = { rating: null, combination: null, thermal: null, disliked: new Set() };
  const dialog = h("dialog", { class: "sheet feedback-sheet", "aria-labelledby": "fb-title" });
  const ctx = o.context || {};
  const date = new Date(o.chosen_at * 1000).toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });

  const close = () => { dialog.close(); dialog.remove(); };
  const later = () => {
    try { sessionStorage.setItem(SNOOZE_KEY, o.id); } catch { /* sin almacenamiento */ }
    close();
  };

  const group = (key, items, render) => {
    const box = h("div", { class: `fb-options fb-${key}`, role: "radiogroup" });
    const draw = () => box.replaceChildren(...items.map((it) => h("button", {
      type: "button", role: "radio", class: "fb-option", "aria-checked": String(state[key] === it.id),
      onclick: () => { state[key] = it.id; draw(); check(); },
    }, render(it))));
    draw();
    return box;
  };

  const ratings = Array.from({ length: 10 }, (_, i) => ({ id: i + 1 }));
  const items = o.items.filter((it) => !it.deleted);
  const error = h("p", { class: "form-error", role: "alert", hidden: true });
  const save = h("button", { type: "button", class: "btn btn-primary", disabled: true }, "Guardar valoración");
  const comment = h("textarea", { rows: 2, maxlength: 300, placeholder: "p. ej. los botines me hicieron daño al caminar mucho" });
  const check = () => { save.disabled = !(state.rating && state.combination && state.thermal !== null); };

  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      await api(`/feedback/${o.id}`, { method: "POST", body: JSON.stringify({
        rating: state.rating, combination: state.combination, thermal: state.thermal,
        disliked_items: [...state.disliked], comment: comment.value.trim() || null,
      }) });
      close();
      toast("¡Gracias! Lo tendremos en cuenta en tus próximos outfits.");
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      check();
    }
  });

  const tiles = h("ul", { class: "fb-items" }, items.map((it) => {
    const d = it.details;
    const tile = h("button", { type: "button", class: "fb-item", "aria-pressed": "false",
      title: "Tócala si no te convenció",
      onclick: () => {
        state.disliked.has(it.id) ? state.disliked.delete(it.id) : state.disliked.add(it.id);
        tile.setAttribute("aria-pressed", String(state.disliked.has(it.id)));
      } },
    h("span", { class: "fb-photo", vars: { "--c": d.colors[0]?.hex || "#ddd" } },
      it.photos.length ? h("img", { src: it.photos[0], alt: "" }) : h("span", { "aria-hidden": "true" }, d.icon),
      h("span", { class: "fb-x", "aria-hidden": "true" }, "👎")),
    h("span", { class: "fb-name" }, d.name));
    return h("li", {}, tile);
  }));

  dialog.append(h("div", { class: "sheet-inner" },
    h("div", { class: "sheet-head" },
      h("div", {},
        h("p", { class: "eyebrow" }, `Tu outfit del ${date}`),
        h("h2", { id: "fb-title" }, "¿Qué tal te fue?")),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Más tarde", onclick: later }, "✕")),
    ctx.headline || ctx.place ? h("p", { class: "muted small" },
      [[ctx.icon, ctx.place].filter(Boolean).join(" "), ctx.min_feels != null ? `${ctx.min_feels}°–${ctx.max_feels}°` : null]
        .filter(Boolean).join(" · ")) : null,
    items.length ? tiles : null,
    items.length ? h("p", { class: "fb-hint" }, "Toca 👎 las prendas que no te convencieron (opcional).") : null,
    h("div", { class: "fb-q" }, h("h3", {}, "Nota del outfit"),
      group("rating", ratings, (r) => String(r.id))),
    h("div", { class: "fb-q" }, h("h3", {}, "¿Qué te pareció la combinación?"),
      group("combination", options.combination, (c) => [h("span", { "aria-hidden": "true" }, COMBO_ICONS[c.id]), " ", c.label])),
    h("div", { class: "fb-q" }, h("h3", {}, "¿Qué tal de temperatura?"),
      group("thermal", options.thermal, (t) => [h("span", { class: "fb-temp-icon", "aria-hidden": "true" }, THERMAL_ICONS[t.id]), h("small", {}, t.label)])),
    h("label", { class: "field" }, h("span", {}, "¿Algo más? (opcional)"), comment),
    error,
    h("div", { class: "fb-actions" },
      save,
      h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: later }, "Más tarde"),
      h("button", { type: "button", class: "link-btn", onclick: async () => {
        try { await api(`/feedback/${o.id}/dismiss`, { method: "POST" }); } catch { /* da igual */ }
        close();
      } }, "Al final no me lo puse"))));

  dialog.addEventListener("cancel", (e) => { e.preventDefault(); later(); });
  document.body.append(dialog);
  dialog.showModal();
}
