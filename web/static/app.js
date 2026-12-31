// Affiche ce que le serveur décrit. Aucune règle de jeu ici : un nouveau jeu n'a pas besoin de toucher à ce fichier.
import * as alerts from "./alerts.js";
import { createDial } from "./dial.js";
import { ask, calmMotion, el } from "./dom.js";
import { GAMES } from "./games.js";
import { createPicker } from "./picker.js";
import { RULES } from "./rules.js";
import { createSlots } from "./slots.js";

const $ = id => document.getElementById(id);
let as = null, quiet = false, me = null, socket = null, state = null, retry = 0, retryTimer = 0, lostTimer = 0, lostSaid = false, stateAt = 0, drawn = {}, dial = null, picker = null, shownSheet = null, met = new Set();

// ── Outils ───────────────────────────────────────────────────────────────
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
// Le décor de la page : le ciel et la prairie du jeu, ou ceux du soir.
const setWorld = id => { document.body.dataset.world = id || "soir"; };
const plural = (n, word) => `${n} ${word}${Math.abs(n) > 1 ? "s" : ""}`;
const day = date => new Date(date).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });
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
  return [el("div", { class: "rescue stack" }, el("h3", {}, "Mot de passe oublié"), el("form", { onsubmit: send },
    el("label", {}, "Qui a oublié son mot de passe ?", el("select", { name: "name", required: true }, el("option", { value: "" }, "Choisis…"), me.players.map(name => el("option", { value: name }, name)))),
    el("div", { class: "row" }, el("button", {}, "Créer un lien de secours"))), result)];
}

// ── Accueil ──────────────────────────────────────────────────────────────
function drawHome() {
  if (!$("rooms")) {
    const invite = el("p", { role: "status", class: "muted" }), glide = () => $("games-title").scrollIntoView({ behavior: calmMotion() ? "auto" : "smooth" });
    clear(el("section", { class: "hero" }, el("h1", {}, logo()), el("div", { id: "play", class: "row" }, el("button", { class: "primary big", onclick: glide }, "Choisir un jeu"))),
      el("section", { id: "open", class: "stack" }, el("h2", { id: "rooms-title" }, "Salons ouverts"), el("div", { id: "rooms" })),
      el("section", { class: "stack" }, el("h2", { id: "games-title" }, "À quoi on joue ?"), el("div", { id: "games" })), el("section", { id: "best", class: "stack" }),
      el("section", { class: "panel invite" }, el("img", { src: "/static/art/dog8.png", alt: "" }), el("div", { class: "stack" }, el("h2", {}, "Invite un ami"), el("p", {}, "Il lui faut ce code pour créer son compte."),
        el("div", { class: "row" }, el("code", {}, me.invite), el("button", { class: "small", onclick: run(async () => { try { await navigator.clipboard.writeText(me.invite); invite.textContent = "Code copié."; } catch { invite.textContent = "Sélectionne le code pour le copier."; } }) }, "Copier")), invite)),
      me.admin && el("details", { class: "panel admin" }, el("summary", {}, "Coin de l'admin"), el("div", { id: "tests", class: "stack" }), me.players?.length > 0 && drawRescue()));
    drawn = {};
    drawBest().catch(() => {}); // le podium est un plus : l'accueil marche sans lui
  }
  const open = game => run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id })).code}`; });
  zone("tests", me.admin ? state.games : null, games => games && [el("h3", {}, "Tester un jeu seul"), el("p", { class: "muted" }, "Des robots remplissent le salon et tu peux jouer à la place de chacun. Rien ne compte dans le classement."),
    el("div", { class: "row" }, games.map(game => el("button", { class: "small", onclick: run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id, test: true })).code}`; }) }, `Tester ${game.name}`)))]);
  $("open").hidden = !state.rooms.length;
  zone("rooms", [state.rooms, state.games], ([rooms, games]) => rooms.map(room => { const dog = dogs(room.players), id = games.find(game => game.name === room.game)?.id; return el("article", { class: "room", "data-world": id },
    el("div", { class: "heads" }, room.players.map(name => dog(name))), el("h3", {}, `${room.test ? "Test, " : ""}${room.game}`), el("p", {}, `${room.phase === "Lobby" ? "En attente" : room.phase}, ${room.players.length} sur ${room.size}. ${room.players.join(", ")}`),
    el("button", { class: room.open ? "primary cover" : "cover", onclick: () => { location.hash = `#/salon/${room.code}`; } }, room.open ? "Rejoindre" : "Ouvrir")); }));
  zone("games", state.games, games => games.map(game => el("article", { class: "poster" }, el("img", { src: `/static/art/${game.id}.jpg`, alt: "" }), el("div", {}, el("h3", {}, game.name), GAMES[game.id] && el("p", {}, GAMES[game.id])),
    el("button", { class: "primary cover", "aria-label": `Ouvrir un salon ${game.name}`, onclick: open(game) }, "Ouvrir un salon"))));
}

// Les trois premiers, debout sur leurs marches.
function podium(rows) {
  const top = rows.slice(0, 3), dog = dogs(rows.map(row => row.name));
  return el("ol", { class: "podium" }, top.map((row, i) => { const picture = dog(row.name); picture.className = ""; return el("li", { class: `p${i + 1}` }, picture, el("div", {}, el("strong", {}, playerLink(row.name)), el("span", {}, plural(row.points, "point")), el("b", {}, `${i + 1}`))); }));
}

// Les scores viennent d'Among Legends, le jeu servi par défaut.
async function drawBest() {
  const { board } = await api("/api/scores");
  if (board.length && $("best")) $("best").replaceChildren(el("h2", {}, "Les meilleurs sur Among Legends"), podium(board));
}

// ── Salon ────────────────────────────────────────────────────────────────
function drawRoom() {
  if (!$("room-head")) {
    clear(el("section", { id: "scene" }, el("div", { id: "room-head" }), el("div", { id: "latest", "aria-live": "polite" }), el("div", { id: "players" })), el("div", { id: "sound-slot", class: "slot" }),
      ...["results", "picker", "sheet", "dial", "actions", "board", "cards", "sheets", "inbox"].map(id => el("div", { id, class: "slot stack" })), el("div", { class: "foot" }, el("div", { id: "exits", class: "row" }), el("div", { id: "side" })), el("div", { id: "test-tools" }));
    // Dans un jeu sans voix, il ne reste de ce bloc que « Cacher l'écran ».
    (state.calm ? $("side") : $("sound-slot")).append($("sound"));
    drawn = {}; dial = null; picker = null; shownSheet = undefined; met = new Set(state.players.map(p => p.id));
  }
  const secret = alerts.isHidden(), waiting = state.phase === "Lobby", chosen = state.actions.find(a => a.fields.some(f => f.look === "map"));
  setWorld(state.game_id || state.game.toLowerCase().replaceAll(" ", "-"));
  $("scene").className = `scene${waiting ? " waiting" : ""}${state.dial ? " compact" : ""}`;
  zone("test-tools", state.test ? [state.test, state.players.map(p => [p.id, p.name])] : null, data => data && drawTest(...data));
  zone("room-head", [state.game, state.phase, state.intro, state.elapsed !== null], ([game, phase, intro, timed]) => [
    el("h1", {}, game), el("div", { class: "row" }, el("strong", { class: "phase" }, phase === "Lobby" ? "Salon" : phase), timed && el("strong", { id: "clock", class: "phase" })), intro && el("p", { class: "bubble" }, intro)]);
  clock();
  // En grand : la phrase choisie par le jeu, sinon le dernier ordre reçu pendant une partie chronométrée. Une fiche se suffit à elle-même.
  const big = state.sheet ? null : state.headline ?? (state.elapsed !== null ? state.messages[0]?.text || "En attente du prochain ordre." : null);
  zone("latest", [big, state.headline_image], ([text, image]) => {
    if (text === null) return null;
    if (secret) return el("div", { class: "order" }, el("p", { class: "latest" }, "Écran caché."));
    const [first, ...rest] = state.headline ? text.split("\n") : [text];
    return el("div", { class: "order" }, el("div", { class: image ? "pictured" : null }, image && el("img", { src: `/static/art/${image}.png`, alt: "" }), el("p", { class: "latest" }, first)), rest.length > 0 && el("p", { class: "after" }, rest.join("\n")));
  });
  zone("players", [state.players, state.size, waiting], ([players, size, room]) => { const dog = dogs(players.map(p => p.name)); return el("ul", { class: "pack", "aria-label": `Joueurs, ${players.length} sur ${size}` }, players.map(p => {
    const fresh = !met.has(p.id); met.add(p.id);
    return el("li", { class: `${p.online ? "" : "away"}${fresh ? " fresh" : ""}` }, dog(p.name), el("strong", {}, p.name), [...p.tags.filter(tag => tag !== "Simulé"), ...(p.online ? [] : ["Absent"])].map(tag => el("span", {}, tag)));
  }), room && Array.from({ length: Math.min(size - players.length, 3) }, () => el("li", { class: "free-seat" }, el("i"), el("span", {}, "Libre")))); });
  drawPicker(chosen);
  zone("sheet", secret ? null : state.sheet, sheet => {
    if (!sheet) { if (!state.sheet) shownSheet = null; return null; }
    const { node, done } = createSlots(sheet, shownSheet, shownSheet !== undefined, copyButton(sheet)); // undefined : la page vient de s'ouvrir, pas de spectacle
    shownSheet = sheet;
    $("main").classList.toggle("drawing", node.classList.contains("spinning"));
    done.then(() => { if (!$("sheet")?.querySelector(".spinning")) $("main").classList.remove("drawing"); });
    return node;
  });
  if (secret || !state.sheet) $("main").classList.remove("drawing");
  if (!state.sheet) shownSheet = null;
  zone("sheets", state.sheets, sheets => sheets?.length > 0 && [el("h2", {}, sheets.length > 1 ? "Le reste de l'équipe" : "Ton coéquipier"), el("div", { class: "sheets" }, sheets.map(drawSheet))]);
  drawDial(state.dial, secret);
  zone("board", state.board, board => board && drawBoard(board));
  zone("cards", state.cards, cards => secret ? null : cards.map(card => { const role = RULES.find(game => game.id === state.game_id)?.roles.find(one => card.title.includes(one.name)), text = [el("h2", {}, card.title), el("p", {}, card.text), fields(card.fields)];
    return role ? el("article", { class: `panel secret r${role.dog}` }, el("div", {}, el("img", { src: `/static/art/dog${role.dog}.png`, alt: "" })), el("div", { class: "stack" }, text)) : el("article", { class: "panel" }, text); }));
  // Sortir du salon ne doit pas ressembler à jouer : ces boutons vont tout en bas.
  const leaves = a => a.kind === "danger" || a.id === "leave", rest = state.actions.filter(a => a !== chosen && !leaves(a));
  zone("actions", rest, actions => { if (secret || !actions.length) return null; const forms = actions.filter(a => a.fields.length), plain = actions.filter(a => !a.fields.length);
    return [forms.length > 0 && el("div", { class: "forms" }, forms.map(a => drawAction(a))), plain.length > 0 && el("div", { class: "go" }, plain.map(a => drawAction(a)))]; });
  zone("exits", state.actions.filter(leaves), actions => actions.map(a => drawAction(a)));
  zone("inbox", state.messages.map(({ id, title, text }) => ({ id, title, text })), items => !secret && items.length > 0 && el("div", { class: "panel" }, el("h2", {}, "Tes messages"), el("ul", { class: "plain" }, items.map(m => el("li", {}, el("strong", {}, m.title), el("span", {}, m.text))))));
  zone("results", [state.scores, state.table, state.notes], drawResults);
}

// Comme le cadran, la carte garde son élément : le chien y glisse d'un rôle à l'autre.
function drawPicker(action) {
  if (!action) { $("picker").replaceChildren(); picker = null; return; }
  if (!picker) {
    picker = createPicker(data => api(`/api/rooms/${state.code}/act`, { action: "choose", as, tool: false, data }).catch(error => { fail(error.message); drawPicker(state.actions.find(a => a.id === "choose")); }));
    $("picker").replaceChildren(picker.node);
  }
  const dog = dogs(state.players.map(p => p.name)), viewer = state.players.find(p => String(p.id) === as)?.name || me.name;
  picker.update(action, dog(viewer).getAttribute("src"), action.fields[0].others.map(([name, role]) => ({ name, role, picture: dog(name).getAttribute("src") })));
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

function copyButton(sheet) {
  const note = el("p", { role: "status" });
  return sheet.copy && el("div", { class: "row" }, el("button", { class: "small", onclick: run(async () => {
    try { await navigator.clipboard.writeText(sheet.copy.text); note.textContent = sheet.copy.done; } catch { note.textContent = "Le navigateur refuse la copie sur cette page."; }
  }) }, sheet.copy.label), note);
}

// La fiche d'un autre joueur : grande image, puis des rangées d'icônes nommées.
function drawSheet(sheet) {
  const icon = ({ name, image }) => el("li", {}, el("img", { src: image, alt: "", loading: "lazy" }), el("span", {}, name));
  const groups = list => el("div", { class: "groups" }, list.map(group => el("section", {}, el("h3", {}, group.label), el(group.ordered ? "ol" : "ul", { class: `icons${group.small ? " small" : ""}` }, group.icons.map(icon)))));
  const extra = sheet.groups.filter(group => group.extra), owner = dogs(state.players.map(p => p.name))(sheet.name);
  return el("article", { class: `panel sheet level-${sheet.level}` }, el("div", { class: "champion" }, el("img", { class: "splash", src: sheet.image, alt: "" }), el("div", { class: "title" }, el("h2", {}, sheet.title), el("p", {}, sheet.tags.map(tag => el("span", { class: "tag" }, tag))))),
    el("div", { class: "stack" }, el("div", { class: "owner" }, owner, el("strong", {}, sheet.name)), groups(sheet.groups.filter(group => !group.extra)), extra.length > 0 && el("details", {}, el("summary", {}, "Voir ses runes"), groups(extra))));
}

const drawBoard = ({ title, label, head, rows }) => [el("h2", {}, title), el("div", { class: "scroll" }, el("table", { class: "board" }, el("thead", {}, el("tr", {}, el("th", {}, label || "Joueur"), head.map(name => el("th", {}, name)))),
  el("tbody", {}, rows.map(row => el("tr", { class: row.active ? "me" : row.out ? "out" : null }, el("th", {}, row.name, row.out && el("span", {}, row.out)), row.cells.map(cell => el("td", {}, cell)))))))];

const fields = rows => rows.length > 0 && el("dl", {}, rows.map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", {}, value))));

function drawTest(test, players) {
  const dog = dogs(players.map(([, name]) => name));
  return el("section", { class: "panel test" }, el("h3", {}, "Partie de test : tu joues à la place de"), el("div", { class: "options" }, players.map(([id, name]) => el("label", {}, el("input", { type: "radio", name: "viewing", checked: String(id) === String(test.viewing), onchange: () => { location.hash = `#/salon/${state.code}/${id}`; } }), dog(name), name))),
    test.actions.length > 0 && el("div", { class: "tools" }, test.actions.map(a => drawAction(a, true))));
}

function drawAction(action, tool = false) {
  const code = state.code, viewer = as;
  const send = run(async event => {
    if (action.confirm && !await ask(action.confirm, action.label)) return;
    const typed = new FormData(event.target), data = Object.fromEntries(typed);
    for (const f of action.fields) if (f.type === "checks") data[f.name] = typed.getAll(f.name);
    await api(`/api/rooms/${code}/act`, { action: action.id, as: viewer, tool, data });
    if (action.fields.some(f => f.type === "text")) event.target.reset();
  });
  return el("form", { "data-id": (tool ? "test-" : "") + action.id, class: action.fields.length ? "panel" : null, onsubmit: send },
    action.fields.length > 0 && el("div", { class: action.fields.length > 1 ? "fields" : "stack" }, action.fields.map(f => f.type === "checks" ? drawChecks(f) : f.type === "select" && f.options.length <= 12 ? drawOptions(f) : el("label", {}, f.label, drawField(action, f)))),
    action.note && el("p", { class: "muted" }, action.note), el("div", { class: "row" }, el("button", { class: `${action.kind}${!tool && action.kind === "primary" ? " big" : ""}` }, action.label)));
}

// Peu de réponses possibles : toutes visibles, avec le chien quand la réponse est un joueur.
function drawOptions(f) {
  const names = state.players.map(p => p.name), dog = dogs(names), about = names.find(name => f.label.endsWith(` de ${name}`));
  return el("fieldset", { class: "choice" }, el("legend", {}, about && dog(about), f.label), el("div", { class: "options" }, f.options.map(([value, label]) =>
    el("label", {}, el("input", { type: "radio", name: f.name, value, required: true, checked: value === f.value }), names.includes(label) && dog(label), label))));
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
  const best = Math.max(...scores.map(row => row.total));
  return [el("div", { class: "results" }, scores.map(row => el("article", { class: `panel score${best > 0 && row.total === best ? " first" : ""}` }, dog(row.name), el("h2", {}, row.name), el("p", { class: `total ${tone(row.total)}` }, signed(row.total)), el("p", { class: "muted" }, row.detail),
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
const tabs = (page, games, current) => games?.length > 1 && el("nav", { class: "tabs", "aria-label": "Jeux" }, games.map(game => el("a", { href: `#/${page}/${game.id}`, "aria-current": game.id === current && "page" }, el("img", { src: `/static/art/${game.id}.jpg`, alt: "" }), el("span", {}, game.name))));

async function drawScores(id = "among-legends") {
  setWorld(id);
  const here = location.hash, data = await api(`/api/scores?game=${encodeURIComponent(id)}`);
  if (location.hash !== here) return;
  const dog = dogs([...new Set([...data.board.map(row => row.name), ...data.history.flatMap(game => game.players.map(p => p.name))])]), unit = (data.unit || "Parties").toLowerCase();
  const rank = (row, i) => el("li", { class: row.me ? "me" : null }, el("b", {}, `${i + 1}`), dog(row.name), el("strong", {}, playerLink(row.name)), el("span", {}, `${row.games} ${row.games > 1 ? unit : unit.replace(/s$/, "")}, ${row.wins} ${data.unit ? "gagnée" : "victoire"}${row.wins > 1 ? "s" : ""}`), el("em", {}, `${row.points}`));
  clear(tabs("scores", me.games, id), el("section", { class: "stack" }, el("header", { class: "heading" }, el("h1", {}, data.game), el("strong", { class: "phase" }, data.season)),
      data.board.length ? [podium(data.board), el("ol", { class: "ranks" }, data.board.map(rank))]
        : el("div", { class: "panel empty" }, el("img", { src: "/static/art/dog12.png", alt: "" }), el("h2", {}, "Personne n'a encore marqué"), el("p", {}, "La première partie terminée ouvrira le classement."), el("a", { class: "button", href: "#/" }, "Choisir un jeu"))),
    data.history.length > 0 && el("section", { class: "stack" }, el("h2", {}, data.unit ? "Dernières manches" : "Dernières parties"), el("div", { class: "games-played" }, data.history.map(game => el("article", { class: `panel match ${game.title ? "" : game.won ? "won" : "lost"}` },
        el("header", {}, el("h3", {}, game.title ?? (game.won ? "Victoire" : "Défaite")), el("time", {}, day(game.date))),
        el("ul", { class: "plain lines" }, game.players.map(p => el("li", {}, dog(p.name), el("span", {}, el("strong", {}, p.name), p.role), el("strong", { class: tone(p.points) }, signed(p.points))))))))));
}

// ── Profils ──────────────────────────────────────────────────────────────
const profileHash = name => `#/profil/${encodeURIComponent(name)}`;
// Le serveur envoie les photos quand il connaît les profils ; sans elles, pas de lien.
const playerLink = name => me.avatars ? el("a", { href: profileHash(name) }, name) : name;

function drawMe() {
  $("me").toggleAttribute("aria-current", location.hash.startsWith("#/profil"));
  if (me.avatars) $("me").href = "#/profil";
  $("me").replaceChildren(...(me.avatars ? [dogs([me.name])(me.name)] : []), el("span", {}, me.name));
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
  const badge = b => { const [emoji, ...words] = b.name.split(" "); return el("li", { class: b.done ? "done" : null }, el("i", { "aria-hidden": "true" }, emoji), el("strong", {}, words.join(" ")), el("span", {}, b.text), !b.done && el("small", {}, "À débloquer")); };
  clear(el("section", { class: "profile" }, picture, el("div", { class: "stack" }, el("h1", {}, name), el("p", { class: "bubble" }, played.length ? `${badges.filter(b => b.done).length} succès sur ${badges.length}` : data.mine ? "Tes stats se rempliront après ta première partie." : "Pas encore de partie terminée."))),
    data.mine && el("section", { class: "stack" }, el("h2", {}, "Choisis ton chien"), choices),
    ...played.map(page => el("section", { class: "stack" }, el("h2", {}, page.game), el("div", { class: "panel record" }, el("div", { class: "stats" }, fields(page.stats)),
      el("div", {}, el("h3", {}, "Dernières parties"), el("ul", { class: "plain lines" }, page.history.map(g => el("li", {}, el("span", {}, el("strong", {}, g.role), `${g.won ? "Victoire" : "Défaite"}, ${day(g.date)}`), el("strong", { class: tone(g.points) }, signed(g.points)))))),
      page.roles.length > 0 && el("div", {}, el("h3", {}, "Rôles joués"), el("ul", { class: "played" }, page.roles.map(([role, count]) => el("li", {}, role, el("b", {}, `${count}`)))))))),
    badges.length > 0 && el("section", { class: "stack" }, el("h2", {}, "Succès"), el("ul", { class: "medals" }, [...badges].sort((a, b) => b.done - a.done).map(badge))),
    others.length > 0 && el("section", { class: "stack" }, el("h2", {}, "Le reste de la meute"), el("div", { class: "mates" }, others.map(other => el("a", { href: profileHash(other) }, dog(other), other)))),
    data.mine && el("div", { class: "row" }, el("button", { class: "small", onclick: run(async () => { await api("/api/logout", {}); me = null; route(); }) }, "Se déconnecter")));
}

// ── Règles ───────────────────────────────────────────────────────────────
function drawRules(id) {
  const game = RULES.find(rules => rules.id === id) || RULES[0];
  setWorld(game.id);
  const points = list => el("ul", { class: "worths" }, list.map(([text, n]) => el("li", {}, el("b", { class: tone(n) }, signed(n)), el("span", {}, text))));
  clear(tabs("regles", RULES, game.id),
    el("section", { class: "pitch" }, el("img", { src: `/static/art/${game.id}.jpg`, alt: "" }), el("div", {}, el("h1", {}, game.name), el("p", {}, game.pitch))),
    el("section", { class: "stack" }, el("h2", {}, "Une partie, étape par étape"), el("ol", { class: "steps" }, game.steps.map(([title, text]) => el("li", { class: "panel" }, el("h3", {}, title), el("p", {}, text))))),
    el("section", { class: "stack" }, el("h2", {}, game.rolesTitle || "Les rôles"), el("p", { class: "bubble" }, game.rolesIntro), el("div", { class: "roles" }, game.roles.map(role => el("article", { class: `role r${role.dog}` }, el("div", {}, el("img", { src: `/static/art/dog${role.dog}.png`, alt: "" })), el("h3", {}, role.name), el("p", {}, role.text), el("p", { class: "worth" }, role.points))))),
    game.more.length > 0 && el("section", { class: "more" }, game.more.map(([title, text]) => el("article", { class: "panel" }, el("h3", {}, title), el("p", {}, text)))),
    el("section", { class: "stack" }, el("h2", {}, "Les points"), el("div", { class: "panel" }, points(game.points))),
    el("section", { class: "stack" }, el("h2", {}, "Pour éviter les disputes"), el("div", { class: "questions" }, game.questions.map(([question, answer]) => el("details", { class: "panel" }, el("summary", {}, question), el("p", {}, answer))))));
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
    clear(el("div", { class: "panel empty" }, el("img", { src: "/static/art/dog12.png", alt: "" }), el("h1", {}, "Ce salon n'existe plus"), el("p", {}, "La partie a été annulée, ou le salon est resté vide plus de 3 minutes."), el("a", { class: "button", href: "#/" }, "Retour à l'accueil")));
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
  setWorld();
  $("main").classList.remove("drawing");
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

alerts.setup(draw, draw);
addEventListener("hashchange", route);
start();
