// Sección "Explorar outfits": ideas, completar un look, marcas, básicos y perfil de estilo.

import { $, api, getOptions, h, storage, toast } from "./core.js";

const TABS = [
  { id: "para_ti", label: "Para ti", icon: "✨" },
  { id: "asistente", label: "Asistente", icon: "🤖" },
  { id: "completar", label: "Completar un look", icon: "🧩" },
  { id: "marcas", label: "Marcas", icon: "🏷️" },
  { id: "faltan", label: "Lo que te falta", icon: "📋" },
  { id: "estilo", label: "Mi estilo", icon: "🎨" },
];

// ------------------------------------------------------------ piezas comunes
function linksRow(links) {
  if (!links?.length) return null;
  const pill = (l) => h("a", { class: "shop-link", href: l.url, target: "_blank", rel: "noopener noreferrer" }, l.label, " ↗");
  const first = links.slice(0, 3);
  const rest = links.slice(3);
  return h("div", { class: "shop-links" }, h("span", { class: "muted small" }, "Buscar en:"), first.map(pill),
    rest.length ? h("details", { class: "more-links" }, h("summary", {}, `+${rest.length}`), h("div", {}, rest.map(pill))) : null);
}

function swatch(color, icon) {
  return h("span", { class: "item-swatch small", vars: { "--c": color?.hex || "#ddd" }, "aria-hidden": "true" }, icon);
}

function ownedThumb(item) {
  const d = item.details;
  return h("span", { class: "owned-thumb", vars: { "--c": d.colors[0]?.hex || "#ddd" } },
    item.photos?.length ? h("img", { src: item.photos[0], alt: "" }) : d.icon);
}

/** Tarjeta de un look: lo que ya llevas + lo que te proponemos. */
function lookCard(plan, { title, reason } = {}) {
  const pieces = [
    ...plan.base.map((b) => h("li", { class: "look-piece mine" },
      b.photo ? h("span", { class: "owned-thumb", vars: { "--c": b.color?.hex || "#ddd" } }, h("img", { src: b.photo, alt: "" })) : swatch(b.color, b.icon),
      h("div", {},
        h("span", { class: "item-slot" }, b.slot_label),
        h("strong", {}, b.name),
        h("span", { class: "badge badge-live" }, b.item_id ? "Tu prenda" : "Tu elección")))),
    ...plan.suggestions.map((s) => h("li", { class: `look-piece ${s.use_owned ? "mine" : ""}` },
      s.use_owned && s.owned[0] ? ownedThumb(s.owned[0]) : swatch(s.color, s.icon),
      h("div", {},
        h("span", { class: "item-slot" }, s.slot_label),
        h("strong", {}, s.use_owned ? s.owned[0].details.name : s.article),
        s.use_owned
          ? h("span", { class: "badge badge-live" }, "Ya la tienes")
          : s.owned.length
            ? h("span", { class: "owned-hint" }, "O usa tu ", h("strong", {}, s.owned[0].details.name.toLowerCase()))
            : null,
        h("p", { class: "muted small" }, s.reason),
        s.use_owned ? null : linksRow(s.links)))),
  ];
  return h("article", { class: "card look-card" },
    h("div", { class: "look-head" },
      h("span", { class: "look-emoji", "aria-hidden": "true" }, plan.style.emoji),
      h("div", {},
        h("h3", {}, title || `Look ${plan.style.label.toLowerCase()}`),
        reason ? h("p", { class: "muted small" }, reason) : null)),
    h("ul", { class: "look-pieces" }, pieces),
    plan.accessories.length ? h("p", { class: "look-acc" }, "👜 Complementos: ", plan.accessories.join(" · ")) : null,
    plan.palette.length ? h("div", { class: "palette mini", role: "img", "aria-label": `Colores: ${plan.palette.map((c) => c.label).join(", ")}` },
      plan.palette.map((c) => h("i", { vars: { "--c": c.hex }, title: c.label }))) : null,
    plan.tips.length ? h("p", { class: "muted small" }, "💡 ", plan.tips.join(" ")) : null);
}

// ------------------------------------------------------------ IA
const AI_EXAMPLES = ["Algo para una boda de invierno", "Quiero un estilo más old money", "Básicos de calidad para entretiempo",
  "Ropa cómoda pero arreglada para la oficina", "Un toque de color para mis looks negros"];

function sourceBadge(res) {
  if (!res) return null;
  const label = res.source === "ia" ? "✨ Con IA" : res.source === "cache" ? "✨ Con IA (guardado)" : "⚙️ Por reglas";
  return h("span", { class: `src-badge ${res.source !== "reglas" ? "ai" : ""}`, title: res.model || "" }, label);
}

function articleCard(a) {
  return h("article", { class: "card article-card" },
    h("div", { class: "article-head" },
      h("span", { class: "item-swatch small", vars: { "--c": a.color?.hex || "#ddd" }, "aria-hidden": "true" },
        { parte_superior: "👕", capa_intermedia: "🧶", abrigo: "🧥", parte_inferior: "👖", pieza_unica: "👗", calzado: "👟" }[a.slot] || "👜"),
      h("div", {},
        h("span", { class: "item-slot" }, a.slot_label, a.color ? ` · ${a.color.label}` : ""),
        h("strong", {}, a.name),
        h("span", { class: "muted small" }, ` ${a.price_label}`))),
    a.description ? h("p", { class: "small" }, a.description) : null,
    a.why ? h("p", { class: "muted small" }, "💡 ", a.why) : null,
    linksRow(a.links));
}

// ================================================================== vista
export const exploreView = {
  started: false,
  catalog: null,
  options: null,
  profile: null,
  feed: null,
  wardrobe: [],
  brands: null,
  tab: storage.get("exploreTab", "para_ti"),
  error: null,
  loading: true,
  builder: { pieces: [], style: "", occasion: null, result: null, busy: false, ai: null, aiBusy: false },
  ai: { status: null, query: "", articles: null, articlesBusy: false, brands: null, brandsBusy: false, trends: null, trendsBusy: false },
  brandFilter: { price: null, sustainable: false },

  async enter() {
    if (!this.started) {
      this.started = true;
      this.renderTabs();
    }
    this.loading = true;
    this.render();
    try {
      const [catalog, options, profile, feed, wardrobe, status] = await Promise.all([
        this.catalog || api("/explore/catalog"), getOptions(), api("/explore/profile"),
        api("/explore/feed"), api("/wardrobe/items").then((d) => d.items), api("/explore/ai/status"),
      ]);
      Object.assign(this, { catalog, options, profile, feed, wardrobe, error: null, brands: null });
      this.ai.status = status;
      if (feed.profile_empty && !storage.get("exploreSeen", false)) {
        storage.set("exploreSeen", true);
        this.tab = "estilo";
      }
    } catch (err) {
      this.error = err.message;
    }
    this.loading = false;
    this.renderTabs();
    this.render();
  },

  setTab(id) {
    this.tab = id;
    storage.set("exploreTab", id);
    this.renderTabs();
    this.render();
  },

  renderTabs() {
    $("#ex-tabs").replaceChildren(...TABS.map((t) => h("button", {
      type: "button", role: "tab", class: "tab", "aria-selected": String(this.tab === t.id),
      onclick: () => this.setTab(t.id),
    }, h("span", { "aria-hidden": "true" }, t.icon), t.label)));
  },

  render() {
    const main = $("#ex-main");
    if (this.error) {
      return main.replaceChildren(h("div", { class: "card error-card", role: "alert" }, h("span", {}, "⚠️"), h("p", {}, this.error)));
    }
    if (this.loading && !this.feed) {
      return main.replaceChildren(h("div", { class: "skeleton", style: { height: "320px" } }));
    }
    const views = { para_ti: () => this.paraTi(), asistente: () => this.asistente(), completar: () => this.completar(), marcas: () => this.marcas(),
      faltan: () => this.faltan(), estilo: () => this.estilo() };
    main.replaceChildren(views[this.tab]());
  },

  // ---------------------------------------------------------- Para ti
  paraTi() {
    const f = this.feed;
    return h("div", { class: "ex-stack" },
      f.profile_empty ? h("div", { class: "card onboard" },
        h("span", { class: "big", "aria-hidden": "true" }, "🎨"),
        h("div", {}, h("h2", {}, "Cuéntanos tu estilo"),
          h("p", { class: "muted" }, "Elige tus estilos, marcas y referentes favoritos para afinar las recomendaciones. Mientras tanto, te enseñamos ideas generales.")),
        h("button", { type: "button", class: "btn btn-primary", onclick: () => this.setTab("estilo") }, "Configurar mi estilo")) : null,
      h("div", { class: "affinity" }, h("span", { class: "muted small" }, "Tu estilo:"),
        f.affinity.slice(0, 4).map((a) => h("span", { class: "chip static" }, a.emoji, " ", a.label))),
      f.wardrobe_count === 0 ? h("p", { class: "warn-line" }, "💡 Añade prendas a ",
        h("a", { href: "#/armario" }, "Mi armario"), " y construiremos los looks alrededor de tu propia ropa.") : null,
      h("h2", { class: "ex-title" }, "Looks para ti"),
      h("div", { class: "look-grid" }, f.ideas.map((i) => lookCard(i, i))),
      f.news.length ? h("section", {},
        h("h2", { class: "ex-title" }, "Novedades de tus marcas"),
        h("div", { class: "news-row" }, f.news.map((n) => h("div", { class: "news-card" },
          h("strong", {}, n.name), n.favorite ? h("span", { class: "badge" }, "Favorita") : h("span", { class: "badge badge-live" }, "Para ti"),
          h("div", { class: "news-links" },
            h("a", { href: n.url, target: "_blank", rel: "noopener noreferrer" }, "Web ↗"),
            h("a", { href: n.search, target: "_blank", rel: "noopener noreferrer" }, "Nueva colección ↗")))))) : null,
      f.brands.length ? h("section", {},
        h("div", { class: "row-between" }, h("h2", { class: "ex-title" }, "Marcas que podrían gustarte"),
          h("button", { type: "button", class: "link-btn", onclick: () => this.setTab("marcas") }, "Ver todas")),
        h("div", { class: "brand-grid" }, f.brands.slice(0, 4).map((b) => this.brandCard(b)))) : null);
  },

  // ------------------------------------------------------------ Asistente IA
  asistente() {
    const ai = this.ai;
    const st = ai.status || {};
    const input = h("textarea", { rows: 2, id: "ai-query", placeholder: "p. ej. «busco algo para una boda de invierno, elegante pero cómodo»" }, ai.query);
    input.addEventListener("input", () => { ai.query = input.value; });
    const ask = () => this.runArticles();
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } });
    const arts = ai.articles;
    return h("div", { class: "ex-stack" },
      h("p", { class: "muted small" }, st.enabled
        ? `✨ IA activa (${st.model}). Las respuestas se guardan unas horas para no repetir consultas.`
        : "⚙️ La IA está desactivada: verás recomendaciones por reglas. Actívala con LLM_PROVIDER en el archivo .env."),
      h("section", { class: "card ex-card ai-ask" },
        h("h2", {}, "¿Qué estás buscando?"),
        h("p", { class: "muted small" }, "Pídelo con tus palabras. Tendremos en cuenta tu estilo, tus marcas, tus referentes y lo que ya tienes."),
        input,
        h("div", { class: "chips" }, AI_EXAMPLES.map((ex) => h("button", { type: "button", class: "chip small-chip",
          onclick: () => { ai.query = ex; this.runArticles(); } }, ex))),
        h("button", { type: "button", class: "btn btn-primary", disabled: ai.articlesBusy, onclick: ask },
          ai.articlesBusy ? "Pensando…" : "Buscar ideas")),
      ai.articlesBusy && !arts ? h("div", { class: "card ai-wait" }, h("span", { class: "spinner" }), "La IA está preparando ideas para ti…") : null,
      arts ? h("section", { id: "ai-articles", class: `ex-stack ${ai.articlesBusy ? "updating" : ""}` },
        h("div", { class: "row-between" }, h("h2", { class: "ex-title" }, "Ideas para ti"), sourceBadge(arts)),
        arts.notice ? h("p", { class: "warn-line small" }, arts.notice) : null,
        arts.intro ? h("p", {}, arts.intro) : null,
        h("div", { class: "article-grid" }, arts.articles.map(articleCard))) : null,

      h("section", { class: "card ex-card" },
        h("div", { class: "row-between" }, h("h2", {}, "Marcas que encajan contigo"), sourceBadge(ai.brands)),
        h("p", { class: "muted small" }, "Parecidas a tus favoritas, algunas que quizá no conoces y otras para tu estilo."),
        ai.brands ? null : h("button", { type: "button", class: "btn btn-primary", disabled: ai.brandsBusy,
          onclick: () => this.runBrands(false) }, ai.brandsBusy ? "Pensando…" : "Recomendarme marcas"),
        ai.brands?.notice ? h("p", { class: "warn-line small" }, ai.brands.notice) : null,
        ai.brands ? h("div", { class: `ex-stack ${ai.brandsBusy ? "updating" : ""}` },
          ai.brands.groups.map((g) => h("div", {}, h("h3", { class: "subhead" }, g.title),
            h("div", { class: "brand-grid" }, g.brands.map((b) => this.aiBrandCard(b))))),
          h("button", { type: "button", class: "link-btn", disabled: ai.brandsBusy, onclick: () => this.runBrands(true) },
            "↻ Pedir otras recomendaciones")) : null),

      h("section", { class: "card ex-card" },
        h("div", { class: "row-between" }, h("h2", {}, "Tendencias del mes"), sourceBadge(ai.trends)),
        ai.trends ? null : h("button", { type: "button", class: "btn btn-ghost", disabled: ai.trendsBusy,
          onclick: () => this.runTrends(false) }, ai.trendsBusy ? "Cargando…" : "Ver tendencias"),
        ai.trends?.notice ? h("p", { class: "warn-line small" }, ai.trends.notice) : null,
        ai.trends?.items.length ? h("div", { class: "ex-stack" },
          h("p", { class: "muted small" }, `Generadas por la IA para ${ai.trends.month}. Pueden no recoger lo último de esta semana.`),
          h("ol", { class: "trend-list" }, ai.trends.items.map((t) => h("li", {},
            h("strong", {}, t.title), h("p", { class: "small" }, t.description),
            t.how_to_wear ? h("p", { class: "muted small" }, "👗 ", t.how_to_wear) : null,
            h("a", { class: "shop-link", href: t.search_url, target: "_blank", rel: "noopener noreferrer" }, "Ver prendas ↗")))),
          h("button", { type: "button", class: "link-btn", disabled: ai.trendsBusy, onclick: () => this.runTrends(true) }, "↻ Actualizar")) : null));
  },

  aiBrandCard(b) {
    const fav = b.in_catalog ? this.profile.brands.includes(b.id) : this.profile.custom_brands.some((c) => c.name === b.name);
    return h("article", { class: "card brand-card" },
      h("div", { class: "brand-head" },
        h("span", { class: "brand-logo", "aria-hidden": "true" }, b.name.replace(/[^A-Za-z0-9&]/g, "").slice(0, 2).toUpperCase()),
        h("div", {}, h("strong", {}, b.name), h("span", { class: "muted small" }, ` ${b.price_label}`, b.sustainable ? " · 🌱" : ""))),
      b.in_catalog ? null : h("span", { class: "badge badge-warn" }, "Sugerida por la IA: compruébala"),
      b.styles.length ? h("div", { class: "chips" }, b.styles.map((s) => h("span", { class: "chip static small-chip" }, s.label))) : null,
      b.why ? h("p", { class: "small" }, b.why) : null,
      h("div", { class: "brand-actions" },
        h("a", { class: "btn btn-ghost btn-small", href: b.url || b.search_url, target: "_blank", rel: "noopener noreferrer" },
          b.url ? "Visitar web ↗" : "Buscarla ↗"),
        h("button", { type: "button", class: "btn btn-small " + (fav ? "btn-ghost" : "btn-primary"), onclick: async () => {
          const p = structuredClone(this.profile);
          if (b.in_catalog) p.brands = fav ? p.brands.filter((x) => x !== b.id) : [...p.brands, b.id];
          else p.custom_brands = fav ? p.custom_brands.filter((x) => x.name !== b.name)
            : [...p.custom_brands, { name: b.name, styles: b.styles.map((x) => x.id), description: b.why, source: "ia" }];
          await this.saveProfile(p, { quiet: true });
          toast(fav ? "Quitada de tus marcas" : "Añadida a tus marcas");
        } }, fav ? "♥ En tus marcas" : "♡ Me gusta")));
  },

  async runArticles(extra = {}) {
    const ai = this.ai;
    if (!ai.query.trim() && !extra.pieces) return toast("Escribe qué estás buscando");
    ai.articlesBusy = true;
    this.render();
    try {
      ai.articles = await api("/explore/ai/articles", { method: "POST", body: JSON.stringify({ query: ai.query.trim() || null, ...extra }) });
    } catch (err) {
      toast(err.message);
    }
    ai.articlesBusy = false;
    this.render();
    $("#ai-articles")?.scrollIntoView({ behavior: "smooth", block: "start" });
  },

  async runBrands(refresh) {
    this.ai.brandsBusy = true;
    this.render();
    try {
      this.ai.brands = await api("/explore/ai/brands", { method: "POST", body: JSON.stringify({ refresh }) });
    } catch (err) {
      toast(err.message);
    }
    this.ai.brandsBusy = false;
    this.render();
  },

  async runTrends(refresh) {
    this.ai.trendsBusy = true;
    this.render();
    try {
      this.ai.trends = await api("/explore/ai/trends", { method: "POST", body: JSON.stringify({ refresh }) });
    } catch (err) {
      toast(err.message);
    }
    this.ai.trendsBusy = false;
    this.render();
  },

  // ---------------------------------------------------- Completar un look
  completar() {
    const b = this.builder;
    const o = this.options;
    const selectedIds = new Set(b.pieces.filter((p) => p.item_id).map((p) => p.item_id));
    const slotOf = (baseType) => o.garment_types.find((g) => g.id === baseType)?.slot;
    const add = (piece) => {
      const slot = slotOf(piece.base_type);
      b.pieces = b.pieces.filter((p) => slotOf(p.base_type) !== slot); // una prenda por parte del cuerpo
      b.pieces.push(piece);
      b.result = null;
      this.render();
    };
    const typeSel = h("select", { "aria-label": "Tipo de prenda" }, h("option", { value: "" }, "Tipo de prenda…"),
      o.slots.map((s) => h("optgroup", { label: s.label },
        o.garment_types.filter((g) => g.slot === s.id).map((g) => h("option", { value: g.id }, `${g.icon} ${g.name}`)))));
    const colorSel = h("select", { "aria-label": "Color" }, h("option", { value: "" }, "Color…"),
      o.colors.map((c) => h("option", { value: c.id }, c.label)));
    const styleSel = h("select", { "aria-label": "Estilo" },
      h("option", { value: "" }, "El que más encaja contigo"),
      this.catalog.styles.map((s) => h("option", { value: s.id, selected: s.id === b.style }, `${s.emoji} ${s.label}`)));
    styleSel.addEventListener("change", () => { b.style = styleSel.value; b.result = null; });

    return h("div", { class: "ex-stack" },
      h("section", { class: "card ex-card" },
        h("h2", {}, "¿Qué tienes pensado ponerte?"),
        h("p", { class: "muted" }, "Elige una o varias prendas y te decimos qué combina con ellas: de tu armario o para comprar."),
        this.wardrobe.length
          ? h("ul", { class: "pick-grid" }, this.wardrobe.map((item) => h("li", {},
            h("button", { type: "button", class: "pick", "aria-pressed": String(selectedIds.has(item.id)),
              onclick: () => {
                if (selectedIds.has(item.id)) { b.pieces = b.pieces.filter((p) => p.item_id !== item.id); b.result = null; this.render(); }
                else add({ item_id: item.id, base_type: item.details.base_type, label: item.details.name });
              } },
            ownedThumb(item), h("span", {}, item.details.name)))))
          : h("p", { class: "muted small" }, "Tu armario está vacío: usa una prenda genérica."),
        h("div", { class: "generic-add" },
          h("span", { class: "small" }, "O una prenda genérica:"), typeSel, colorSel,
          h("button", { type: "button", class: "btn btn-ghost btn-small", onclick: () => {
            if (!typeSel.value) return toast("Elige el tipo de prenda");
            const type = o.garment_types.find((g) => g.id === typeSel.value);
            const color = o.colors.find((c) => c.id === colorSel.value);
            add({ base_type: type.id, color: color?.id || null, label: [type.name, color?.label.toLowerCase()].filter(Boolean).join(" ") });
          } }, "Añadir")),
        b.pieces.length ? h("div", { class: "chips selected" }, b.pieces.map((p) =>
          h("span", { class: "chip static" }, p.label, h("button", { type: "button", class: "chip-x", "aria-label": `Quitar ${p.label}`,
            onclick: () => { b.pieces = b.pieces.filter((x) => x !== p); b.result = null; this.render(); } }, "✕")))) : null,
        h("div", { class: "form-grid two" },
          h("label", { class: "field" }, h("span", {}, "Estilo"), styleSel),
          h("fieldset", { class: "field" }, h("legend", {}, "Ocasión (opcional)"),
            h("div", { class: "chips" }, o.occasions.map((oc) => h("button", { type: "button", class: "chip",
              "aria-pressed": String(b.occasion === oc.id),
              onclick: () => { b.occasion = b.occasion === oc.id ? null : oc.id; b.result = null; this.render(); } }, oc.icon, " ", oc.label))))),
        h("div", { class: "flow-actions" },
          h("button", { type: "button", class: "btn btn-primary", disabled: !b.pieces.length || b.busy, onclick: () => this.runComplete() },
            b.busy ? "Pensando…" : "¿Qué me pongo con esto?"),
          h("button", { type: "button", class: "btn btn-ghost", disabled: !b.pieces.length || b.aiBusy, onclick: () => this.runCompleteAI() },
            b.aiBusy ? "La IA está pensando…" : "✨ Pedir ideas a la IA"))),
      b.ai ? h("section", { id: "ex-ai-result", class: "ex-stack" },
        h("div", { class: "row-between" }, h("h2", { class: "ex-title" }, "Ideas de la IA para completarlo"), sourceBadge(b.ai)),
        b.ai.notice ? h("p", { class: "warn-line small" }, b.ai.notice) : null,
        b.ai.intro ? h("p", {}, b.ai.intro) : null,
        h("div", { class: "article-grid" }, b.ai.articles.map(articleCard))) : null,
      b.result ? h("div", { id: "ex-result" }, lookCard(b.result, { title: "Tu look completo", reason: `Estilo ${b.result.style.label.toLowerCase()} · ${b.result.season}` })) : null);
  },

  async runCompleteAI() {
    const b = this.builder;
    b.aiBusy = true;
    this.render();
    try {
      b.ai = await api("/explore/ai/articles", { method: "POST", body: JSON.stringify({
        pieces: b.pieces.map((p) => (p.item_id ? { item_id: p.item_id } : { base_type: p.base_type, color: p.color })),
        style: b.style || null,
        query: b.occasion ? `Para la ocasión: ${this.options.occasions.find((o) => o.id === b.occasion).label}` : null,
      }) });
    } catch (err) {
      toast(err.message);
    }
    b.aiBusy = false;
    this.render();
    $("#ex-ai-result")?.scrollIntoView({ behavior: "smooth", block: "start" });
  },

  async runComplete() {
    const b = this.builder;
    b.busy = true;
    this.render();
    try {
      b.result = await api("/explore/complete", { method: "POST", body: JSON.stringify({
        pieces: b.pieces.map((p) => (p.item_id ? { item_id: p.item_id } : { base_type: p.base_type, color: p.color })),
        style: b.style || null, occasion: b.occasion,
      }) });
    } catch (err) {
      toast(err.message);
    }
    b.busy = false;
    this.render();
    $("#ex-result")?.scrollIntoView({ behavior: "smooth", block: "start" });
  },

  // ---------------------------------------------------------------- Marcas
  brandCard(b) {
    const fav = this.profile.brands.includes(b.id);
    return h("article", { class: "card brand-card" },
      h("div", { class: "brand-head" },
        h("span", { class: "brand-logo", "aria-hidden": "true" }, b.name.replace(/[^A-Za-z0-9&]/g, "").slice(0, 2).toUpperCase()),
        h("div", {}, h("strong", {}, b.name), h("span", { class: "muted small" }, ` ${b.price_label}`, b.sustainable ? " · 🌱 Sostenible" : ""))),
      h("div", { class: "chips" }, b.styles.map((s) => h("span", { class: "chip static small-chip" }, s.label))),
      b.reasons ? h("ul", { class: "reasons" }, b.reasons.map((r) => h("li", {}, r))) : null,
      h("div", { class: "brand-actions" },
        h("a", { class: "btn btn-ghost btn-small", href: b.url, target: "_blank", rel: "noopener noreferrer" }, "Visitar web ↗"),
        h("button", { type: "button", class: "btn btn-small " + (fav ? "btn-ghost" : "btn-primary"),
          onclick: () => this.toggleBrand(b.id) }, fav ? "♥ En tus marcas" : "♡ Me gusta")));
  },

  async toggleBrand(id) {
    const brands = this.profile.brands.includes(id) ? this.profile.brands.filter((b) => b !== id) : [...this.profile.brands, id];
    await this.saveProfile({ ...this.profile, brands }, { quiet: true });
    toast(brands.includes(id) ? "Añadida a tus marcas" : "Quitada de tus marcas");
  },

  marcas() {
    if (!this.brands) {
      api("/explore/brands").then((d) => { this.brands = d.brands; this.render(); }).catch((e) => toast(e.message));
      return h("div", { class: "skeleton", style: { height: "240px" } });
    }
    const f = this.brandFilter;
    const list = this.brands.filter((b) => (!f.price || b.price === f.price) && (!f.sustainable || b.sustainable));
    const shops = this.catalog.brands.filter((b) => b.kind !== "marca");
    const favs = this.catalog.brands.filter((b) => this.profile.brands.includes(b.id));
    return h("div", { class: "ex-stack" },
      h("div", { class: "filters-row" },
        h("div", { class: "chips" }, [null, 1, 2, 3].map((p) => h("button", { type: "button", class: "chip", "aria-pressed": String(f.price === p),
          onclick: () => { f.price = p; this.render(); } }, p ? "€".repeat(p) : "Cualquier precio"))),
        h("label", { class: "check" }, h("input", { type: "checkbox", checked: f.sustainable,
          onchange: (e) => { f.sustainable = e.target.checked; this.render(); } }), h("span", {}, "Solo sostenibles"))),
      h("h2", { class: "ex-title" }, "Descubre marcas nuevas"),
      h("p", { class: "muted small" }, "Marcas que no tienes en tu armario ni en tus favoritas y que encajan con tu estilo. Precios orientativos."),
      list.length ? h("div", { class: "brand-grid" }, list.map((b) => this.brandCard(b)))
        : h("p", { class: "muted" }, "No hay marcas con esos filtros. Prueba a cambiarlos o a elegir más estilos en «Mi estilo»."),
      favs.length ? h("section", {}, h("h2", { class: "ex-title" }, "Tus marcas"),
        h("div", { class: "brand-grid" }, favs.map((b) => this.brandCard(b)))) : null,
      h("section", {}, h("h2", { class: "ex-title" }, "Tiendas con de todo"),
        h("div", { class: "news-row" }, shops.map((s) => h("a", { class: "news-card", href: s.url, target: "_blank", rel: "noopener noreferrer" },
          h("strong", {}, s.name), h("span", { class: "muted small" }, s.kind === "segunda_mano" ? "♻️ Segunda mano" : "Multimarca"))))));
  },

  // ------------------------------------------------------- Lo que te falta
  faltan() {
    const gaps = this.feed.gaps;
    const byStyle = {};
    gaps.forEach((g) => { (byStyle[g.style] ||= []).push(g); });
    const owned = gaps.filter((g) => g.owned).length;
    return h("div", { class: "ex-stack" },
      h("div", { class: "card ex-card" },
        h("h2", {}, "Los básicos de tu estilo"),
        h("p", { class: "muted" }, `Tienes ${owned} de ${gaps.length} prendas clave. Con ellas podrás montar muchos looks combinándolas entre sí.`),
        h("span", { class: "meter wide" }, h("i", { style: { width: `${gaps.length ? Math.round((owned / gaps.length) * 100) : 0}%` } }))),
      Object.entries(byStyle).map(([style, items]) => h("section", { class: "card ex-card" },
        h("h3", {}, style),
        h("ul", { class: "gap-list" }, items.map((g) => h("li", { class: g.owned ? "have" : "" },
          h("span", { class: "gap-status", "aria-label": g.owned ? "La tienes" : "Te falta" }, g.owned ? "✓" : "＋"),
          h("div", {},
            h("strong", {}, g.article), " ", h("span", { class: "muted small" }, g.slot_label),
            g.owned ? h("p", { class: "small" }, "Tienes: ", g.owned.details.name) : linksRow(g.links))))))));
  },

  // ------------------------------------------------------------ Mi estilo
  estilo() {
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
      h("section", { class: "card ex-card" },
        h("h2", {}, "Tus inspiraciones"),
        h("p", { class: "muted small" }, "Cuéntanos con tus palabras qué te inspira: ciudades, épocas, películas, cuentas que sigues… El asistente lo tendrá en cuenta."),
        inspiration),
      h("section", { class: "card ex-card" },
        h("h2", {}, "¿Qué estilos te gustan?"), h("p", { class: "muted small" }, "Elige todos los que quieras."), styleCards),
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
        } }, "Guardar mi estilo")));
  },

  async saveProfile(profile, { quiet = false } = {}) {
    try {
      this.profile = await api("/explore/profile", { method: "PUT", body: JSON.stringify(profile) });
      this.feed = await api("/explore/feed");
      this.brands = null;
      if (!quiet) {
        toast("Estilo guardado");
        this.setTab("para_ti");
        window.scrollTo({ top: 0, behavior: "smooth" });
      } else {
        this.render();
      }
    } catch (err) {
      toast(err.message);
    }
  },
};
