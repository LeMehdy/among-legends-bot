// Affiche ce que le serveur décrit. Aucune règle de jeu ici : un nouveau jeu n'a pas besoin de toucher à ce fichier.
import * as alerts from "./alerts.js";
import { createDial } from "./dial.js";
import { GAMES } from "./games.js";
import { RULES } from "./rules.js";

const $ = id => document.getElementById(id);
let as = null, quiet = false, me = null, socket = null, state = null, retry = 0, retryTimer = 0, lostTimer = 0, lostSaid = false, stateAt = 0, drawn = {}, dial = null;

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

// La photo choisie par le joueur. Sinon, un chien toujours le même pour un pseudo, sauf s'il est déjà pris dans la liste.
const DOGS = ["Hélice", "Aviateur", "Couronne", "Caniche", "Beagle", "Gamer", "Pompier", "Alien", "Fleurs", "Magicien", "Fêtard", "Star"];
const face = (dog, size = "") => el("img", { class: `dog d${dog} ${size}`, src: `/static/art/dog${dog}.png`, alt: "" });
function dogs(names) {
  const chosen = me?.avatars || {}, given = new Map(names.filter(name => name in chosen).map(name => [name, chosen[name]])), taken = new Set(given.values());
  for (const name of names) {
    if (given.has(name)) continue;
    let dog = [...name].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)) >>> 0, 7) % DOGS.length;
    for (let i = 0; i < DOGS.length && taken.has(dog); i++) dog = (dog + 1) % DOGS.length;
    taken.add(dog); given.set(name, dog);
  }
  return (name, size) => face(given.get(name), size);
}
const logo = () => el("img", { class: "logo", src: "/static/art/logo.png", alt: "DOGaming", width: 1369, height: 286 });
// Le bloc de la voix vit dans la page du salon ; il est rangé ici avant d'effacer la page.
function clear(...content) { $("offline").before($("sound")); $("main").replaceChildren(...content.filter(Boolean)); }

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
  const node = $(id), key = JSON.stringify([data, alerts.isHidden(), me.avatars]);
  if (drawn[id] === key) return;
  const typed = new Map([...node.querySelectorAll("form[data-id]")].map(form => [form.dataset.id, new FormData(form)]));
  drawn[id] = key;
  node.replaceChildren(...[draw(data)].flat(Infinity).filter(Boolean));
  for (const form of node.querySelectorAll("form[data-id]")) {
    const before = typed.get(form.dataset.id);
    if (!before) continue;
    for (const box of form.querySelectorAll("[type=checkbox]")) box.checked = before.getAll(box.name).includes(box.value);
    for (const [name, value] of before)
      if (value && form.elements[name] && !form.querySelector(`[type=checkbox][name="${name}"]`)) form.elements[name].value = value;
  }
}

// ── Connexion ────────────────────────────────────────────────────────────
function drawLogin(signup = false) {
  const send = run(async event => {
    const data = Object.fromEntries(new FormData(event.target));
    await api(signup ? "/api/signup" : "/api/login", data);
    await start();
  });
  clear(el("div", { class: "hero login" }, logo(), el("div", { class: "panel" },
    el("h1", {}, signup ? "Créer ton compte" : "Se connecter"),
    el("form", { onsubmit: send },
      el("label", {}, "Pseudo", el("input", { name: "name", required: true, maxlength: 20, autocomplete: "username" })),
      el("label", {}, signup ? "Mot de passe (8 caractères minimum)" : "Mot de passe", el("input", { name: "password", type: "password", required: true, minlength: signup ? 8 : null, maxlength: 200, autocomplete: signup ? "new-password" : "current-password" })),
      signup && el("label", {}, "Code d'invitation", el("input", { name: "invite", required: true, autocomplete: "off" })),
      el("button", { class: "primary" }, signup ? "Créer mon compte" : "Se connecter")),
    el("button", { onclick: () => { fail(); drawLogin(!signup); } }, signup ? "J'ai déjà un compte" : "Créer un compte"),
    !signup && el("details", {}, el("summary", {}, "Mot de passe oublié ?"), el("p", {}, "Demande à l'admin du site de t'envoyer un lien de secours. Tu pourras choisir un nouveau mot de passe.")))));
}

// Le secret est après le # : il n'est jamais envoyé avec l'adresse de la page.
function drawReset(token) {
  const send = run(async event => {
    await api("/api/reset", { token, password: new FormData(event.target).get("password") });
    history.replaceState(null, "", "#/");
    await start();
  });
  $("top").hidden = true;
  clear(el("div", { class: "hero login" }, logo(), el("div", { class: "panel" }, el("h1", {}, "Nouveau mot de passe"),
    el("form", { onsubmit: send }, el("label", {}, "Choisis-le (8 caractères minimum)", el("input", { name: "password", type: "password", required: true, minlength: 8, maxlength: 200, autocomplete: "new-password" })),
      el("button", { class: "primary" }, "Enregistrer et me connecter")))));
}

function drawRescue() {
  const link = el("input", { readonly: true, "aria-label": "Lien de secours", onfocus: event => event.target.select() }), note = el("p", { role: "status" });
  const result = el("div", { class: "stack", hidden: true }, link, el("div", { class: "row" }, el("button", { onclick: run(async () => {
    try { await navigator.clipboard.writeText(link.value); note.textContent = "Lien copié."; } catch { link.focus(); note.textContent = "Copie le lien sélectionné."; }
  }) }, "Copier le lien")), note);
  const send = run(async event => {
    const name = new FormData(event.target).get("name");
    link.value = `${location.origin}/#/mot-de-passe/${(await api("/api/resets", { name })).token}`;
    result.hidden = false;
    note.textContent = /^(localhost|127\.)/.test(location.hostname) ? "Ce lien ne marche que sur ce PC. Pour un ami, ouvre le site par son adresse publique et recommence."
      : `Envoie ce lien à ${name}, et à personne d'autre. Il marche une seule fois, pendant 24 heures.`;
  });
  return [el("h2", {}, "Mot de passe oublié"), el("div", { class: "panel rescue" }, el("form", { onsubmit: send },
    el("label", {}, "Qui a oublié son mot de passe ?", el("select", { name: "name", required: true }, el("option", { value: "" }, "Choisis…"), me.players.map(name => el("option", { value: name }, name)))),
    el("div", { class: "row" }, el("button", {}, "Créer un lien de secours"))), result)];
}

// ── Accueil ──────────────────────────────────────────────────────────────
function drawHome() {
  if (!$("rooms")) {
    clear(el("section", { class: "hero" }, el("h1", {}, logo()), el("div", { id: "play", class: "row" })),
      el("section", { class: "stack" }, el("h2", { id: "rooms-title" }, "Salons"), el("div", { id: "rooms" })),
      el("section", { class: "stack" }, el("h2", {}, "Choisis ton jeu"), el("div", { id: "games" })), el("section", { id: "tests", class: "stack" }),
      el("section", { class: "stack" }, me.players?.length > 0 && drawRescue()), el("section", { id: "best", class: "stack" }), el("section", { class: "stack" }, el("h2", {}, "Inviter un ami"), el("p", {}, "Pour créer son compte, il lui faut ce code : ", el("code", {}, me.invite))));
    drawn = {};
    drawBest().catch(() => {}); // le podium est un plus : l'accueil marche sans lui
  }
  const open = game => run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id })).code}`; });
  zone("play", state.games, games => [games.map(game => el("button", { class: "primary big", onclick: open(game) }, `Lancer ${game.name}`)),
    el("button", { class: "big", onclick: () => $("rooms-title").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }) }, "Rejoindre un salon")]);
  zone("tests", me.admin ? state.games : null, games => games && [el("h2", {}, "Tester un jeu seul"), el("p", { class: "muted" }, "Des robots remplissent le salon et tu peux jouer à la place de chacun. Rien ne compte dans le classement."),
    el("div", { class: "row" }, games.map(game => el("button", { onclick: run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id, test: true })).code}`; }) }, `Tester ${game.name}`)))]);
  zone("rooms", state.rooms, rooms => rooms.length ? rooms.map(room => { const dog = dogs(room.players); return el("div", { class: "panel" },
    el("h3", {}, `${room.test ? "Test · " : ""}${room.game} · ${room.phase}`), el("div", { class: "pack" }, room.players.map(name => el("span", {}, dog(name), name))),
    el("p", { class: "muted" }, `${room.players.length} joueur${room.players.length > 1 ? "s" : ""} sur ${room.size}`),
    el("div", { class: "row" }, el("button", { class: room.open ? "primary" : null, onclick: () => { location.hash = `#/salon/${room.code}`; } }, "Ouvrir"))); }) : el("p", { class: "muted" }, "Aucun salon ouvert. Lance un jeu, tes amis le verront ici."));
  zone("games", state.games, games => [games.map(game => el("article", { class: "panel game" }, el("img", { src: `/static/art/${game.id}.jpg`, alt: "" }), el("h3", {}, game.name), GAMES[game.id] && el("p", {}, GAMES[game.id]),
    el("div", { class: "row" }, el("button", { class: "primary", onclick: open(game) }, "Ouvrir un salon")))),
    el("article", { class: "panel next" }, el("h3", {}, "Le prochain jeu arrive"), el("p", {}, "La caniche garde la place au chaud."), el("img", { src: "/static/art/dog3.png", alt: "" }))]);
}

// Les scores viennent d'Among Legends, le jeu servi par défaut.
async function drawBest() {
  const { board } = await api("/api/scores");
  if (!board.length || !$("best")) return;
  const top = board.slice(0, 3), dog = dogs(top.map(row => row.name));
  $("best").replaceChildren(el("h2", {}, "Les meilleurs sur Among Legends"), el("ol", { class: "podium" }, top.map((row, i) => {
    const picture = dog(row.name); picture.className = "";
    return el("li", { class: `p${i + 1}` }, picture, el("div", {}, el("strong", {}, `${i + 1}. ${row.name}`), `${row.points} point${Math.abs(row.points) > 1 ? "s" : ""}`));
  })));
}

// ── Salon ────────────────────────────────────────────────────────────────
function drawRoom() {
  if (!$("room-head")) {
    const order = el("div", { class: "order" }, el("div", { id: "room-head", class: "stack" }), el("div", { id: "latest", class: "stack", "aria-live": "polite" }));
    clear(el("section", { id: "scene" }, order), el("div", { id: "test-tools", class: "stack" }), el("div", { id: "results", class: "stack" }), el("div", { id: "sheet" }), el("div", { id: "dial" }),
      el("div", { class: "columns" }, el("div", { class: "stack" }, el("div", { id: "actions", class: "stack" }), el("div", { id: "board", class: "stack" }), el("div", { id: "cards", class: "stack" })),
        el("div", { class: "stack" }, el("div", { id: "players", class: "panel" }), el("div", { id: "inbox", class: "stack" }), el("div", { id: "side", hidden: !state.calm }))), el("div", { id: "sheets", class: "stack" }));
    // Dans un jeu sans voix, il ne reste de ce bloc que « Cacher l'écran ».
    (state.calm ? $("side") : order).append($("sound"));
    drawn = {}; dial = null;
  }
  // L'image du décor porte le nom du jeu, comme sur l'accueil.
  $("scene").className = `scene ${state.game_id || state.game.toLowerCase().replaceAll(" ", "-")}${state.elapsed !== null ? " playing" : ""}${state.dial ? " compact" : ""}`;
  const secret = alerts.isHidden();
  zone("test-tools", state.test ? [state.test, state.players.map(p => [p.id, p.name])] : null, data => data && drawTest(...data));
  zone("room-head", [state.game, state.phase, state.intro, state.elapsed !== null], ([game, phase, intro, timed]) => [
    el("h1", {}, `${game} · ${phase}`), el("p", { class: "muted" }, intro), timed && el("p", { id: "clock" })]);
  clock();
  // En grand : la phrase choisie par le jeu, sinon le dernier ordre reçu pendant une partie chronométrée.
  const big = state.headline ?? (state.elapsed !== null ? state.messages[0]?.text || "En attente du prochain ordre." : null);
  zone("latest", [big, state.headline_image], ([text, image]) => {
    if (text === null) return null;
    if (secret) return el("p", { class: "latest" }, "Écran caché.");
    const [first, ...rest] = state.headline ? text.split("\n") : [text];
    return [el("div", { class: image ? "pictured" : null }, image && el("img", { src: `/static/art/${image}.png`, alt: "" }), el("p", { class: "latest" }, first)), rest.length > 0 && el("p", { class: "after" }, rest.join("\n"))];
  });
  zone("sheet", state.sheet, sheet => sheet && !secret && drawSheet(sheet, true));
  zone("sheets", state.sheets, sheets => sheets?.length > 0 && [el("h2", {}, sheets.length > 1 ? "Les autres" : "L'autre joueur"), el("div", { class: "sheets" }, sheets.map(sheet => drawSheet(sheet)))]);
  drawDial(state.dial, secret);
  zone("board", state.board, board => board && drawBoard(board));
  zone("players", [state.players, state.size], ([players, size]) => { const dog = dogs(players.map(p => p.name)); return [el("h2", {}, `Joueurs (${players.length}/${size})`), el("ul", { class: "plain players" }, players.map(p =>
    el("li", { class: p.online ? null : "away" }, dog(p.name), el("div", {}, el("strong", {}, p.name), el("span", { class: "muted" }, [...p.tags, ...(p.online ? [] : ["Absent"])].join(" · "))))))]; });
  zone("cards", state.cards, cards => secret ? null : cards.map(card => el("article", { class: "panel" }, el("h2", {}, card.title), el("p", {}, card.text), fields(card.fields))));
  zone("actions", state.actions, actions => secret ? null : actions.map(a => drawAction(a)));
  zone("inbox", state.messages.map(({ id, title, text }) => ({ id, title, text })), items => !secret && items.length > 0 && el("div", { class: "panel" }, el("h2", {}, "Tes messages"), el("ul", { class: "plain" }, items.map(m => el("li", {}, el("strong", {}, m.title), el("span", {}, m.text))))));
  zone("results", [state.scores, state.table, state.notes], drawResults);
}

// Le cadran garde son élément d'un état à l'autre, sinon son animation repartirait de zéro.
function drawDial(data, secret) {
  if (!data) { $("dial").replaceChildren(); dial = null; return; }
  const dog = dogs(state.players.map(p => p.name)), viewer = state.players.find(p => String(p.id) === as)?.name || me.name;
  if (!dial) {
    const mine = dial = createDial(value => {
      if (dial !== mine || socket?.readyState !== WebSocket.OPEN) return;
      socket.send(JSON.stringify({ live: value }));
      mine.take(viewer, () => dogs(state.players.map(p => p.name))(viewer));
    });
    $("dial").replaceChildren(dial.node);
  }
  dial.update(data, { rider: dog(data.by || data.author), author: dog(data.author) }, secret);
}

// Une fiche illustrée : grande image, puis des rangées d'icônes nommées.
function drawSheet(sheet, mine = false) {
  const note = el("p", { role: "status" });
  const icon = ({ name, image }) => el("li", {}, el("img", { src: image, alt: "", loading: mine ? null : "lazy" }), el("span", {}, name));
  const groups = list => el("div", { class: "groups" }, list.map(group => el("section", {}, el("h3", {}, group.label), el(group.ordered ? "ol" : "ul", { class: `icons${group.small ? " small" : ""}` }, group.icons.map(icon)))));
  const extra = sheet.groups.filter(group => group.extra);
  return el("article", { class: `panel sheet level-${sheet.level}${mine ? " mine" : ""}` }, el("img", { class: "splash", src: sheet.image, alt: "" }),
    el("div", { class: "stack" }, el("div", { class: "row" }, el("h2", {}, mine ? sheet.title : `${sheet.name} : ${sheet.title}`), sheet.tags.map(tag => el("span", { class: "tag" }, tag))),
      groups(mine ? sheet.groups : sheet.groups.filter(group => !group.extra)), !mine && extra.length > 0 && el("details", {}, el("summary", {}, "Voir ses runes"), groups(extra)),
      mine && sheet.copy && el("div", { class: "row" }, el("button", { onclick: run(async () => {
        try { await navigator.clipboard.writeText(sheet.copy.text); note.textContent = sheet.copy.done; } catch { note.textContent = "Le navigateur refuse la copie sur cette page."; }
      }) }, sheet.copy.label), note)));
}

const drawBoard = ({ title, label, head, rows }) => [el("h2", {}, title), el("div", { class: "scroll" }, el("table", { class: "board" }, el("thead", {}, el("tr", {}, el("th", {}, label || "Joueur"), head.map(name => el("th", {}, name)))),
  el("tbody", {}, rows.map(row => el("tr", { class: row.active ? "me" : row.out ? "out" : null }, el("th", {}, row.name, row.out && el("span", {}, row.out)), row.cells.map(cell => el("td", {}, cell)))))))];

const fields = rows => rows.length > 0 && el("dl", {}, rows.map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", {}, value))));

function drawTest(test, players) {
  const show = el("select", { onchange: event => { location.hash = `#/salon/${state.code}/${event.target.value}`; } }, players.map(([id, name]) => el("option", { value: id }, name)));
  show.value = test.viewing;
  return el("section", { class: "test stack" }, el("h2", {}, "Outils de test"), el("p", { class: "muted" }, "Tu entends seulement les messages du joueur choisi ici."), el("label", {}, "Jouer à la place de", show), el("div", { class: "tools" }, test.actions.map(a => drawAction(a, true))));
}

function drawAction(action, tool = false) {
  const code = state.code, viewer = as;
  const send = run(async event => {
    if (action.confirm && !confirm(action.confirm)) return;
    const typed = new FormData(event.target), data = Object.fromEntries(typed);
    for (const f of action.fields) if (f.type === "checks") data[f.name] = typed.getAll(f.name);
    await api(`/api/rooms/${code}/act`, { action: action.id, as: viewer, tool, data });
    if (action.fields.some(f => f.type === "text")) event.target.reset();
  });
  return el("form", { "data-id": (tool ? "test-" : "") + action.id, class: action.fields.length ? "panel" : null, onsubmit: send },
    action.fields.length > 0 && el("div", { class: action.fields.length > 1 ? "fields" : "stack" }, action.fields.map(f => f.type === "checks" ? drawChecks(f) : el("label", {}, f.label, drawField(action, f)))),
    action.note && el("p", { class: "muted" }, action.note), el("div", { class: "row" }, el("button", { class: action.kind }, action.label)));
}

function drawChecks(f) {
  const boxes = f.options.map(([value, label]) => { const box = el("input", { type: "checkbox", name: f.name, value }); box.checked = f.value.includes(value); return [box, label]; });
  const all = on => () => { for (const [box] of boxes) box.checked = on; };
  return el("fieldset", {}, el("legend", {}, f.label), el("div", { class: "checks" }, boxes.map(([box, label]) => el("label", {}, box, label))),
    el("div", { class: "row" }, el("button", { type: "button", class: "small", onclick: all(true) }, "Tout cocher"), el("button", { type: "button", class: "small", onclick: all(false) }, "Tout décocher")));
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
  const dog = dogs(state.players.map(p => p.name));
  return [el("div", { class: "results" }, scores.map(row => el("article", { class: "panel" }, el("div", { class: "who" }, dog(row.name), el("h2", {}, row.name)), el("p", { class: "muted" }, row.detail), el("p", { class: `total ${tone(row.total)}` }, signed(row.total)),
    el("ul", { class: "plain lines" }, row.lines.map(([text, points]) => el("li", {}, el("span", {}, text), el("strong", { class: tone(points) }, signed(points)))))))),
  table && el("h2", {}, table.title), table && el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Votant"), table.head.map(name => el("th", {}, name)))),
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
// Un onglet par jeu. Un ancien serveur n'envoie pas la liste des jeux : la page reste alors sans onglets.
const tabs = (page, games, current) => games?.length > 1 && el("nav", { class: "tabs", "aria-label": "Jeux" }, games.map(game => el("a", { href: `#/${page}/${game.id}`, "aria-current": game.id === current && "page" }, game.name)));

async function drawScores(id = "among-legends") {
  const here = location.hash, data = await api(`/api/scores?game=${encodeURIComponent(id)}`);
  if (location.hash !== here) return;
  const dog = dogs(data.board.map(row => row.name));
  const board = data.board.length ? el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ["", "Joueur", "Points", data.unit || "Parties", data.unit ? "Gagnées" : "Victoires"].map((name, i) => el("th", { class: i > 1 ? "num" : null }, name)))),
    el("tbody", {}, data.board.map((row, i) => el("tr", { class: row.me ? "me" : null }, el("td", {}, `${i + 1}`), el("td", {}, dog(row.name), playerLink(row.name)), [row.points, row.games, row.wins].map(n => el("td", { class: "num" }, `${n}`))))))) : el("p", { class: "muted" }, "Aucune partie terminée pour l'instant.");
  clear(tabs("scores", me.games, id), el("section", { class: "stack" }, el("h1", {}, `${data.game} · ${data.season}`), board),
    data.history.length > 0 && el("section", { class: "stack" }, el("h2", {}, data.unit ? "Dernières manches" : "Dernières parties"), el("div", { class: "games-played" }, data.history.map(game => el("article", { class: "panel" },
        el("h3", {}, `${new Date(game.date).toLocaleDateString("fr-FR")} · ${game.title ?? (game.won ? "Victoire" : "Défaite")}`),
        el("ul", { class: "plain lines" }, game.players.map(p => el("li", {}, el("span", {}, `${p.name}, ${p.role}`), el("strong", { class: tone(p.points) }, signed(p.points))))))))));
}

// ── Profils ──────────────────────────────────────────────────────────────
const profileHash = name => `#/profil/${encodeURIComponent(name)}`;
// Le serveur envoie les photos quand il connaît les profils ; sans elles, pas de lien.
const playerLink = name => me.avatars ? el("a", { href: profileHash(name) }, name) : name;

function drawMe() {
  $("me").toggleAttribute("aria-current", location.hash.startsWith("#/profil"));
  if (me.avatars) $("me").href = "#/profil";
  $("me").replaceChildren(...(me.avatars ? [dogs([me.name])(me.name)] : []), me.name);
}

async function drawProfile(link) {
  let wanted = "";
  try { wanted = decodeURIComponent(link || ""); } catch { throw new Error("Ce lien de profil est incomplet."); }
  const here = location.hash, data = await api(`/api/profile?name=${encodeURIComponent(wanted || me.name)}`);
  if (location.hash !== here) return;
  const { name } = data, pages = data.pages || [data], badges = pages.flatMap(page => page.badges), played = pages.filter(page => page.stats.length), others = data.everyone.filter(other => other !== name), dog = dogs(data.everyone);
  const picture = el("div", { class: "portrait" }), choices = el("div", { class: "choices" });
  const paint = () => {
    picture.replaceChildren(dogs([name])(name, "huge"));
    choices.replaceChildren(...DOGS.map((label, i) => el("button", { "aria-pressed": String(me.avatars[name] === i), onclick: run(async () => {
      await api("/api/avatar", { avatar: i });
      me.avatars = { ...me.avatars, [name]: i };
      paint(); drawMe();
      choices.children[i].focus();
    }) }, face(i), label)));
  };
  paint();
  clear(el("section", { class: "profile" }, picture, el("div", { class: "stack" }, el("h1", {}, name), el("p", {}, played.length ? `${badges.filter(b => b.done).length} succès sur ${badges.length}` : data.mine ? "Tes stats se rempliront après ta première partie." : "Pas encore de partie terminée."))),
    data.mine && el("section", { class: "stack" }, el("h2", {}, "Choisis ta photo"), choices),
    ...played.map(page => el("section", { class: "stack" }, el("h2", {}, `Stats ${page.game}`), el("div", { class: "panel stats" }, fields(page.stats)))),
    el("div", { class: "columns" },
      el("section", { class: "stack" }, el("h2", {}, "Succès"), el("ul", { class: "plain panel" }, badges.map(b => el("li", { class: b.done ? null : "muted" }, el("strong", {}, b.done ? b.name : `🔒 ${b.name}`), el("span", {}, b.text))))),
      el("div", { class: "stack" },
        played.map(page => [el("h2", {}, `Dernières parties, ${page.game}`), el("ul", { class: "plain lines panel" }, page.history.map(g => el("li", {}, el("span", {}, `${new Date(g.date).toLocaleDateString("fr-FR")}, ${g.role}, ${g.won ? "victoire" : "défaite"}`), el("strong", { class: tone(g.points) }, signed(g.points))))),
          page.roles.length > 0 && [el("h2", {}, "Rôles joués"), el("ul", { class: "plain lines panel" }, page.roles.map(([role, count]) => el("li", {}, el("span", {}, role), el("strong", {}, `${count} fois`))))]]),
        others.length > 0 && [el("h2", {}, "Le reste de la meute"), el("div", { class: "mates" }, others.map(other => el("a", { href: profileHash(other) }, dog(other), other)))])));
}

// ── Règles ───────────────────────────────────────────────────────────────
function drawRules(id) {
  const game = RULES.find(rules => rules.id === id) || RULES[0];
  clear(tabs("regles", RULES, game.id),
    el("section", { class: "stack" }, el("h1", {}, game.title), el("p", { class: "lead" }, game.pitch)),
    el("section", { class: "stack" }, el("h2", {}, "Une partie, étape par étape"), el("ol", { class: "steps panel" }, game.steps.map(([title, text]) => el("li", {}, el("h3", {}, title), el("p", {}, text))))),
    el("section", { class: "stack" }, el("h2", {}, game.rolesTitle || "Les rôles"), el("p", {}, game.rolesIntro), el("div", { class: "roles" }, game.roles.map(role => el("article", { class: "panel role" }, face(role.dog, "big"), el("div", { class: "stack" }, el("h3", {}, role.name), el("p", {}, role.text), el("p", { class: "worth" }, role.points)))))),
    ...game.more.map(([title, text]) => el("section", { class: "stack" }, el("h2", {}, title), el("p", {}, text))),
    el("section", { class: "stack" }, el("h2", {}, "Les points"), el("div", { class: "scroll" }, el("table", { class: "wrap" }, el("tbody", {}, game.points.map(([text, points]) => el("tr", {}, el("td", {}, text), el("td", { class: `num ${tone(points)}` }, signed(points)))))))),
    el("section", { class: "stack" }, el("h2", {}, "Pour éviter les disputes"), el("div", { class: "panel" }, game.questions.map(([question, answer]) => el("div", {}, el("h3", {}, question), el("p", {}, answer))))));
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
    const message = JSON.parse(event.data);
    if (message.type === "live") return dial?.live(message, () => dogs(state.players.map(p => p.name))(message.by));
    state = message; stateAt = performance.now();
    if (state.avatars) { me.avatars = state.avatars; drawMe(); }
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
    clear(el("h1", {}, "Ce salon n'existe plus"), el("p", {}, "La partie a été annulée, ou le salon est resté vide plus de 3 minutes."), el("p", {}, el("a", { href: "#/" }, "Voir les salons")));
  } else if (state.type === "home") drawHome();
  else { drawRoom(); alerts.receive(`${state.code}/${as || ""}`, state.messages, quiet, state.calm); quiet = false; }
}

// ── Navigation ───────────────────────────────────────────────────────────
function route() {
  disconnect();
  fail();
  state = null; drawn = {};
  $("top").hidden = !me;
  const reset = location.hash.match(/^#\/mot-de-passe\/([\w-]+)$/);
  if (reset) return drawReset(reset[1]);
  const room = me && location.hash.match(/^#\/salon\/(\w+)(?:\/(-?\d+))?$/);
  $("sound").hidden = !room;
  clear();
  if (!me) return drawLogin();
  drawMe();
  for (const link of document.querySelectorAll("nav a")) link.toggleAttribute("aria-current", link.hash === (location.hash.match(/^#\/(scores|regles)/)?.[0] || location.hash || "#/"));
  const page = location.hash.match(/^#\/(scores|regles)(?:\/([\w-]+))?$/);
  if (page?.[1] === "scores") return drawScores(page[2]).catch(error => fail(error.message));
  if (page) return drawRules(page[2]);
  const profile = location.hash.match(/^#\/profil(?:\/(.+))?$/);
  if (profile && me.avatars) return drawProfile(profile[1]).catch(error => fail(error.message));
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
