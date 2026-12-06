// Sección "¿Qué me pongo?".

import { $, api, debounce, getOptions, h, storage, toast } from "./core.js";

// ================================================== Buscador de localidades
export function createLocationSearch({ label, placeholder, onSelect, autofocus = false }) {
  const id = `search-${Math.random().toString(36).slice(2, 8)}`;
  const input = h("input", {
    id, type: "search", placeholder, autocomplete: "off", enterkeyhint: "search",
    "aria-describedby": `${id}-hint`,
  });
  const list = h("ul", { class: "results", hidden: true, "aria-label": "Resultados" });
  const hint = h("p", { id: `${id}-hint`, class: "sr-only" }, "Escribe al menos dos letras y elige una opción de la lista.");
  let results = [];
  let seq = 0;

  const show = (items, emptyText) => {
    list.replaceChildren();
    if (!items.length) {
      list.append(h("li", { class: "empty" }, emptyText));
    } else {
      items.forEach((loc) => list.append(h("li", {},
        h("button", { type: "button", onclick: () => choose(loc) },
          h("strong", {}, loc.name), " ",
          h("small", {}, [loc.region, loc.country].filter(Boolean).join(", "))))));
    }
    list.hidden = false;
  };

  const choose = (loc) => {
    list.hidden = true;
    input.value = "";
    onSelect({ ...loc, source: "manual" });
  };

  const search = debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) { list.hidden = true; return; }
    const mine = ++seq;
    try {
      const data = await api(`/locations?q=${encodeURIComponent(q)}`);
      if (mine !== seq) return;
      results = data.results;
      show(results, "No encontramos esa zona. Prueba con otro nombre.");
    } catch (err) {
      if (mine === seq) show([], err.message);
    }
  }, 280);

  input.addEventListener("input", search);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); if (results[0] && !list.hidden) choose(results[0]); }
    if (e.key === "ArrowDown") { e.preventDefault(); list.querySelector("button")?.focus(); }
  });
  list.addEventListener("keydown", (e) => {
    const buttons = [...list.querySelectorAll("button")];
    const i = buttons.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); buttons[Math.min(i + 1, buttons.length - 1)]?.focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); i <= 0 ? input.focus() : buttons[i - 1].focus(); }
    if (e.key === "Escape") { list.hidden = true; input.focus(); }
  });

  const el = h("div", { class: "search" },
    h("label", { for: id }, label), hint,
    h("div", { class: "search-box" }, input), list);
  if (autofocus) requestAnimationFrame(() => input.focus());
  return el;
}

// ===================================================== ¿Qué me pongo?
const DEFAULT_PREFS = {
  mood: null, color: null, occasion: "diario", fit: "cualquiera",
  when: "now", hour: (new Date().getHours() + 1) % 24, hours: 8,
  trip: false, destination: null, setting: "auto", transport: null,
};

export const outfitView = {
  started: false,
  options: null,
  origin: null,
  geo: "idle", // idle | locating | granted | denied | error | unsupported
  searching: false,
  prefs: { ...DEFAULT_PREFS, ...storage.get("prefs", {}), when: "now", destination: null, trip: false },
  result: null,
  loading: false,
  error: null,
  seq: 0,
  mineSeq: 0,
  tab: null, // "mine" | "generic" (null: el que toque)
  editing: false, // eligiendo prendas para cambiar
  removing: new Set(),
  busy: null, // "nuevo" | "cambiar" mientras la IA trabaja
  seen: [], // outfits ya enseñados con estas opciones (ids), para no repetir
  chosenKey: null, // outfit marcado con «me quedo con este»
  customizeOpen: false,

  async enter() {
    if (this.started) return;
    this.started = true;
    this.renderLocation();
    this.renderResult();
    try {
      this.options = await getOptions();
      this.renderOptions();
    } catch (err) {
      this.error = err.message;
      this.renderResult();
    }
    this.locate();
  },

  // ------------------------------------------------------------ ubicación
  async locate() {
    if (!("geolocation" in navigator)) {
      this.geo = "unsupported";
      this.searching = true;
      return this.renderLocation();
    }
    try {
      const status = await navigator.permissions?.query({ name: "geolocation" });
      if (status?.state === "denied") {
        this.geo = "denied";
        this.searching = true;
        return this.renderLocation();
      }
    } catch { /* la API de permisos no está en todos los navegadores */ }

    this.geo = "locating";
    this.renderLocation();
    this.renderResult();
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        this.geo = "granted";
        // Redondeamos a ~1 km: suficiente para el tiempo y más privado.
        const round = (n) => Math.round(n * 100) / 100;
        this.setOrigin({
          name: "Tu ubicación actual",
          latitude: round(pos.coords.latitude),
          longitude: round(pos.coords.longitude),
          source: "gps",
        });
        this.nameOrigin();
      },
      (err) => {
        this.geo = err.code === err.PERMISSION_DENIED ? "denied" : "error";
        this.searching = true;
        this.renderLocation();
        this.renderResult();
      },
      { timeout: 12000, maximumAge: 10 * 60 * 1000, enableHighAccuracy: false },
    );
  },

  /** Pone nombre a la ubicación del GPS ("Madrid") sin volver a pedir el tiempo. */
  async nameOrigin() {
    const o = this.origin;
    let place = null;
    try {
      const res = await api(`/reverse?lat=${o.latitude}&lon=${o.longitude}`);
      if (res.location) place = { ...res.location, attribution: res.attribution };
    } catch { /* probamos desde el navegador */ }
    if (!place) {
      // Último recurso: BigDataCloud, gratuito y pensado para usarse desde el navegador (no desde servidores).
      try {
        const r = await fetch(`https://api.bigdatacloud.net/data/reverse-geocode-client?latitude=${o.latitude}` +
          `&longitude=${o.longitude}&localityLanguage=es`);
        const d = await r.json();
        const name = d.city || d.locality;
        if (name) place = { name, region: d.principalSubdivision, country: d.countryName, attribution: "Nombre del lugar: BigDataCloud" };
      } catch { /* si falla, se queda «Tu ubicación actual» */ }
    }
    if (!place || this.origin !== o) return;
    Object.assign(o, { name: place.name, region: place.region, country: place.country, attribution: place.attribution });
    this.renderLocation();
  },

  setOrigin(loc) {
    this.origin = loc;
    this.searching = false;
    if (loc.source === "manual") storage.set("lastPlace", loc);
    this.renderLocation();
    this.syncCustomize();
    this.fetchOutfit();
  },

  renderLocation() {
    const card = $("#location-card");
    card.replaceChildren();

    if (this.geo === "locating") {
      card.append(h("div", { class: "loc-row" },
        h("div", { class: "loc-current" }, h("span", { class: "spinner", "aria-hidden": "true" }),
          h("div", {}, h("div", { class: "loc-name" }, "Buscando tu ubicación…"),
            h("div", { class: "loc-sub" }, "Acepta el permiso del navegador para usar el tiempo de tu zona."))),
        h("button", { type: "button", class: "link-btn", onclick: () => { this.geo = "idle"; this.searching = true; this.renderLocation(); this.renderResult(); } },
          "Prefiero escribirla")));
      return;
    }

    if (this.searching || !this.origin) {
      if (!this.origin && (this.geo === "denied" || this.geo === "error" || this.geo === "unsupported")) {
        const text = {
          denied: "No tenemos permiso para ver tu ubicación. Escribe tu zona para continuar.",
          error: "No hemos podido obtener tu ubicación. Escribe tu zona para continuar.",
          unsupported: "Tu navegador no permite compartir la ubicación. Escribe tu zona para continuar.",
        }[this.geo];
        card.append(h("p", { class: "loc-msg", role: "status" }, h("span", { "aria-hidden": "true" }, "📍"), text));
      }
      card.append(createLocationSearch({
        label: this.origin ? "¿Qué zona quieres consultar?" : "¿Dónde estás?",
        placeholder: "Escribe tu ciudad o pueblo",
        onSelect: (loc) => this.setOrigin(loc),
        autofocus: Boolean(this.origin),
      }));
      const actions = h("div", { class: "loc-actions" });
      const last = storage.get("lastPlace", null);
      if (!this.origin && last) {
        actions.append(h("button", { type: "button", class: "chip", onclick: () => this.setOrigin(last) },
          "🕘 ", last.name));
      }
      if (this.geo !== "denied" && this.geo !== "unsupported" && this.origin?.source !== "gps") {
        actions.append(h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: () => this.locate() },
          "📍 Usar mi ubicación"));
      }
      if (this.origin) {
        actions.append(h("button", { type: "button", class: "link-btn", onclick: () => { this.searching = false; this.renderLocation(); } },
          "Cancelar"));
      }
      if (actions.childElementCount) card.append(actions);
      return;
    }

    const o = this.origin;
    const sub = o.source === "gps"
      ? ["Detectada automáticamente", [o.region, o.country].filter(Boolean).join(", ")].filter(Boolean).join(" · ")
      : [o.region, o.country].filter(Boolean).join(", ") || "Zona elegida por ti";
    card.append(h("div", { class: "loc-row" },
      h("div", { class: "loc-current" },
        h("span", { class: "loc-pin", "aria-hidden": "true" }, o.source === "gps" ? "📍" : "🏙️"),
        h("div", {}, h("div", { class: "loc-name" }, o.name), h("div", { class: "loc-sub" }, sub),
          o.attribution ? h("div", { class: "loc-attr" }, o.attribution) : null)),
      h("div", { class: "loc-actions" },
        o.source !== "gps" && this.geo === "granted"
          ? h("button", { type: "button", class: "link-btn", onclick: () => this.locate() }, "Volver a mi ubicación")
          : null,
        h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: () => { this.searching = true; this.renderLocation(); } },
          "Cambiar zona"))));
  },

  // ------------------------------------------------------------- petición
  buildRequest() {
    const p = this.prefs;
    const strip = ({ source, label, ...loc }) => loc;
    return {
      origin: strip(this.origin),
      destination: p.trip && p.destination ? strip(p.destination) : null,
      hours: p.hours,
      day_offset: p.when === "tomorrow" ? 1 : 0,
      start_hour: p.when === "now" ? null : p.hour,
      occasion: p.occasion,
      mood: p.mood,
      color: p.color,
      fit: p.fit,
      plan_text: (p.planText || "").trim() || null,
      setting: p.setting || "auto",
      transport: p.transport || null,
      timezone: (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || null; } catch { return null; } })(),
    };
  },

  async fetchOutfit() {
    if (!this.origin) return;
    const mine = ++this.seq;
    this.seen = []; // nuevas opciones: se empieza de cero
    this.loading = true;
    this.error = null;
    this.renderResult();
    try {
      const data = await api("/outfit", { method: "POST", body: JSON.stringify(this.buildRequest()) });
      if (mine !== this.seq) return;
      this.result = data;
      $("#attribution").textContent = data.attribution;
    } catch (err) {
      if (mine !== this.seq) return;
      this.error = err.message;
    }
    this.loading = false;
    this.renderResult();
    if (!this.error) this.fetchWardrobeOutfit(mine);
  },

  /** El outfit con TU ropa: llega después porque la IA tarda unos segundos. */
  async fetchWardrobeOutfit(mine, extra = {}) {
    const mySeq = ++this.mineSeq;
    this.mine = { loading: true, data: this.mine?.data || null };
    this.renderResult();
    try {
      const res = await api("/outfit/wardrobe", { method: "POST", body: JSON.stringify({ ...this.buildRequest(), ...extra }) });
      if (mine !== this.seq || mySeq !== this.mineSeq) return;
      this.mine = { loading: false, data: res.wardrobe_outfit };
      const ids = res.wardrobe_outfit?.items.map((p) => p.item.id) || [];
      if (ids.length) this.seen = [...this.seen, ids].slice(-12);
    } catch (err) {
      if (mine !== this.seq || mySeq !== this.mineSeq) return;
      this.mine = { loading: false, data: this.mine?.data || null, error: err.message };
    }
    this.busy = null;
    this.renderResult();
  },

  /** Otro look completamente distinto (evita repetir las prendas actuales). */
  newOutfit() {
    this.editing = false;
    this.busy = "nuevo";
    // Todos los outfits ya vistos (no solo el último): así no vuelve al primero.
    this.fetchWardrobeOutfit(this.seq, { mode: "nuevo", seen: this.seen });
  },

  /** «Me quedo con este»: se guarda para valorarlo la próxima vez que abras la app. */
  async chooseOutfit() {
    const d = this.mine?.data;
    if (!d) return;
    const ids = d.items.map((p) => p.item.id);
    const s = this.result?.weather.overall;
    try {
      await api("/feedback/choose", { method: "POST", body: JSON.stringify({
        item_ids: ids,
        context: {
          headline: d.headline, condition: s?.condition.label, icon: s?.condition.icon,
          min_feels: s?.min_feels, max_feels: s?.max_feels, place: this.origin?.name,
          setting: this.result?.outfit.setting, occasion: this.prefs.occasion, plan: this.prefs.planText || null,
        },
      }) });
      this.chosenKey = ids.join(",");
      toast("¡Hecho! La próxima vez te preguntaremos qué tal te fue.");
    } catch (err) {
      toast(err.message);
    }
    this.renderResult();
  },

  toggleEditing(on) {
    this.editing = on;
    this.removing = new Set();
    this.renderResult();
  },

  /** Cambia las prendas elegidas por otras que combinen con las que se quedan. */
  replaceSelected() {
    const items = this.mine?.data?.items || [];
    const avoid = items.filter((p) => this.removing.has(p.item.id)).map((p) => p.item.id);
    if (!avoid.length) return;
    const keep = items.filter((p) => !this.removing.has(p.item.id)).map((p) => p.item.id);
    this.editing = false;
    this.busy = "cambiar";
    this.fetchWardrobeOutfit(this.seq, { mode: "cambiar", keep_ids: keep, avoid_ids: avoid });
  },

  mineCard() {
    const m = this.mine;
    if (!m) return null;
    if (m.loading && !m.data) {
      return h("section", { class: "card mine-card loading" },
        h("span", { class: "spinner", "aria-hidden": "true" }),
        h("div", {}, h("h2", {}, "Con tu ropa"), h("p", { class: "muted small" }, "Eligiendo entre las prendas de tu armario…")));
    }
    if (!m.data) {
      if (m.error) return h("p", { class: "warn-line" }, "⚠️ ", m.error);
      return h("section", { class: "card mine-card empty" },
        h("span", { class: "big", "aria-hidden": "true" }, "🚪"),
        h("div", {}, h("h2", {}, "Elige con tu propia ropa"),
          h("p", { class: "muted small" }, "Añade tus prendas a Mi armario y te diremos cuáles ponerte hoy."),
          h("a", { class: "btn btn-ghost btn-small", href: "#/armario" }, "Ir a Mi armario")));
    }
    const d = m.data;
    const editing = this.editing;
    const setting = this.result?.outfit.setting;
    const placeNote = { mixto: "🏢 Entre la calle y sitios cerrados: vas por capas",
      dentro: "🏢 Casi todo dentro: el abrigo, solo para el trayecto" }[setting];

    const tile = (p) => {
      const it = p.item.details;
      const selected = this.removing.has(p.item.id);
      const content = [
        h("span", { class: "wear-photo", vars: { "--c": it.colors[0]?.hex || "#ddd" } },
          p.item.photos.length ? h("img", { src: p.item.photos[0], alt: "", loading: "lazy" }) : h("span", { "aria-hidden": "true" }, it.icon),
          editing ? h("span", { class: "wear-check", "aria-hidden": "true" }, selected ? "✕" : "") : null),
        h("span", { class: "wear-slot" }, p.slot_label),
        h("strong", { class: "wear-name" }, it.brand ? `${it.name} · ${it.brand}` : it.name),
        p.why ? h("span", { class: "wear-why" }, p.why) : null,
      ];
      return h("li", {}, editing
        ? h("button", { type: "button", class: `wear-tile selectable ${selected ? "selected" : ""}`, "aria-pressed": String(selected),
          "aria-label": `${selected ? "No cambiar" : "Cambiar"} ${it.name}`,
          onclick: () => { selected ? this.removing.delete(p.item.id) : this.removing.add(p.item.id); this.renderResult(); } }, content)
        : h("div", { class: "wear-tile" }, content));
    };

    const actions = editing
      ? h("div", { class: "wear-actions" },
        h("p", { class: "wear-hint" }, "Toca las prendas que quieres cambiar: elegiremos otras que combinen con las demás."),
        h("button", { type: "button", class: "btn btn-primary btn-small", disabled: !this.removing.size,
          onclick: () => this.replaceSelected() }, `Reemplazar${this.removing.size ? ` (${this.removing.size})` : ""}`),
        h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: () => this.toggleEditing(false) }, "Cancelar"))
      : h("div", { class: "wear-actions" },
        this.chosenKey === d.items.map((p) => p.item.id).join(",")
          ? h("p", { class: "chosen-note" }, "✅ Te quedas con este outfit. La próxima vez que entres te preguntaremos qué tal te fue.")
          : h("button", { type: "button", class: "btn btn-primary btn-small chosen-btn", disabled: m.loading || !d.items.length,
            onclick: () => this.chooseOutfit() }, h("span", { "aria-hidden": "true" }, "✅"), " Me quedo con este"),
        h("button", { type: "button", class: "btn btn-ghost btn-small", disabled: m.loading, onclick: () => this.newOutfit() },
          this.busy === "nuevo" ? h("span", { class: "spinner tiny", "aria-hidden": "true" }) : h("span", { "aria-hidden": "true" }, "🔀"),
          this.busy === "nuevo" ? " Pensando…" : " Otro outfit"),
        h("button", { type: "button", class: "btn btn-ghost btn-small", disabled: m.loading || !d.items.length,
          onclick: () => this.toggleEditing(true) },
          this.busy === "cambiar" ? h("span", { class: "spinner tiny", "aria-hidden": "true" }) : h("span", { "aria-hidden": "true" }, "✂️"),
          this.busy === "cambiar" ? " Cambiando…" : " Cambiar prendas"));

    return h("section", { class: `card mine-card ${m.loading ? "updating" : ""}`, "aria-label": "Tu outfit con tu ropa", "aria-busy": String(m.loading) },
      h("div", { class: "mine-head" },
        h("div", {},
          h("p", { class: "eyebrow" }, "Tu outfit de hoy"),
          h("h2", {}, d.headline)),
        h("span", { class: `src-badge ${d.source === "ia" ? "ai" : ""}`, title: d.model || "" },
          d.source === "ia" ? "✨ IA" : "⚙️ Reglas")),
      placeNote ? h("p", { class: "place-note" }, placeNote) : null,
      d.notice ? h("p", { class: "warn-line small" }, d.notice) : null,
      m.error ? h("p", { class: "warn-line small" }, "⚠️ ", m.error) : null,
      h("ul", { class: `wear-grid ${editing ? "editing" : ""}` }, d.items.map(tile)),
      actions,
      d.missing.length ? h("div", { class: "mine-missing" },
        h("h3", { class: "subhead" }, "Te falta en el armario"),
        h("ul", {}, d.missing.map((x) => h("li", {}, h("strong", {}, `${x.slot_label}: `), x.suggestion)))) : null,
      d.tips.length ? h("ul", { class: "tips small" }, d.tips.map((t) => h("li", {}, t))) : null);
  },

  // ------------------------------------------------------------ resultado
  renderResult() {
    const box = $("#result");
    if (this.error) {
      box.replaceChildren(h("div", { class: "card error-card", role: "alert" },
        h("span", { "aria-hidden": "true", style: { fontSize: "1.6rem" } }, "⚠️"),
        h("div", {}, h("strong", {}, "No hemos podido preparar tu outfit"), h("p", {}, this.error)),
        this.origin ? h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: () => this.fetchOutfit() }, "Reintentar") : null));
      return;
    }
    if (!this.result) {
      if (this.loading || this.geo === "locating") {
        box.replaceChildren(
          h("div", { class: "skeleton", style: { height: "220px" }, "aria-hidden": "true" }),
          h("div", { class: "skeleton", style: { height: "360px" }, "aria-hidden": "true" }),
          h("p", { class: "sr-only" }, "Cargando…"));
      } else {
        box.replaceChildren(h("div", { class: "card empty-state" },
          h("span", { class: "big", "aria-hidden": "true" }, "🧭"),
          h("p", {}, "Dinos dónde estás y te diremos qué ponerte.")));
      }
      return;
    }
    // Sin prendas en el armario, por defecto se ve la ropa genérica.
    const noWardrobe = this.mine && !this.mine.loading && !this.mine.data && !this.mine.error;
    const tab = this.tab || (noWardrobe ? "generic" : "mine");
    const tabBtn = (id, icon, label) => h("button", {
      type: "button", role: "radio", "aria-checked": String(tab === id),
      onclick: () => { this.tab = id; this.editing = false; this.renderResult(); },
    }, h("span", { "aria-hidden": "true" }, icon), " ", label);
    const switcher = h("div", { class: "outfit-switch" },
      h("span", { class: "outfit-switch-label" }, "Ver outfit con"),
      h("div", { class: "segmented", role: "radiogroup", "aria-label": "Ver outfit con" },
        tabBtn("mine", "🚪", "Mi armario"), tabBtn("generic", "🧩", "Ropa genérica")));
    box.replaceChildren(this.weatherCard(this.result.weather),
      tab === "mine" ? this.mineCard() : this.outfitCard(this.result.outfit),
      switcher);
    box.classList.toggle("updating", this.loading);
    box.setAttribute("aria-busy", this.loading ? "true" : "false");
    updateFloatingButton();
  },

  weatherCard(weather) {
    const s = weather.overall;
    const first = weather.places[0];
    const hours = first.hours;
    const startH = hours[0].local_hour;
    const endH = (hours[hours.length - 1].local_hour + 1) % 24;
    const fmt = (hr) => `${String(hr).padStart(2, "0")}:00`;
    const when = this.prefs.when === "now"
      ? `Ahora · hasta las ${fmt(endH)}`
      : `${this.prefs.when === "tomorrow" ? "Mañana" : "Hoy"} · de ${fmt(startH)} a ${fmt(endH)}`;
    const key = s.condition.key;
    const night = startH >= 21 || startH < 7;
    const kind = s.storm ? "storm" : s.snow ? "snow"
      : ["lluvia", "llovizna", "chubascos", "tormenta"].includes(key) ? "rain"
        : ["despejado", "poco_nuboso"].includes(key) ? (night ? "night" : "sun") : night ? "night" : "cloud";

    const temps = hours.map((hr) => hr.temperature);
    const lo = Math.min(...temps);
    const span = Math.max(...temps) - lo || 1;

    const places = weather.places.length > 1
      ? h("div", { class: "wx-places" }, weather.places.map((p, i) =>
        h("div", { class: "wx-place" },
          h("span", {}, i === 0 ? "🏠 " : "🧳 ", i === 0 ? this.origin.name : p.location.name),
          h("span", {}, `${p.summary.condition.icon} ${p.summary.min_feels}°–${p.summary.max_feels}° · 💧${p.summary.precip_probability}%`))))
      : null;

    return h("section", { class: `card weather-card wx-${kind}`, "aria-label": "El tiempo" },
      h("div", { class: "wx-hero" },
        h("div", { class: "wx-main" },
          h("div", { class: "wx-when" }, when),
          h("div", { class: "wx-now" }, `${hours[0].temperature}°`),
          h("div", { class: "wx-cond" }, s.condition.label),
          h("div", { class: "wx-feels" }, `Sensación de ${s.min_feels}° a ${s.max_feels}°`)),
        h("span", { class: "wx-icon", "aria-hidden": "true" }, s.condition.icon)),
      h("div", { class: "wx-pills" },
        h("span", { class: "wx-pill" }, "💧 ", h("strong", {}, `${s.precip_probability}%`), " lluvia"),
        h("span", { class: "wx-pill" }, "💨 ", h("strong", {}, `${s.max_wind}`), " km/h"),
        h("span", { class: "wx-pill" }, "🔆 UV ", h("strong", {}, String(Math.round(s.max_uv))))),
      places,
      h("div", { class: "wx-hours", role: "list", "aria-label": "Previsión por horas" },
        hours.map((hr) => h("div", { class: "wx-hour", role: "listitem" },
          h("small", {}, String(hr.local_hour).padStart(2, "0")),
          h("span", { class: "i", title: hr.label, "aria-label": hr.label }, hr.icon),
          h("strong", {}, `${hr.temperature}°`),
          h("span", { class: "wx-bar", "aria-hidden": "true" },
            h("i", { style: { height: `${25 + 75 * (hr.temperature - lo) / span}%` } })),
          h("span", { class: "rain" }, hr.precip_probability >= 20 ? `${hr.precip_probability}%` : " ")))));
  },

  outfitCard(outfit) {
    return h("section", { class: "card outfit-card", id: "outfit", "aria-label": "Tu outfit" },
      h("div", { class: "outfit-head" },
        h("h2", {}, "Tu outfit"),
        h("p", {}, outfit.headline)),
      h("ul", { class: "items" }, outfit.items.map((item, i) =>
        h("li", { class: "item", style: { animationDelay: `${i * 40}ms` } },
          h("span", { class: "item-swatch", vars: { "--c": item.color.hex }, "aria-hidden": "true" }, item.icon),
          h("div", {},
            h("div", { class: "item-slot" }, item.slot_label),
            h("div", { class: "item-name" }, item.name),
            h("div", { class: "item-color" }, h("i", { vars: { "--c": item.color.hex } }), item.color.label),
            h("p", { class: "item-reason" }, item.reason),
            item.alternatives.length
              ? h("p", { class: "item-alt" }, "O también: ", item.alternatives.join(" · "))
              : null)))),
      outfit.accessories.length ? h("div", {},
        h("h3", { class: "subhead" }, "Complementos"),
        h("div", { class: "acc-list" }, outfit.accessories.map((a) =>
          h("span", { class: "acc", title: a.reason },
            h("span", { "aria-hidden": "true" }, a.icon), a.name, " ", h("small", {}, `· ${a.reason}`))))) : null,
      h("div", {},
        h("h3", { class: "subhead" }, "Paleta de colores"),
        h("div", { class: "palette", role: "img", "aria-label": `Colores: ${outfit.palette.map((c) => c.label).join(", ")}` },
          outfit.palette.map((c) => h("i", { vars: { "--c": c.hex }, title: c.label })))),
      outfit.tips.length ? h("div", {},
        h("h3", { class: "subhead" }, "Consejos"),
        h("ul", { class: "tips" }, outfit.tips.map((t) => h("li", {}, t)))) : null);
  },

  // ------------------------------------------------------------- opciones
  setPref(changes, { refetch = true } = {}) {
    Object.assign(this.prefs, changes);
    const { mood, color, occasion, fit, hours, setting, transport } = this.prefs;
    storage.set("prefs", { mood, color, occasion, fit, hours, setting, transport });
    this.syncOptions();
    if (refetch) this.refetchSoon();
  },

  refetchSoon: debounce(function () { outfitView.fetchOutfit(); }, 250),

  renderOptions() {
    const o = this.options;
    $("#opt-mood").replaceChildren(...o.moods.map((m) =>
      h("button", { type: "button", class: "chip", "data-value": m.id,
        onclick: () => this.setPref({ mood: this.prefs.mood === m.id ? null : m.id }) },
        h("span", { "aria-hidden": "true" }, m.icon), m.label)));

    $("#opt-occasion").replaceChildren(...o.occasions.map((oc) =>
      h("button", { type: "button", class: "chip", role: "radio", "data-value": oc.id,
        onclick: () => this.setPref({ occasion: oc.id }) },
        h("span", { "aria-hidden": "true" }, oc.icon), oc.label)));
    $("#opt-occasion").setAttribute("role", "radiogroup");
    $("#opt-occasion").setAttribute("aria-label", "Ocasión");

    $("#opt-setting").replaceChildren(...o.settings.map((st) =>
      h("button", { type: "button", class: "chip", role: "radio", "data-value": st.id,
        onclick: () => this.setPref({ setting: st.id }) },
        { auto: "✨ Según mi plan", fuera: "🌳 En la calle", mixto: "🔄 Calle y sitios cerrados", dentro: "🏢 En un sitio cerrado" }[st.id] || st.label)));

    $("#opt-transport").replaceChildren(...o.transports.map((t) =>
      h("button", { type: "button", class: "chip", "data-value": t.id,
        onclick: () => this.setPref({ transport: this.prefs.transport === t.id ? null : t.id }) },
        h("span", { "aria-hidden": "true" }, t.icon), t.label)));

    $("#customize-btn").addEventListener("click", () => {
      this.customizeOpen = !this.customizeOpen;
      this.syncCustomize();
      if (this.customizeOpen) $("#options").scrollIntoView({ behavior: "smooth", block: "start" });
    });

    $("#opt-fit").replaceChildren(...o.fits.map((f) =>
      h("button", { type: "button", role: "radio", "data-value": f.id,
        onclick: () => this.setPref({ fit: f.id }) }, f.label)));

    $("#opt-color").replaceChildren(
      h("button", { type: "button", class: "swatch swatch-none", "data-value": "",
        onclick: () => this.setPref({ color: null }) }, "Sin preferencia"),
      ...o.colors.map((c) => h("button", {
        type: "button", class: "swatch", "data-value": c.id, vars: { "--c": c.hex },
        title: c.label, "aria-label": c.label,
        onclick: () => this.setPref({ color: this.prefs.color === c.id ? null : c.id }),
      })));

    const hourSel = $("#opt-hour");
    hourSel.replaceChildren(...Array.from({ length: 24 }, (_, i) =>
      h("option", { value: i }, `${String(i).padStart(2, "0")}:00`)));
    hourSel.addEventListener("change", () => this.setPref({ hour: Number(hourSel.value) }));

    $("#opt-when").querySelectorAll("button").forEach((b) =>
      b.addEventListener("click", () => this.setPref({ when: b.dataset.value })));

    const range = $("#opt-hours");
    range.max = o.max_hours;
    range.addEventListener("input", () => {
      $("#opt-hours-out").textContent = `${range.value} h`;
      this.setPref({ hours: Number(range.value) });
    });

    $("#opt-trip").addEventListener("change", (e) => {
      const trip = e.target.checked;
      this.setPref({ trip }, { refetch: Boolean(this.prefs.destination) });
      this.renderDestination();
    });

    const planInput = $("#opt-plan");
    planInput.value = this.prefs.planText || "";
    planInput.addEventListener("input", () => this.setPref({ planText: planInput.value }, { refetch: false }));
    planInput.addEventListener("change", () => this.refetchSoon());
    planInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); this.refetchSoon(); } });

    $("#see-outfit").addEventListener("click", () =>
      $("#result").scrollIntoView({ behavior: "smooth", block: "start" }));

    this.syncOptions();
    this.renderDestination();
    this.syncCustomize();
  },

  syncCustomize() {
    const btn = $("#customize-btn");
    btn.hidden = !this.origin || !this.options;
    btn.setAttribute("aria-expanded", String(this.customizeOpen));
    $("#options").hidden = btn.hidden || !this.customizeOpen;
  },

  renderDestination() {
    const box = $("#opt-destination");
    box.hidden = !this.prefs.trip;
    box.replaceChildren();
    if (!this.prefs.trip) return;
    const dest = this.prefs.destination;
    if (dest) {
      box.append(h("div", { class: "dest-chosen" },
        h("span", {}, "🧳 ", h("strong", {}, dest.name), " ",
          h("small", {}, [dest.region, dest.country].filter(Boolean).join(", "))),
        h("button", { type: "button", class: "link-btn",
          onclick: () => { this.setPref({ destination: null }); this.renderDestination(); } }, "Cambiar")));
    } else {
      box.append(createLocationSearch({
        label: "¿A qué zona vas?",
        placeholder: "Ciudad de destino",
        onSelect: (loc) => { this.setPref({ destination: loc }); this.renderDestination(); },
        autofocus: true,
      }));
    }
  },

  syncOptions() {
    const p = this.prefs;
    const mark = (sel, attr, value) =>
      document.querySelectorAll(`${sel} [data-value]`).forEach((b) =>
        b.setAttribute(attr, String(b.dataset.value === (value ?? ""))));
    mark("#opt-mood", "aria-pressed", p.mood);
    mark("#opt-occasion", "aria-checked", p.occasion);
    mark("#opt-fit", "aria-checked", p.fit);
    mark("#opt-setting", "aria-checked", p.setting || "auto");
    mark("#opt-transport", "aria-pressed", p.transport);
    mark("#opt-color", "aria-pressed", p.color);
    mark("#opt-when", "aria-checked", p.when);
    $("#opt-hour-wrap").hidden = p.when === "now";
    $("#opt-hour").value = String(p.hour);
    $("#opt-hours").value = String(p.hours);
    $("#opt-hours-out").textContent = `${p.hours} h`;
    $("#opt-trip").checked = p.trip;
  },
};

// ====================================== Botón flotante "Ver outfit"
const floating = $("#to-outfit");
let resultVisible = true;
let onOutfit = false;
export function setOutfitActive(active) {
  onOutfit = active;
  updateFloatingButton();
}
function updateFloatingButton() {
  floating.hidden = !(onOutfit && outfitView.result && !resultVisible);
}
if ("IntersectionObserver" in window) {
  new IntersectionObserver(([entry]) => {
    resultVisible = entry.isIntersecting;
    updateFloatingButton();
  }, { threshold: 0.05 }).observe($("#result"));
}
floating.addEventListener("click", () =>
  $("#result").scrollIntoView({ behavior: "smooth", block: "start" }));

