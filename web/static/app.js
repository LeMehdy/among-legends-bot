// Affiche ce que le serveur décrit. Aucune règle de jeu ici : un nouveau jeu n'a pas besoin de toucher à ce fichier.
import * as alerts from "./alerts.js";

const $ = id => document.getElementById(id);
let as = null, quiet = false, me = null, socket = null, state = null, retry = 0, retryTimer = 0, lostTimer = 0, lostSaid = false, stateAt = 0, drawn = {};

// ── Outils ───────────────────────────────────────────────────────────────
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter(child => child !== null && child !== undefined && child !== false));
  return node;
}
const signed = n => n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0";
const tone = n => n > 0 ? "good" : n < 0 ? "bad" : "muted";

function fail(message) { $("error").textContent = message || ""; $("error").hidden = !message; }

async function api(path, data) {
  let response;
  try {
    response = await fetch(path, data === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  } catch { throw new Error("Le site ne répond pas. Vérifie ta connexion."); }
  const answer = await response.json().catch(() => ({}));
  if (response.status === 401) { me = null; route(); }
  if (!response.ok) throw new Error(answer.error || "Le site a refusé cette demande.");
  return answer;
}

// Un clic à la fois, et l'erreur s'affiche au lieu de se perdre.
const run = task => async event => {
  event?.preventDefault?.();
  const button = event?.submitter || event?.currentTarget;
  if (button?.disabled) return;
  if (button) button.disabled = true;
  fail();
  try { await task(event); } catch (error) { fail(error.message); }
  if (button) button.disabled = false;
};

// Ne redessine une zone que si elle a changé : un formulaire en cours de saisie n'est pas effacé.
function zone(id, data, draw) {
  const node = $(id), key = JSON.stringify([data, alerts.isHidden()]);
  if (drawn[id] === key) return;
  const typed = new Map([...node.querySelectorAll("form[data-id]")].map(form => [form.dataset.id, new FormData(form)]));
  drawn[id] = key;
  node.replaceChildren(...[draw(data)].flat(Infinity).filter(Boolean));
  for (const form of node.querySelectorAll("form[data-id]"))
    for (const [name, value] of typed.get(form.dataset.id) || [])
      if (value && form.elements[name]) form.elements[name].value = value;
}

// ── Connexion ────────────────────────────────────────────────────────────
function drawLogin(signup = false) {
  const send = run(async event => {
    const data = Object.fromEntries(new FormData(event.target));
    await api(signup ? "/api/signup" : "/api/login", data);
    await start();
  });
  $("main").replaceChildren(el("div", { class: "narrow" },
    el("h1", {}, signup ? "Créer ton compte" : "Se connecter"),
    el("form", { onsubmit: send },
      el("label", {}, "Pseudo", el("input", { name: "name", required: true, maxlength: 20, autocomplete: "username" })),
      el("label", {}, signup ? "Mot de passe (8 caractères minimum)" : "Mot de passe", el("input", { name: "password", type: "password", required: true, minlength: signup ? 8 : null, maxlength: 200, autocomplete: signup ? "new-password" : "current-password" })),
      signup && el("label", {}, "Code d'invitation", el("input", { name: "invite", required: true, autocomplete: "off" })),
      el("button", { class: "primary" }, signup ? "Créer mon compte" : "Se connecter")),
    el("button", { onclick: () => { fail(); drawLogin(!signup); } }, signup ? "J'ai déjà un compte" : "Créer un compte")));
}

// ── Accueil ──────────────────────────────────────────────────────────────
function drawHome() {
  if (!$("rooms")) {
    $("main").replaceChildren(el("section", { class: "stack" }, el("h1", {}, "Salons"), el("div", { id: "rooms", class: "stack" })),
      el("section", { class: "stack" }, el("h2", {}, "Lancer un jeu"), el("div", { id: "games", class: "row" })), el("section", { id: "tests", class: "stack" }),
      el("section", { class: "stack" }, el("h2", {}, "Inviter un ami"), el("p", {}, "Pour créer son compte, il lui faut ce code : ", el("code", {}, me.invite))));
    drawn = {};
  }
  zone("tests", me.admin ? state.games : null, games => games && [el("h2", {}, "Tester un jeu seul"), el("p", { class: "muted" }, "Des robots remplissent le salon et tu peux jouer à la place de chacun. Rien ne compte dans le classement."),
    el("div", { class: "row" }, games.map(game => el("button", { onclick: run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id, test: true })).code}`; }) }, `Tester ${game.name}`)))]);
  zone("rooms", state.rooms, rooms => rooms.length ? rooms.map(room => el("div", { class: "panel" },
    el("h3", {}, `${room.test ? "Test · " : ""}${room.game} · ${room.phase}`), el("p", { class: "muted" }, `${room.players.join(", ")} (${room.players.length}/${room.size})`),
    el("div", { class: "row" }, el("button", { class: room.open ? "primary" : null, onclick: () => { location.hash = `#/salon/${room.code}`; } }, "Ouvrir")))) : el("p", { class: "muted" }, "Aucun salon ouvert. Lance un jeu, tes amis le verront ici."));
  zone("games", state.games, games => games.map(game => el("button", { class: "primary", onclick: run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id })).code}`; }) }, game.name)));
}

// ── Salon ────────────────────────────────────────────────────────────────
function drawRoom() {
  if (!$("room-head")) {
    $("main").replaceChildren(el("div", { id: "room-head", class: "stack" }), el("div", { id: "test-tools", class: "stack" }), el("div", { id: "latest", class: "stack" }), el("div", { id: "results", class: "stack" }),
      el("div", { class: "columns" }, el("div", { class: "stack" }, el("div", { id: "actions", class: "stack" }), el("div", { id: "cards", class: "stack" })),
        el("div", { class: "stack" }, el("div", { id: "players", class: "panel" }), el("div", { id: "inbox", class: "stack" }))));
    drawn = {};
  }
  const secret = alerts.isHidden();
  zone("test-tools", state.test ? [state.test, state.players.map(p => [p.id, p.name])] : null, data => data && drawTest(...data));
  zone("room-head", [state.game, state.phase, state.intro, state.elapsed !== null], ([game, phase, intro, timed]) => [
    el("h1", {}, `${game} · ${phase}`), el("p", { class: "muted" }, intro), timed && el("p", { id: "clock" })]);
  clock();
  zone("latest", state.elapsed !== null ? state.messages[0]?.text ?? "" : null, text => text !== null && el("p", { class: "latest" }, secret ? "Écran caché." : text || "En attente du prochain ordre."));
  zone("players", [state.players, state.size], ([players, size]) => [el("h2", {}, `Joueurs (${players.length}/${size})`), el("ul", { class: "plain" }, players.map(p =>
    el("li", {}, el("span", { class: p.online ? "dot on" : "dot", title: p.online ? "Page ouverte" : "Page fermée" }, p.name), el("span", { class: "muted" }, [...p.tags, ...(p.online ? [] : ["Absent"])].join(" · ")))))]);
  zone("cards", state.cards, cards => secret ? null : cards.map(card => el("article", { class: "panel" }, el("h2", {}, card.title), el("p", {}, card.text), fields(card.fields))));
  zone("actions", state.actions, actions => secret ? null : actions.map(a => drawAction(a)));
  zone("inbox", state.messages.map(({ id, title, text }) => ({ id, title, text })), items => !secret && items.length > 0 && [el("h2", {}, "Tes messages"), el("ul", { class: "plain" }, items.map(m => el("li", {}, el("strong", {}, m.title), el("span", {}, m.text))))]);
  zone("results", [state.scores, state.table, state.notes], drawResults);
}

const fields = rows => rows.length > 0 && el("dl", {}, rows.map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", {}, value))));

function drawTest(test, players) {
  const show = el("select", { onchange: event => { location.hash = `#/salon/${state.code}/${event.target.value}`; } }, players.map(([id, name]) => el("option", { value: id }, name)));
  show.value = test.viewing;
  return el("section", { class: "test stack" }, el("h2", {}, "Outils de test"), el("label", {}, "Jouer à la place de", show), el("div", { class: "tools" }, test.actions.map(a => drawAction(a, true))));
}

function drawAction(action, tool = false) {
  const code = state.code, viewer = as;
  const send = run(async event => {
    if (action.confirm && !confirm(action.confirm)) return;
    await api(`/api/rooms/${code}/act`, { action: action.id, as: viewer, tool, data: Object.fromEntries(new FormData(event.target)) });
    if (action.fields.some(f => f.type === "text")) event.target.reset();
  });
  return el("form", { "data-id": (tool ? "test-" : "") + action.id, class: action.fields.length ? "panel" : null, onsubmit: send },
    action.fields.length > 0 && el("div", { class: action.fields.length > 1 ? "fields" : "stack" }, action.fields.map(f => el("label", {}, f.label, drawField(action, f)))),
    action.note && el("p", { class: "muted" }, action.note), el("div", { class: "row" }, el("button", { class: action.kind }, action.label)));
}

function drawField(action, f) {
  if (f.type === "select") {
    const select = el("select", { name: f.name, required: true }, el("option", { value: "" }, "Choisis…"), f.options.map(([value, label]) => el("option", { value }, label)));
    select.value = f.value ?? "";
    return select;
  }
  const list = `${action.id}-${f.name}`;
  return [el("input", { name: f.name, required: true, maxlength: f.max, list: f.suggestions ? list : null, value: f.value, autocomplete: "off" }),
    f.suggestions && el("datalist", { id: list }, f.suggestions.map(value => el("option", { value })))];
}

function drawResults([scores, table, notes]) {
  if (!scores) return null;
  return [el("div", { class: "results" }, scores.map(row => el("article", { class: "panel" }, el("h2", {}, row.name), el("p", { class: "muted" }, row.detail), el("p", { class: `total ${tone(row.total)}` }, signed(row.total)),
    el("ul", { class: "plain lines" }, row.lines.map(([text, points]) => el("li", {}, el("span", {}, text), el("strong", { class: tone(points) }, signed(points)))))))),
  el("h2", {}, table.title), el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Votant"), table.head.map(name => el("th", {}, name)))),
    el("tbody", {}, table.rows.map(row => el("tr", {}, el("th", {}, row.name), row.cells.map(cell => el("td", { class: cell.good ? "good" : "muted" }, cell.text ? `${cell.good ? "✓ " : ""}${cell.text}` : "–"))))))),
  notes.map(note => el("article", { class: "panel" }, el("h2", {}, note.title), el("p", {}, note.text)))];
}

function clock() {
  if (!$("clock") || state?.type !== "room" || state.elapsed === null) return;
  const seconds = Math.floor(state.elapsed + (performance.now() - stateAt) / 1000);
  $("clock").textContent = `En jeu depuis ${Math.floor(seconds / 60)} min ${String(seconds % 60).padStart(2, "0")}`;
}
setInterval(clock, 1000);

// ── Scores ───────────────────────────────────────────────────────────────
async function drawScores() {
  const data = await api("/api/scores");
  if (location.hash !== "#/scores") return;
  const board = data.board.length ? el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ["", "Joueur", "Points", "Parties", "Victoires"].map((name, i) => el("th", { class: i > 1 ? "num" : null }, name)))),
    el("tbody", {}, data.board.map((row, i) => el("tr", { class: row.me ? "me" : null }, el("td", {}, `${i + 1}`), el("td", {}, row.name), [row.points, row.games, row.wins].map(n => el("td", { class: "num" }, `${n}`))))))) : el("p", { class: "muted" }, "Aucune partie terminée pour l'instant.");
  $("main").replaceChildren(el("section", { class: "stack" }, el("h1", {}, `${data.game} · ${data.season}`), board),
    el("div", { class: "columns" },
      el("section", { class: "stack" }, el("h2", {}, "Dernières parties"), data.history.map(game => el("article", { class: "panel" },
        el("h3", {}, `${new Date(game.date).toLocaleDateString("fr-FR")} · ${game.won ? "Victoire" : "Défaite"}`),
        el("ul", { class: "plain lines" }, game.players.map(p => el("li", {}, el("span", {}, `${p.name}, ${p.role}`), el("strong", { class: tone(p.points) }, signed(p.points)))))))),
      el("section", { class: "stack" }, el("h2", {}, "Ton profil"), data.stats.length ? fields(data.stats) : el("p", { class: "muted" }, "Il se remplira après ta première partie."),
        el("h2", {}, "Tes succès"), el("ul", { class: "plain" }, data.badges.map(b => el("li", { class: b.done ? null : "muted" }, el("strong", {}, b.done ? b.name : `🔒 ${b.name}`), el("span", {}, b.text)))))));
}

// ── Direct ───────────────────────────────────────────────────────────────
function disconnect() {
  clearTimeout(retryTimer); clearTimeout(lostTimer);
  const old = socket;
  socket = null; lostTimer = 0; lostSaid = false; retry = 0;
  old?.close();
  $("offline").hidden = true;
}

function connect(room) {
  const ws = socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?room=${encodeURIComponent(room)}${as ? `&as=${as}` : ""}`);
  ws.onmessage = event => {
    if (ws !== socket) return;
    if (lostSaid) alerts.announce("Connexion revenue.");
    retry = 0; lostSaid = false; clearTimeout(lostTimer); lostTimer = 0;
    $("offline").hidden = true;
    state = JSON.parse(event.data); stateAt = performance.now();
    draw();
  };
  ws.onclose = () => {
    if (ws !== socket) return;
    $("offline").hidden = false;
    // Sans connexion, plus aucun ordre n'arrive : le joueur est sur LoL, il faut le lui dire.
    if (room && !lostTimer) lostTimer = setTimeout(() => { lostSaid = true; alerts.announce("Connexion au site perdue. J'essaie de revenir."); }, 20000);
    retryTimer = setTimeout(async () => {
      const alive = await fetch("/api/me").catch(() => null);
      if (ws !== socket) return;
      if (alive?.status === 401) { me = null; route(); } else connect(room);
    }, Math.min(1000 * 2 ** retry++, 15000));
  };
}

function draw() {
  if (!state) return;
  if (state.type === "gone") {
    disconnect();
    $("main").replaceChildren(el("h1", {}, "Ce salon n'existe plus"), el("p", {}, "La partie a été annulée ou oubliée trop longtemps."), el("p", {}, el("a", { href: "#/" }, "Voir les salons")));
  } else if (state.type === "home") drawHome();
  else { drawRoom(); alerts.receive(`${state.code}/${as || ""}`, state.messages, quiet); quiet = false; }
}

// ── Navigation ───────────────────────────────────────────────────────────
function route() {
  disconnect();
  fail();
  state = null; drawn = {};
  $("top").hidden = !me;
  const room = me && location.hash.match(/^#\/salon\/(\w+)(?:\/(-?\d+))?$/);
  $("sound").hidden = !room;
  $("main").replaceChildren();
  if (!me) return drawLogin();
  $("me").textContent = me.name;
  for (const link of document.querySelectorAll("nav a")) link.toggleAttribute("aria-current", link.hash === (location.hash || "#/"));
  if (location.hash === "#/scores") return drawScores().catch(error => fail(error.message));
  as = room?.[2] || null;
  quiet = as !== null; // changer de joueur simulé ne relit pas ses anciens messages
  connect(room?.[1] || "");
}

async function start() {
  const response = await fetch("/api/me").catch(() => null);
  me = response?.ok ? await response.json() : null;
  route();
  if (!response) fail("Le site ne répond pas. Recharge la page dans un instant.");
}

$("logout").onclick = run(async () => { await api("/api/logout", {}); me = null; route(); });
alerts.setup(draw, draw);
addEventListener("hashchange", route);
start();
