// Sección "Explorar outfits": tu estilo, tus favoritas, tus inspiraciones, marcas, completar un outfit
// y lo que te falta. Todo sale de tu armario y tus gustos, así que cambia en cuanto cambian ellos.

import { $, api, getOptions, h, storage, toast } from "./core.js";

const TABS = [
  { id: "estilo", label: "Mi estilo", icon: "✨" },
  { id: "favoritos", label: "Tus favoritos", icon: "♥" },
  { id: "inspiraciones", label: "Tus inspiraciones", icon: "🎨" },
  { id: "marcas", label: "Explorar marcas", icon: "🏷️" },
  { id: "completar", label: "Completar outfit", icon: "🧩" },
  { id: "faltan", label: "Lo que te falta", icon: "📋" },
];
const TAB_KEY = "exploreTab2";

// Partes del cuerpo de «Completar outfit» (las mismas que en el servidor).
const GROUPS = [
  { id: "arriba", label: "Partes de arriba", icon: "👕", slots: ["parte_superior", "capa_intermedia", "abrigo", "pieza_unica"] },
  { id: "abajo", label: "Partes de abajo", icon: "👖", slots: ["parte_inferior"] },
  { id: "calzado", label: "Calzado", icon: "👟", slots: ["calzado"] },
];
const SLOT_ICONS = { parte_superior: "👕", capa_intermedia: "🧶", abrigo: "🧥", parte_inferior: "👖", pieza_unica: "👗", calzado: "👟" };

// ------------------------------------------------------------ piezas comunes
function linksRow(links) {
  if (!links?.length) return null;
  const pill = (l) => h("a", { class: "shop-link", href: l.url, target: "_blank", rel: "noopener noreferrer" }, l.label, " ↗");
  const first = links.slice(0, 3);
  const rest = links.slice(3);
  return h("div", { class: "shop-links" }, h("span", { class: "muted small" }, "Buscar en:"), first.map(pill),
    rest.length ? h("details", { class: "more-links" }, h("summary", {}, `+${rest.length}`), h("div", {}, rest.map(pill))) : null);
}

function itemThumb(item, cls = "owned-thumb") {
  const d = item.details;
  return h("span", { class: cls, vars: { "--c": d.colors[0]?.hex || "#ddd" } },
    item.photos?.length ? h("img", { src: item.photos[0], alt: "", loading: "lazy" }) : d.icon);
}

function sourceBadge(res) {
  if (!res) return null;
  const label = res.source === "ia" ? "✨ Con IA" : res.source === "cache" ? "✨ Con IA (guardado)" : "⚙️ Por reglas";
  return h("span", { class: `src-badge ${res.source !== "reglas" ? "ai" : ""}`, title: res.model || "" }, label);
}

function articleCard(a) {
  return h("article", { class: "card article-card" },
    h("div", { class: "article-head" },
      h("span", { class: "item-swatch small", vars: { "--c": a.color?.hex || "#ddd" }, "aria-hidden": "true" }, SLOT_ICONS[a.slot] || "👜"),
      h("div", {},
        h("span", { class: "item-slot" }, a.slot_label, a.color ? ` · ${a.color.label}` : ""),
        h("strong", {}, a.name),
        h("span", { class: "muted small" }, ` ${a.price_label}`))),
    a.description ? h("p", { class: "small" }, a.description) : null,
    a.why ? h("p", { class: "muted small" }, "💡 ", a.why) : null,
    a.brands?.length ? h("p", { class: "small" }, "🛍️ Dónde encontrarla: ", h("strong", {}, a.brands.join(", "))) : null,
    linksRow(a.links));
}

function waiting(text) {
  return h("div", { class: "card ai-wait" }, h("span", { class: "spinner" }), text);
}

function notice(res) {
  return res?.notice ? h("p", { class: "warn-line small" }, res.notice) : null;
}

const BRAND_EXAMPLES = ["Marcas españolas de básicos de calidad", "Algo como Carhartt pero más barato",
  "Sastrería desenfadada para el trabajo", "Ropa de montaña que se pueda llevar en la ciudad", "Marcas sostenibles con colores tierra"];

// ================================================================== vista
export const exploreView = {
  started: false,
  catalog: null,
  options: null,
  profile: null,
  wardrobe: [],
  wardrobeSig: null,
  tab: TABS.some((t) => t.id === storage.get(TAB_KEY, "")) ? storage.get(TAB_KEY, "") : "estilo",
  error: null,
  loading: true,
  summary: null, summaryBusy: false,
  favFilter: "todas",
  brandPrices: null,
  brandsState: { similar: { result: null, busy: false, seen: [], round: 0 }, search: { query: "", result: null, busy: false, seen: [], round: 0 } },
  complete: { ids: new Set(), busy: false, result: null },
  gaps: null, gapsBusy: false,

  async enter() {
    if (!this.started) {
      this.started = true;
      this.renderTabs();
    }
    this.loading = true;
    this.render();
    try {
      const [catalog, options, profile, wardrobe] = await Promise.all([
        this.catalog || api("/explore/catalog"), getOptions(), api("/explore/profile"),
        api("/wardrobe/items").then((d) => d.items),
      ]);
      Object.assign(this, { catalog, options, profile, error: null });
      this.setWardrobe(wardrobe);
    } catch (err) {
      this.error = err.message;
    }
    this.loading = false;
    this.renderTabs();
    this.render();
  },

  /** Si el armario (o las favoritas) ha cambiado, lo calculado con él deja de valer. */
  setWardrobe(items) {
    this.wardrobe = items;
    const sig = items.map((i) => `${i.id}:${i.favorite ? 1 : 0}:${i.updated_at}`).join("|");
    if (sig !== this.wardrobeSig) {
      this.wardrobeSig = sig;
      this.invalidate();
      const ids = new Set(items.map((i) => i.id));
      this.complete.ids = new Set([...this.complete.ids].filter((id) => ids.has(id)));
      this.complete.result = null;
    }
  },

  /** Algo de tus gustos ha cambiado: se recalcula al volver a cada pestaña. */
  invalidate({ brands = true } = {}) {
    this.summary = null;
    this.gaps = null;
    if (brands && !this.brandsState.similar.busy) this.brandsState.similar = { result: null, busy: false, seen: [], round: 0 };
  },

  setTab(id) {
    this.tab = id;
    storage.set(TAB_KEY, id);
    this.renderTabs();
    this.render();
    $(`#ex-tabs [data-tab="${id}"]`)?.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
  },

  renderTabs() {
    $("#ex-tabs").replaceChildren(...TABS.map((t) => h("button", {
      type: "button", role: "tab", class: "tab", "aria-selected": String(this.tab === t.id), "data-tab": t.id,
      onclick: () => this.setTab(t.id),
    }, h("span", { "aria-hidden": "true" }, t.icon), t.label)));
  },

  render() {
    const main = $("#ex-main");
    if (this.error) {
      return main.replaceChildren(h("div", { class: "card error-card", role: "alert" }, h("span", {}, "⚠️"), h("p", {}, this.error)));
    }
    if (this.loading && !this.profile) {
      return main.replaceChildren(h("div", { class: "skeleton", style: { height: "320px" } }));
    }
    const views = { estilo: () => this.estilo(), favoritos: () => this.favoritos(), inspiraciones: () => this.inspiraciones(),
      marcas: () => this.marcas(), completar: () => this.completar(), faltan: () => this.faltan() };
    main.replaceChildren(views[this.tab]());
  },

  emptyWardrobe(text) {
    return h("div", { class: "card onboard" },
      h("span", { class: "big", "aria-hidden": "true" }, "👚"),
      h("div", {}, h("h2", {}, "Tu armario está vacío"), h("p", { class: "muted" }, text)),
      h("a", { class: "btn btn-primary", href: "#/armario" }, "Añadir prendas"));
  },

  // ------------------------------------------------------------ Mi estilo
  async loadSummary(refresh = false) {
    this.summaryBusy = true;
    this.render();
    try {
      this.summary = await api("/explore/ai/summary", { method: "POST", body: JSON.stringify({ refresh }) });
    } catch (err) {
      toast(err.message);
    }
    this.summaryBusy = false;
    if (this.tab === "estilo") this.render();
  },

  estilo() {
    if (!this.wardrobe.length) {
      return h("div", { class: "ex-stack" },
        this.emptyWardrobe("Añade tus prendas y la IA te dirá cuál es tu estilo, tus colores y tus marcas."),
        this.inspirationsCard());
    }
    if (!this.summary) {
      if (!this.summaryBusy) this.loadSummary();
      return h("div", { class: "ex-stack" }, waiting("La IA está analizando tu armario…"),
        h("div", { class: "skeleton", style: { height: "220px" } }));
    }
    const { stats, summary: s } = this.summary;
    const byName = new Map(this.wardrobe.map((i) => [i.details.name.toLowerCase(), i]));
    const signature = (s?.signature || []).map((n) => byName.get(n.toLowerCase())).filter(Boolean);
    return h("div", { class: `ex-stack ${this.summaryBusy ? "updating" : ""}` },
      h("section", { class: "card ms-hero" },
        h("div", { class: "row-between" }, h("span", { class: "eyebrow" }, "Tu estilo"), sourceBadge(this.summary)),
        h("h2", { class: "ms-title" }, s.title),
        h("p", {}, s.summary),
        notice(this.summary),
        h("div", { class: "ms-stats" },
          h("div", { class: "ms-stat" }, h("strong", {}, stats.total), h("span", {}, "prendas")),
          h("button", { type: "button", class: "ms-stat", onclick: () => this.setTab("favoritos") },
            h("strong", {}, stats.favorites), h("span", {}, "favoritas")),
          stats.groups.map((g) => h("div", { class: "ms-stat" }, h("strong", {}, g.count), h("span", {}, g.label.replace("Partes de ", "").toLowerCase())))),
        h("button", { type: "button", class: "link-btn small", disabled: this.summaryBusy, onclick: () => this.loadSummary(true) },
          this.summaryBusy ? "Actualizando…" : "↻ Volver a analizar")),

      h("section", { class: "card ex-card" },
        h("h2", {}, "Tus estilos"),
        s.styles.length ? h("ul", { class: "ms-styles" }, s.styles.map((st) => h("li", {},
          h("span", { class: "ms-emoji", "aria-hidden": "true" }, st.emoji),
          h("div", {}, h("strong", {}, st.label), st.why ? h("p", { class: "muted small" }, st.why) : null)))) : null,
        stats.styles.length ? h("div", { class: "ms-bars", "aria-label": "Peso de cada estilo" },
          stats.styles.map((st) => h("div", { class: "ms-bar" },
            h("span", {}, st.emoji, " ", st.label),
            h("span", { class: "meter" }, h("i", { style: { width: `${st.pct}%` } })),
            h("span", { class: "muted small" }, `${st.pct}%`)))) : null),

      signature.length ? h("section", { class: "card ex-card" },
        h("h2", {}, "Las prendas que te definen"),
        h("div", { class: "ms-signature" }, signature.map((i) => h("figure", {},
          itemThumb(i, "ms-photo"), h("figcaption", { class: "small" }, i.details.name))))) : null,

      stats.colors.length ? h("section", { class: "card ex-card" },
        h("h2", {}, "Tus colores"),
        h("div", { class: "ms-colors" }, stats.colors.map((c) => h("div", { class: "ms-color" },
          h("i", { vars: { "--c": c.hex }, "aria-hidden": "true" }), h("strong", {}, c.label), h("span", { class: "muted small" }, `${c.pct}%`)))),
        s.colors_note ? h("p", { class: "muted small" }, s.colors_note) : null) : null,

      h("section", { class: "card ex-card" },
        h("h2", {}, "Tus marcas"),
        stats.brands.length ? h("div", { class: "chips" }, stats.brands.map((b) =>
          h("span", { class: "chip static" }, b.name, h("span", { class: "chip-count" }, b.count))))
          : h("p", { class: "muted small" }, "Ninguna de tus prendas tiene marca todavía. Añádela al editar la prenda."),
        s.brands_note ? h("p", { class: "muted small" }, s.brands_note) : null,
        h("button", { type: "button", class: "link-btn small", onclick: () => this.setTab("marcas") }, "Descubrir marcas parecidas →")),

      s.tips.length ? h("section", { class: "card ex-card" },
        h("h2", {}, "Para sacarle más partido"),
        h("ul", { class: "ms-tips" }, s.tips.map((t) => h("li", {}, t)))) : null,

      this.inspirationsCard());
  },

  inspirationsCard() {
    const p = this.profile;
    const c = this.catalog;
    const bits = [
      ...p.styles.map((id) => c.styles.find((s) => s.id === id)?.label),
      ...p.brands.map((id) => c.brands.find((b) => b.id === id)?.name), ...p.custom_brands.map((b) => b.name),
      ...p.icons.map((id) => c.icons.find((i) => i.id === id)?.name), ...p.custom_icons.map((i) => i.name),
    ].filter(Boolean);
    return h("section", { class: "card ex-card" },
      h("h2", {}, "Tus inspiraciones"),
      bits.length ? h("div", { class: "chips" }, bits.slice(0, 12).map((b) => h("span", { class: "chip static small-chip" }, b)),
        bits.length > 12 ? h("span", { class: "muted small" }, `+${bits.length - 12}`) : null)
        : h("p", { class: "muted small" }, "Cuéntanos qué estilos, marcas y referentes te gustan: lo tendremos en cuenta en todas las recomendaciones."),
      h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: () => this.setTab("inspiraciones") },
        bits.length ? "Editar mis inspiraciones" : "Añadir inspiraciones"));
  },

  // ----------------------------------------------------------- Tus favoritos
  async toggleFavorite(item, tile) {
    const favorite = !item.favorite;
    item.favorite = favorite; // al momento; si falla, se deshace
    tile?.setAttribute("aria-pressed", String(favorite));
    this.updateFavCount();
    try {
      await api(`/wardrobe/items/${item.id}/favorite`, { method: "PUT", body: JSON.stringify({ favorite }) });
      this.setWardrobe([...this.wardrobe]);
      if (this.favFilter === "favoritas" && !favorite) this.render();
    } catch (err) {
      item.favorite = !favorite;
      tile?.setAttribute("aria-pressed", String(!favorite));
      this.updateFavCount();
      toast(err.message);
    }
  },

  updateFavCount() {
    const n = this.wardrobe.filter((i) => i.favorite).length;
    const el = $("#fav-count");
    if (el) el.textContent = n === 1 ? "1 favorita" : `${n} favoritas`;
  },

  favoritos() {
    if (!this.wardrobe.length) return this.emptyWardrobe("Cuando añadas prendas, podrás marcar aquí tus favoritas.");
    const o = this.options;
    const only = this.favFilter === "favoritas";
    const list = this.wardrobe.filter((i) => !only || i.favorite);
    const bySlot = o.slots.map((s) => ({ ...s, items: list.filter((i) => i.details.slot === s.id) })).filter((s) => s.items.length);
    const n = this.wardrobe.filter((i) => i.favorite).length;
    return h("div", { class: "ex-stack" },
      h("section", { class: "card ex-card" },
        h("h2", {}, "Tus prendas favoritas"),
        h("p", { class: "muted small" }, "Toca el corazón de las prendas que más te gustan o más te pones. Te las propondremos más a menudo en «¿Qué me pongo?» y las tendremos en cuenta al analizar tu estilo y al recomendarte."),
        h("div", { class: "row-between" },
          h("div", { class: "chips" }, [["todas", "Todas"], ["favoritas", "♥ Solo favoritas"]].map(([id, label]) =>
            h("button", { type: "button", class: "chip", "aria-pressed": String(this.favFilter === id),
              onclick: () => { this.favFilter = id; this.render(); } }, label))),
          h("span", { id: "fav-count", class: "muted small" }, n === 1 ? "1 favorita" : `${n} favoritas`))),
      bySlot.length ? bySlot.map((s) => h("section", { class: "fav-section" },
        h("h3", { class: "wd-slot-title" }, s.label),
        h("ul", { class: "fav-grid" }, s.items.map((item) => {
          const tile = h("button", { type: "button", class: "fav-tile", "aria-pressed": String(item.favorite),
            "aria-label": `${item.details.name}: ${item.favorite ? "quitar de" : "añadir a"} favoritas` },
          itemThumb(item, "fav-photo"),
          h("span", { class: "fav-heart", "aria-hidden": "true" }),
          h("span", { class: "fav-name" }, item.details.brand ? h("strong", {}, item.details.brand) : null, item.details.name));
          tile.addEventListener("click", () => this.toggleFavorite(item, tile));
          return h("li", {}, tile);
        }))))
        : h("p", { class: "muted" }, "Aún no tienes favoritas. Toca «Todas» y marca las que más te gusten."));
  },

  // ---------------------------------------------------------- Explorar marcas
  brandCard(b) {
    const fav = b.in_catalog ? this.profile.brands.includes(b.id) : this.profile.custom_brands.some((c) => c.name === b.name);
    return h("article", { class: "card brand-card" },
      h("div", { class: "brand-head" },
        h("span", { class: "brand-logo", "aria-hidden": "true" }, b.name.replace(/[^A-Za-z0-9&]/g, "").slice(0, 2).toUpperCase()),
        h("div", {}, h("strong", {}, b.name), h("span", { class: "muted small" }, ` ${b.price_label}`, b.sustainable ? " · 🌱 Sostenible" : ""))),
      b.similar_to ? h("span", { class: "badge badge-live" }, `Parecida a ${b.similar_to}`) : null,
      b.styles.length ? h("div", { class: "chips" }, b.styles.map((s) => h("span", { class: "chip static small-chip" }, s.label))) : null,
      b.why ? h("p", { class: "small" }, b.why) : null,
      b.in_catalog ? null : h("p", { class: "muted tiny-text" }, "✨ Sugerida por la IA: compruébala antes de comprar"),
      h("div", { class: "brand-actions" },
        h("a", { class: "btn btn-ghost btn-small", href: b.url || b.search_url, target: "_blank", rel: "noopener noreferrer" },
          b.url ? "Visitar web ↗" : "Buscarla ↗"),
        h("button", { type: "button", class: "btn btn-small " + (fav ? "btn-ghost" : "btn-primary"), onclick: async () => {
          const p = structuredClone(this.profile);
          if (b.in_catalog) p.brands = fav ? p.brands.filter((x) => x !== b.id) : [...p.brands, b.id];
          else p.custom_brands = fav ? p.custom_brands.filter((x) => x.name !== b.name)
            : [...p.custom_brands, { name: b.name, styles: b.styles.map((x) => x.id), description: b.why, source: "ia" }];
          await this.saveProfile(p, { quiet: true });
          toast(fav ? "Quitada de tus marcas favoritas" : "Añadida a tus marcas favoritas");
        } }, fav ? "♥ En tus marcas" : "♡ Me gusta")));
  },

  shopCard(s) {
    return h("a", { class: "card shop-card", href: s.url || s.search_url, target: "_blank", rel: "noopener noreferrer" },
      h("div", { class: "row-between" },
        h("strong", {}, s.name, " ↗"),
        h("span", { class: "muted small" }, s.price_label)),
      h("span", { class: "badge" }, s.kind_label || "Tienda online"),
      s.why ? h("p", { class: "small muted" }, s.why) : null);
  },

  /** Pide marcas. `more`: otras distintas a las ya vistas (las de ahora pasan a «vistas»). */
  async runBrands(kind, more = false) {
    const st = this.brandsState[kind];
    if (kind === "search" && st.query.trim().length < 3) return toast("Cuéntanos qué tipo de marcas buscas");
    if (more && st.result) st.seen = [...st.seen, ...st.result.brands.map((b) => b.name), ...st.result.shops.map((s) => s.name)];
    if (!more) st.seen = [];
    st.busy = true;
    this.render();
    try {
      st.result = await api("/explore/ai/brand-explore", { method: "POST", body: JSON.stringify({
        query: kind === "search" ? st.query.trim() : null, prices: this.brandPrices, exclude: st.seen.slice(-150) }) });
      st.round = more ? st.round + 1 : 1;
    } catch (err) {
      toast(err.message);
    }
    st.busy = false;
    if (this.tab === "marcas") this.render();
    if (kind === "search" || more) $(`#brands-${kind}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  },

  brandResults(kind) {
    const st = this.brandsState[kind];
    const r = st.result;
    if (!r) return st.busy ? waiting("La IA está buscando marcas para ti… puede tardar unos segundos.") : null;
    const seenCount = st.seen.length;
    return h("section", { id: `brands-${kind}`, class: `ex-stack ${st.busy ? "updating" : ""}` },
      h("div", { class: "row-between" }, h("p", { class: "small" }, r.intro || ""), sourceBadge(r)),
      notice(r),
      r.brands.length ? h("div", { class: "brand-grid" }, r.brands.map((b) => this.brandCard(b)))
        : h("p", { class: "muted" }, "No hemos encontrado más marcas con ese precio. Prueba con otro precio o empieza de nuevo."),
      r.shops.length ? h("h3", { class: "subhead" }, "🛍️ Tiendas online donde encontrarlas") : null,
      r.shops.length ? h("div", { class: "shop-grid" }, r.shops.map((s) => this.shopCard(s))) : null,
      h("div", { class: "flow-actions" },
        h("button", { type: "button", class: "btn btn-primary", disabled: st.busy, onclick: () => this.runBrands(kind, true) },
          st.busy ? "Buscando…" : "↻ Otras marcas"),
        seenCount ? h("button", { type: "button", class: "link-btn small", disabled: st.busy, onclick: () => this.runBrands(kind, false) },
          "Empezar de nuevo") : null),
      seenCount ? h("p", { class: "muted tiny-text" }, `Ya has visto ${seenCount}: no te las volveremos a recomendar en esta búsqueda.`) : null);
  },

  setBrandPrices(prices) {
    this.brandPrices = prices;
    storage.set("brandPrices", prices);
    this.brandsState.similar = { result: null, busy: false, seen: [], round: 0 };
    this.brandsState.search.result = null;
    this.brandsState.search.seen = [];
    this.render();
  },

  marcas() {
    if (!this.brandPrices) this.brandPrices = storage.get("brandPrices", null) || [...this.profile.budget];
    const sim = this.brandsState.similar;
    const s = this.brandsState.search;
    if (!sim.result && !sim.busy) this.runBrands("similar");
    const p = this.brandPrices;
    const PRICES = [[1, "€", "Económico"], [2, "€€", "Precio medio"], [3, "€€€", "Premium"]];
    const input = h("textarea", { rows: 2, maxlength: 300, "aria-label": "Qué marcas buscas",
      placeholder: "p. ej. «marcas de punto de calidad, sencillas, que no sean muy caras»" }, s.query);
    input.addEventListener("input", () => { s.query = input.value; });
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); this.runBrands("search"); } });
    return h("div", { class: "ex-stack" },
      h("section", { class: "card ex-card" },
        h("h2", {}, "¿Qué precio buscas?"),
        h("div", { class: "chips" },
          h("button", { type: "button", class: "chip", "aria-pressed": String(!p.length), onclick: () => this.setBrandPrices([]) }, "Cualquiera"),
          PRICES.map(([id, sym, label]) => h("button", { type: "button", class: "chip", "aria-pressed": String(p.includes(id)),
            onclick: () => this.setBrandPrices(p.includes(id) ? p.filter((x) => x !== id) : [...p, id].sort()) },
          h("strong", {}, sym), " ", label))),
        h("p", { class: "muted tiny-text" }, "€ hasta ~30 € por prenda básica · €€ ~30-100 € · €€€ más de 100 €. Orientativo.")),
      h("section", { class: "ex-stack" },
        h("h2", { class: "ex-title" }, "Parecidas a las tuyas"),
        h("p", { class: "muted small" }, "Marcas que se parecen a las de tu armario y a tus favoritas, y tiendas online donde encontrarlas."),
        this.brandResults("similar")),
      h("section", { class: "card ex-card ai-ask" },
        h("h2", {}, "Descubre marcas nuevas"),
        h("p", { class: "muted small" }, "Escribe con tus palabras qué buscas y la IA te recomendará marcas y tiendas que seguramente no conoces, en el precio que has elegido."),
        input,
        h("div", { class: "chips" }, BRAND_EXAMPLES.map((ex) => h("button", { type: "button", class: "chip small-chip",
          onclick: () => { s.query = ex; this.runBrands("search"); } }, ex))),
        h("button", { type: "button", class: "btn btn-primary", disabled: s.busy, onclick: () => this.runBrands("search") },
          s.busy ? "Buscando…" : "Buscar marcas")),
      this.brandResults("search"));
  },

  // ------------------------------------------------------- Completar outfit
  completar() {
    if (!this.wardrobe.length) return this.emptyWardrobe("Añade prendas para poder completar tus outfits.");
    const c = this.complete;
    const groupOf = (item) => GROUPS.find((g) => g.slots.includes(item.details.slot))?.id;
    const chosen = this.wardrobe.filter((i) => c.ids.has(i.id));
    const filled = new Set(chosen.map(groupOf));
    if (chosen.some((i) => i.details.slot === "pieza_unica")) filled.add("abajo"); // un vestido cubre arriba y abajo
    const ready = filled.size >= 2;
    const toggle = (item) => {
      c.ids.has(item.id) ? c.ids.delete(item.id) : c.ids.add(item.id);
      c.result = null;
      this.render();
    };
    return h("div", { class: "ex-stack" },
      h("section", { class: "card ex-card" },
        h("h2", {}, "¿Qué te vas a poner?"),
        h("p", { class: "muted small" }, "Elige una o varias prendas de tu armario en al menos dos de las tres partes. Te diremos qué prenda le falta al outfit y dónde encontrarla.")),
      GROUPS.map((g) => {
        const items = this.wardrobe.filter((i) => groupOf(i) === g.id);
        const n = chosen.filter((i) => groupOf(i) === g.id).length;
        return h("section", { class: "card ex-card cp-group" },
          h("div", { class: "row-between" },
            h("h3", {}, h("span", { "aria-hidden": "true" }, g.icon, " "), g.label),
            h("span", { class: `badge ${n ? "badge-live" : ""}` }, n ? `${n} elegida${n > 1 ? "s" : ""}` : "Opcional")),
          items.length ? h("ul", { class: "pick-grid" }, items.map((item) => h("li", {},
            h("button", { type: "button", class: "pick", "aria-pressed": String(c.ids.has(item.id)), onclick: () => toggle(item) },
              itemThumb(item), h("span", {}, item.details.name)))))
            : h("p", { class: "muted small" }, "No tienes prendas de este tipo en tu armario."));
      }),
      h("div", { class: "sticky-save" },
        h("p", { class: "small cp-status" }, ready ? "✓ Listo para enviar" : `Elige prendas en ${2 - filled.size} parte${filled.size === 1 ? "" : "s"} más`),
        h("button", { type: "button", class: "btn btn-primary btn-block cp-send", disabled: !ready || c.busy, onclick: () => this.runComplete() },
          c.busy ? "La IA está pensando…" : "Enviar")),
      c.busy && !c.result ? waiting("Buscando lo que mejor combina con tus prendas…") : null,
      c.result ? h("section", { id: "cp-result", class: `ex-stack ${c.busy ? "updating" : ""}` },
        h("div", { class: "row-between" }, h("h2", { class: "ex-title" }, "Para completarlo"), sourceBadge(c.result)),
        notice(c.result),
        c.result.missing.length ? h("p", { class: "small" }, "Te falta: ", h("strong", {}, c.result.missing.join(" y ").toLowerCase())) : null,
        c.result.intro ? h("p", {}, c.result.intro) : null,
        h("div", { class: "article-grid" }, c.result.articles.map(articleCard))) : null);
  },

  async runComplete() {
    const c = this.complete;
    c.busy = true;
    this.render();
    try {
      c.result = await api("/explore/ai/complete", { method: "POST", body: JSON.stringify({ item_ids: [...c.ids] }) });
    } catch (err) {
      toast(err.message);
    }
    c.busy = false;
    this.render();
    $("#cp-result")?.scrollIntoView({ behavior: "smooth", block: "start" });
  },

  // ------------------------------------------------------- Lo que te falta
  async loadGaps(refresh = false) {
    this.gapsBusy = true;
    this.render();
    try {
      this.gaps = await api("/explore/ai/gaps", { method: "POST", body: JSON.stringify({ refresh }) });
    } catch (err) {
      toast(err.message);
    }
    this.gapsBusy = false;
    if (this.tab === "faltan") this.render();
  },

  faltan() {
    if (!this.gaps) {
      if (!this.gapsBusy) this.loadGaps();
      return h("div", { class: "ex-stack" }, waiting("La IA está revisando tu armario…"), h("div", { class: "skeleton", style: { height: "220px" } }));
    }
    const g = this.gaps;
    return h("div", { class: `ex-stack ${this.gapsBusy ? "updating" : ""}` },
      h("section", { class: "card ex-card" },
        h("div", { class: "row-between" }, h("h2", {}, "Ideas para completar tu armario"), sourceBadge(g)),
        h("p", { class: "muted small" }, this.wardrobe.length
          ? `Hemos revisado tus ${this.wardrobe.length} prendas: estas te darían más variedad y combinan con lo que ya tienes.`
          : "Tu armario está vacío: estos básicos son un buen punto de partida."),
        notice(g),
        g.intro ? h("p", {}, g.intro) : null,
        h("button", { type: "button", class: "link-btn small", disabled: this.gapsBusy, onclick: () => this.loadGaps(true) },
          this.gapsBusy ? "Pensando…" : "↻ Otras ideas")),
      g.articles.length ? h("div", { class: "article-grid" }, g.articles.map(articleCard))
        : h("p", { class: "muted" }, "No hemos encontrado nada que te falte. ¡Tienes un armario muy completo!"));
  },

  // ----------------------------------------------------- Tus inspiraciones
  inspiraciones() {
    const draft = structuredClone(this.profile);
    const c = this.catalog;
    const toggle = (list, value, btn) => {
      const i = list.indexOf(value);
      i >= 0 ? list.splice(i, 1) : list.push(value);
      btn.setAttribute("aria-pressed", String(i < 0));
    };

    const styleCards = h("div", { class: "style-grid" }, c.styles.map((s) => {
      const btn = h("button", { type: "button", class: "style-card", "aria-pressed": String(draft.styles.includes(s.id)) },
        h("span", { class: "style-emoji", "aria-hidden": "true" }, s.emoji),
        h("strong", {}, s.label),
        h("span", { class: "small muted" }, s.description),
        h("span", { class: "dots" }, s.palette.slice(0, 5).map((hex) => h("i", { vars: { "--c": hex } }))));
      btn.addEventListener("click", () => toggle(draft.styles, s.id, btn));
      return btn;
    }));

    const styleLabel = (id) => c.styles.find((x) => x.id === id)?.label || id;
    const SOURCE_LABELS = { wikipedia: "📖 Wikipedia", ia: "✨ Según la IA (compruébalo)", "wikipedia+ia": "📖 Wikipedia + ✨ IA",
      palabras_clave: "📖 Wikipedia", web: "🌐 Su web", "web+ia": "🌐 Su web + ✨ IA", wikidata: "📖 Wikidata",
      "wikidata+ia": "📖 Wikidata + ✨ IA", usuario: "✍️ Lo has indicado tú" };

    /** Tarjeta de algo añadido a mano: lo que hemos averiguado y estilos editables. */
    const customCard = (entry, list, rerender, kind) => {
      const addStyle = h("select", { "aria-label": "Añadir estilo" }, h("option", { value: "" }, "＋ estilo"),
        c.styles.filter((s) => !entry.styles.includes(s.id)).map((s) => h("option", { value: s.id }, s.label)));
      addStyle.addEventListener("change", () => {
        if (addStyle.value) { entry.styles = [...entry.styles, addStyle.value].slice(0, 4); entry.source = entry.source === "usuario" ? "usuario" : entry.source; rerender(); }
      });
      return h("div", { class: `custom-card ${entry.loading ? "updating" : ""}` },
        h("div", { class: "row-between" },
          h("strong", {}, entry.name,
            kind === "brand" && entry.price ? h("span", { class: "muted small" }, ` · ${"€".repeat(entry.price)}`) : null,
            entry.sustainable ? h("span", { class: "muted small" }, " · 🌱") : null),
          h("span", { class: "custom-actions" },
            h("button", { type: "button", class: "link-btn tiny-text danger", onclick: () => {
              list.splice(list.indexOf(entry), 1);
              openDetail[kind] = null;
              rerender();
            } }, "Quitar"),
            h("button", { type: "button", class: "chip-x", "aria-label": "Cerrar detalles",
              onclick: () => { openDetail[kind] = null; rerender(); } }, "✕"))),
        entry.loading
          ? h("p", { class: "muted small" }, h("span", { class: "spinner tiny", "aria-hidden": "true" }), " Buscando información…")
          : h("p", { class: "small" }, entry.description || (kind === "brand"
            ? "No hemos encontrado información de esta marca. Elige tú sus estilos para que la tengamos en cuenta."
            : "No hemos encontrado información de esta persona. Elige tú su estilo.")),
        entry.loading ? null : h("div", { class: "chips" },
          entry.styles.map((sid) => h("span", { class: "chip static small-chip" }, styleLabel(sid),
            h("button", { type: "button", class: "chip-x", "aria-label": `Quitar estilo ${styleLabel(sid)}`,
              onclick: () => { entry.styles = entry.styles.filter((x) => x !== sid); rerender(); } }, "✕"))),
          entry.styles.length < 4 ? addStyle : null),
        !entry.loading && entry.source === "usuario" ? (() => {
          const url = h("input", { type: "url", "aria-label": `Enlace de ${entry.name}`,
            placeholder: kind === "brand" ? "¿Conoces su web? Pégala: https://…" : "¿Tiene web, canal de YouTube…? Pega el enlace: https://…" });
          const go = () => {
            if (!/^https?:\/\//.test(url.value.trim())) return toast("Pega la dirección completa, empezando por https://");
            enrichEntry(kind, entry, rerender, url.value.trim());
          };
          url.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
          return h("div", { class: "inline-add" }, url, h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: go }, "Buscar"));
        })() : null,
        entry.loading ? null : h("p", { class: "muted tiny-text" }, SOURCE_LABELS[entry.source] || "",
          entry.wiki_url ? h("a", { href: entry.wiki_url, target: "_blank", rel: "noopener noreferrer" }, " · ver ↗") : null,
          " · ", h("button", { type: "button", class: "link-btn tiny-text", onclick: () => {
            // Empezamos de cero: descarta lo encontrado antes (por si era de otra cosa).
            Object.assign(entry, { description: "", source: "usuario", styles: [], price: null, sustainable: false, wiki_url: null });
            enrichEntry(kind, entry, rerender);
          } }, "↻ Buscar de nuevo")));
    };

    // Las marcas/personas añadidas a mano se ven como una etiqueta más; sus detalles, al tocarla.
    const openDetail = { brand: null, icon: null };
    const customChip = (entry, kind, rerender) => {
      const open = openDetail[kind] === entry;
      return h("button", { type: "button", class: `chip custom-chip ${open ? "open" : ""}`, "aria-pressed": "true",
        "aria-expanded": String(open), title: entry.description || "Toca para ver y editar sus detalles",
        onclick: () => { openDetail[kind] = open ? null : entry; rerender(); } },
      entry.name,
      entry.loading ? h("span", { class: "spinner tiny", "aria-label": "Buscando información" })
        : h("span", { class: "chip-info", "aria-hidden": "true" }, entry.source === "usuario" && !entry.styles.length ? "?" : "i"));
    };

    /** Investiga una entrada (su web, Wikipedia + IA) y la actualiza al llegar la respuesta. */
    const enrichEntry = async (kind, entry, rerender, url = null, list = null) => {
      entry.loading = true;
      rerender();
      try {
        const info = await api("/explore/enrich", { method: "POST", body: JSON.stringify({ kind, name: entry.name, url }) });
        if (info.catalog_id && list) {
          list.splice(list.indexOf(entry), 1);
          if (openDetail[kind] === entry) openDetail[kind] = null;
          const target = kind === "brand" ? draft.brands : draft.icons;
          if (!target.includes(info.catalog_id)) target.push(info.catalog_id);
          toast(`«${info.name}» ya estaba en el catálogo: la hemos marcado arriba`);
        } else if (info.found) {
          Object.assign(entry, {
            description: info.description, source: info.source,
            styles: [...new Set([...entry.styles, ...info.styles.map((x) => x.id)])].slice(0, 4),
            price: info.price, sustainable: info.sustainable, wiki_url: info.wiki_url,
          });
        } else if (url) {
          toast(kind === "brand" ? "No hemos podido leer esa web (o no parece de moda). Elige tú sus estilos."
            : "No hemos podido leer ese enlace (Instagram y TikTok no dejan leer sus perfiles). Elige tú su estilo.");
        }
      } catch (err) {
        toast(err.message);
      }
      delete entry.loading;
      rerender();
    };

    /** Añadir a mano: se investiga (Wikipedia + IA) y se actualiza al llegar la respuesta. */
    const addCustom = async (kind, name, list, rerender, extraStyle) => {
      name = name.trim();
      if (name.length < 2) return;
      if (list.some((x) => x.name.toLowerCase() === name.toLowerCase())) return toast(`«${name}» ya está en tus añadidas`);
      const entry = { name, styles: extraStyle ? [extraStyle] : [], description: "", source: "usuario" };
      list.push(entry);
      await enrichEntry(kind, entry, rerender, null, list);
    };

    // Marcas: buscador + chips plegables
    const SHOWN = 30;
    let brandsOpen = false;
    const brandList = c.brands; // marcas y también tiendas (ASOS, Zalando, Vinted…)
    const KIND_TAGS = { multimarca: "Tienda", segunda_mano: "2ª mano" };
    const brandChips = h("div", { class: "chips" });
    const brandMore = h("button", { type: "button", class: "link-btn" });
    const customBrands = h("div", { class: "custom-list" });
    const search = h("input", { type: "search", placeholder: `Buscar entre ${brandList.length} marcas…`, "aria-label": "Buscar marca" });
    const renderBrands = () => {
      const q = search.value.trim().toLowerCase();
      const matching = brandList.filter((b) => !q || b.name.toLowerCase().includes(q))
        .sort((a, b) => draft.brands.includes(b.id) - draft.brands.includes(a.id));
      const visible = q || brandsOpen ? matching : matching.slice(0, Math.max(SHOWN, draft.brands.length));
      const customs = draft.custom_brands.filter((cb) => !q || cb.name.toLowerCase().includes(q));
      brandChips.replaceChildren(...customs.map((cb) => customChip(cb, "brand", renderBrands)), ...visible.map((b) => {
        const btn = h("button", { type: "button", class: "chip", "aria-pressed": String(draft.brands.includes(b.id)),
          title: `${b.price_label}${b.styles.length ? " · " + b.styles.map((x) => x.label).join(", ") : ""}` },
        b.name, KIND_TAGS[b.kind] ? h("span", { class: "kind-tag" }, KIND_TAGS[b.kind]) : null);
        btn.addEventListener("click", () => toggle(draft.brands, b.id, btn));
        return btn;
      }));
      brandMore.hidden = Boolean(q) || matching.length <= SHOWN;
      brandMore.textContent = brandsOpen ? "Ver menos" : `Ver todas (${matching.length})`;
      const openBrand = draft.custom_brands.includes(openDetail.brand) ? openDetail.brand : null;
      customBrands.replaceChildren(...(openBrand ? [customCard(openBrand, draft.custom_brands, renderBrands, "brand")] : []));
    };
    brandMore.addEventListener("click", () => { brandsOpen = !brandsOpen; renderBrands(); });
    search.addEventListener("input", renderBrands);
    const customBrand = h("input", { type: "text", placeholder: "¿No está? Escríbela y la buscamos", "aria-label": "Otra marca" });
    const addBrand = () => { addCustom("brand", customBrand.value, draft.custom_brands, renderBrands); customBrand.value = ""; };
    customBrand.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addBrand(); } });
    renderBrands();

    // Referentes: filtros + buscador + chips plegables
    const ICON_FILTERS = [["todos", "Todos"], ["influencer", "Influencers"], ["famoso", "Famosos"], ["icono", "Iconos"], ["es", "De España"]];
    let iconFilter = "todos";
    let iconsOpen = false;
    const iconChips = h("div", { class: "chips" });
    const iconMore = h("button", { type: "button", class: "link-btn" });
    const customIcons = h("div", { class: "custom-list" });
    const iconSearch = h("input", { type: "search", placeholder: `Buscar entre ${c.icons.length} referentes…`, "aria-label": "Buscar referente" });
    const iconTabs = h("div", { class: "segmented small-seg", role: "radiogroup", "aria-label": "Tipo de referente" });
    const renderIcons = () => {
      const q = iconSearch.value.trim().toLowerCase();
      iconTabs.replaceChildren(...ICON_FILTERS.map(([id, label]) => h("button", { type: "button", role: "radio",
        "aria-checked": String(iconFilter === id), onclick: () => { iconFilter = id; renderIcons(); } }, label)));
      const matching = c.icons.filter((i) => (!q || i.name.toLowerCase().includes(q))
        && (iconFilter === "todos" || (iconFilter === "es" ? i.spanish : i.kind === iconFilter)))
        .sort((a, b) => draft.icons.includes(b.id) - draft.icons.includes(a.id));
      const visible = q || iconsOpen ? matching : matching.slice(0, Math.max(SHOWN, draft.icons.length));
      const customs = draft.custom_icons.filter((ci) => !q || ci.name.toLowerCase().includes(q));
      iconChips.replaceChildren(...customs.map((ci) => customChip(ci, "icon", renderIcons)), ...visible.map((i) => {
        const btn = h("button", { type: "button", class: "chip", "aria-pressed": String(draft.icons.includes(i.id)),
          title: i.styles.map(styleLabel).join(" · ") }, i.spanish ? h("span", { class: "es-tag", title: "De España" }, "ES") : null, i.name);
        btn.addEventListener("click", () => toggle(draft.icons, i.id, btn));
        return btn;
      }));
      iconMore.hidden = Boolean(q) || matching.length <= SHOWN;
      iconMore.textContent = iconsOpen ? "Ver menos" : `Ver todos (${matching.length})`;
      const openIcon = draft.custom_icons.includes(openDetail.icon) ? openDetail.icon : null;
      customIcons.replaceChildren(...(openIcon ? [customCard(openIcon, draft.custom_icons, renderIcons, "icon")] : []));
    };
    iconMore.addEventListener("click", () => { iconsOpen = !iconsOpen; renderIcons(); });
    iconSearch.addEventListener("input", renderIcons);
    renderIcons();
    const iconName = h("input", { type: "text", placeholder: "Otra persona: escríbela y la buscamos", "aria-label": "Nombre del referente" });
    const iconStyle = h("select", { "aria-label": "Su estilo (opcional)" }, h("option", { value: "" }, "Su estilo (opcional)…"),
      c.styles.map((s) => h("option", { value: s.id }, s.label)));
    const addIcon = () => {
      addCustom("icon", iconName.value, draft.custom_icons, renderIcons, iconStyle.value || null);
      iconName.value = "";
      iconStyle.value = "";
    };
    iconName.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addIcon(); } });

    const multi = (values, items) => h("div", { class: "chips" }, items.map((it) => {
      const btn = h("button", { type: "button", class: "chip", "aria-pressed": String(values.includes(it.id)) }, it.label);
      btn.addEventListener("click", () => toggle(values, it.id, btn));
      return btn;
    }));
    const fitSeg = h("div", { class: "segmented", role: "radiogroup", "aria-label": "Tipo de prendas" },
      this.options.fits.map((f) => {
        const btn = h("button", { type: "button", role: "radio", "aria-checked": String(draft.fit === f.id) }, f.label);
        btn.addEventListener("click", () => {
          draft.fit = f.id;
          fitSeg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", String(x === btn)));
        });
        return btn;
      }));
    const check = (key, label) => h("label", { class: "check" },
      h("input", { type: "checkbox", checked: draft[key], onchange: (e) => { draft[key] = e.target.checked; } }), h("span", {}, label));

    const inspiration = h("textarea", { rows: 3, maxlength: 500,
      placeholder: "p. ej. «me encanta el street style de Copenhague, la estética de las pelis de los 90 y los colores tierra»" },
    draft.inspiration || "");
    inspiration.addEventListener("input", () => { draft.inspiration = inspiration.value; });

    return h("div", { class: "ex-stack" },
      h("p", { class: "muted small" }, "Lo que elijas aquí se tiene en cuenta en todo: el outfit de cada día, el análisis de tu estilo, las marcas y las prendas que te recomendamos."),
      h("section", { class: "card ex-card" },
        h("h2", {}, "Con tus palabras"),
        h("p", { class: "muted small" }, "¿Qué te inspira? Ciudades, épocas, películas, cuentas que sigues…"),
        inspiration),
      h("section", { class: "card ex-card" },
        h("h2", {}, "Estilos y corrientes que te gustan"), h("p", { class: "muted small" }, "Elige todos los que quieras."), styleCards),
      h("section", { class: "card ex-card" },
        h("h2", {}, "Tus marcas favoritas"), search, brandChips, brandMore,
        h("div", { class: "inline-add" }, customBrand, h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: addBrand }, "Añadir")),
        customBrands),
      h("section", { class: "card ex-card" },
        h("h2", {}, "Referentes de estilo"),
        h("p", { class: "muted small" }, "Influencers, famosos e iconos cuyo estilo te inspira. Si no está quien buscas, añádelo: buscaremos quién es y su estilo."),
        iconTabs, iconSearch, iconChips, iconMore,
        h("div", { class: "inline-add" }, iconName, iconStyle, h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: addIcon }, "Añadir")),
        customIcons),
      h("section", { class: "card ex-card" },
        h("h2", {}, "Preferencias"),
        h("fieldset", { class: "field" }, h("legend", {}, "Presupuesto"), multi(draft.budget, c.prices)),
        h("fieldset", { class: "field" }, h("legend", {}, "Tipo de prendas"), fitSeg),
        h("div", { class: "checks-row" }, check("sustainable", "🌱 Prefiero marcas sostenibles"), check("secondhand", "♻️ Me interesa la segunda mano"))),
      h("div", { class: "sticky-save" },
        h("button", { type: "button", class: "btn btn-primary btn-block", onclick: () => {
          if ([...draft.custom_brands, ...draft.custom_icons].some((x) => x.loading)) return toast("Espera un momento: estamos buscando información");
          this.saveProfile(draft);
        } }, "Guardar mis inspiraciones")));
  },

  async saveProfile(profile, { quiet = false } = {}) {
    try {
      this.profile = await api("/explore/profile", { method: "PUT", body: JSON.stringify(profile) });
      // Tus gustos han cambiado: se recalculan estilo e ideas (y las marcas, salvo al darle a «Me gusta»).
      this.invalidate({ brands: !quiet });
      this.complete.result = null;
      if (!quiet) {
        toast("Inspiraciones guardadas: las tendremos en cuenta en tus recomendaciones");
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
      this.render();
    } catch (err) {
      toast(err.message);
    }
  },
};
