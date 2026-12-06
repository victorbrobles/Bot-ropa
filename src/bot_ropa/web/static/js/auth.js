// Cuentas: iniciar sesión, crear cuenta y cerrar sesión.

import { $, api } from "./core.js";

export const session = { required: false, codeRequired: false, user: null };
const listeners = new Set();
export const onSessionChange = (fn) => listeners.add(fn);

function setUser(user) {
  session.user = user;
  const box = $("#menu-account");
  box.hidden = !user;
  $("#menu-login").hidden = !!user || !session.required;
  if (user) {
    $("#menu-user-name").textContent = user.name;
    $("#menu-user-email").textContent = user.email;
  }
  listeners.forEach((fn) => fn(user));
}

/** Carga la configuración y quién ha iniciado sesión. */
export async function loadSession() {
  try {
    const cfg = await api("/auth/config");
    session.required = cfg.login_required;
    session.codeRequired = cfg.code_required;
  } catch { /* sin conexión: seguimos como si no hiciera falta */ }
  let user = null;
  if (session.required) {
    try { user = await api("/auth/me"); } catch { user = null; }
  }
  setUser(user);
}

/** La sesión ha caducado o se cerró en el servidor (respuesta 401). */
export function sessionLost() {
  if (session.required && session.user) setUser(null);
}

// ------------------------------------------------------------------ Vista
let mode = "login";
const after = { path: "/" };

export function rememberDestination(path) { after.path = path; }

function setMode(next) {
  mode = next;
  const register = mode === "register";
  $("#auth-tab-login").setAttribute("aria-selected", String(!register));
  $("#auth-tab-register").setAttribute("aria-selected", String(register));
  document.querySelectorAll("#auth-form [data-only='register']").forEach((el) => { el.hidden = !register; });
  document.querySelectorAll("#auth-form [data-only='code']").forEach((el) => { el.hidden = !(register && session.codeRequired); });
  $("#auth-title").textContent = register ? "Crea tu cuenta" : "Entra en Vestia";
  $("#auth-submit").textContent = register ? "Crear cuenta" : "Entrar";
  $("#auth-password").autocomplete = register ? "new-password" : "current-password";
  $("#auth-error").hidden = true;
}

$("#auth-tab-login").addEventListener("click", () => setMode("login"));
$("#auth-tab-register").addEventListener("click", () => setMode("register"));

$("#auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#auth-error");
  const submit = $("#auth-submit");
  const email = $("#auth-email").value.trim();
  const password = $("#auth-password").value;
  const name = $("#auth-name").value.trim();
  const fail = (msg) => { error.textContent = msg; error.hidden = false; };
  error.hidden = true;
  if (!email || !password) return fail("Escribe tu email y tu contraseña.");
  if (mode === "register") {
    if (!name) return fail("Dinos cómo te llamas.");
    if (password.length < 8) return fail("La contraseña debe tener al menos 8 caracteres.");
  }
  submit.disabled = true;
  try {
    const body = mode === "register"
      ? { email, password, name, code: $("#auth-code").value.trim() || null }
      : { email, password };
    const user = await api(`/auth/${mode}`, { method: "POST", body: JSON.stringify(body) });
    $("#auth-password").value = "";
    setUser(user);
    const target = after.path && after.path !== "/entrar" ? after.path : "/";
    after.path = "/";
    location.hash = "#" + target;
  } catch (err) {
    fail(err.message);
  } finally {
    submit.disabled = false;
  }
});

$("#logout-btn").addEventListener("click", async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* da igual: la cookie se borra igualmente */ }
  // Recargar limpia todo lo que había en memoria del usuario anterior.
  location.hash = "#/";
  location.reload();
});

export const authView = {
  enter() {
    setMode(mode);
    $("#auth-sub").hidden = false;
    setTimeout(() => $("#auth-email").focus({ preventScroll: true }), 0);
  },
};
