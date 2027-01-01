// Affiche ce que le serveur décrit. Aucune règle de jeu ici : un nouveau jeu n'a pas besoin de toucher à ce fichier.
import * as alerts from "./alerts.js";
import { createBomb } from "./bomb.js";
import { createDen } from "./den.js";
import { createTarot } from "./tarot.js";
import { createDial } from "./dial.js";
import { ask, calmMotion, el } from "./dom.js";
import { GAMES } from "./games.js";
import { openStage, closeStage, tilt } from "./stage.js";
import { createLadder, drawReveal } from "./ladder.js";
import { createPicker } from "./picker.js";
import { createQuiz } from "./quiz.js";
import { closeWheel, moodWheel, pop } from "./react.js";
import { RULES } from "./rules.js";
import { createSketch, exhibition } from "./sketch.js";
import { createSlots } from "./slots.js";
import { createTrivia } from "./trivia.js";

const $ = id => document.getElementById(id);
// Plateaux qui gardent leur élément pendant toute la partie. La clé est celle de l'état envoyé par le serveur, et `own` y liste les actions que le plateau dessine lui-même.
const BOARDS = { sketch: createSketch, circle: createDen, tarot: createTarot };
const boards = {};
let as = null, quiet = false, me = null, socket = null, state = null, retry = 0, retryTimer = 0, lostTimer = 0, lostSaid = false, stateAt = 0, drawn = {}, dial = null, picker = null, ladder = null, bomb = null, quiz = null, trivia = null, shownSheet = null, met = new Set(), failTimer = 0, seat = null, shownSection = null;
try { seat = JSON.parse(sessionStorage.seat || "null"); } catch { /* stockage bloqué */ }

// ── Outils ───────────────────────────────────────────────────────────────
const signed = n => n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0";
const tone = n => n > 0 ? "good" : n < 0 ? "bad" : "muted";

// La photo choisie par le joueur. Sinon, un chien toujours le même pour un pseudo, sauf s'il est déjà pris dans la liste.
const DOGS = ["Hélice", "Aviateur", "Couronne", "Caniche", "Beagle", "Gamer", "Pompier", "Alien", "Fleurs", "Magicien", "Fêtard", "Star"]; // donnés d'office à qui n'a rien choisi
const MORE_DOGS = { 14: "Détective", 15: "Démineur", 16: "Cuistot", 17: "Voyant", 18: "Ninja", 19: "Showman", 20: "Peintre", 21: "Bouffon", 22: "DJ", 23: "Prof", 24: "Ombre", 25: "Démon" };
const dogOf = (names, name) => +dogs(names)(name).className.match(/d(\d+)/)[1];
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
function clear(...content) { $("offline").before($("sound")); $("main").replaceChildren(...content.filter(Boolean)); const tab = document.querySelector(".tabs [aria-current]"); if (tab) tab.parentNode.scrollLeft = tab.offsetLeft - (tab.parentNode.clientWidth - tab.offsetWidth) / 2; }

function fail(message) {
  $("error").textContent = message || ""; $("error").hidden = !message;
  clearTimeout(failTimer);
  if (message) failTimer = setTimeout(fail, 9000); // le message flotte au-dessus de la page
}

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
      if (value && form.elements[name] && form.elements[name].type !== "radio" && !form.querySelector(`[type=checkbox][name="${name}"]`)) form.elements[name].value = value;
  }
}

// Copie un texte, ou ouvre le partage du téléphone pour un lien. `note` dit ce qui s'est passé.
async function give(text, note, done) {
  const isLink = text.startsWith("http");
  if (isLink && navigator.share && matchMedia("(pointer: coarse)").matches) {
    try { await navigator.share({ title: "DOGaming", text: "Viens jouer sur DOGaming", url: text }); return; } catch (error) { if (error.name === "AbortError") return; }
  }
  try { await navigator.clipboard.writeText(text); note.textContent = isLink && localOnly() ? "Lien copié, mais il ne marche que sur ce PC. Pour un ami, ouvre le site par son adresse publique et recommence." : done; }
  catch { note.textContent = `Copie-le à la main : ${text}`; }
}
const localOnly = () => /^(localhost|127\.)/.test(location.hostname);
const inviteLink = room => `${location.origin}/#/invitation/${me.invite}${room ? `/${room}` : ""}`;
const invitation = () => location.hash.match(/^#\/invitation\/(\w+)(?:\/(\w+))?$/);

// ── Connexion ────────────────────────────────────────────────────────────
function drawLogin(signup = Boolean(invitation())) {
  const invited = invitation();
  const send = run(async event => {
    const data = Object.fromEntries(new FormData(event.target));
    await api(signup ? "/api/signup" : "/api/login", data);
    await start();
  });
  clear(el("div", { class: "hero login" }, logo(), el("div", { class: "panel" },
    el("h1", {}, signup ? "Créer ton compte" : "Se connecter"),
    invited && el("p", {}, `${signup ? "Tu es invité ! Choisis un pseudo et un mot de passe" : "Connecte-toi"}${invited[2] ? ", et tu arrives direct dans le salon." : "."}`),
    el("form", { onsubmit: send },
      el("label", {}, "Pseudo", el("input", { name: "name", required: true, maxlength: 20, autocomplete: "username" })),
      el("label", {}, signup ? "Mot de passe (8 caractères minimum)" : "Mot de passe", el("input", { name: "password", type: "password", required: true, minlength: signup ? 8 : null, maxlength: 200, autocomplete: signup ? "new-password" : "current-password" })),
      signup && el("label", {}, "Code d'invitation", el("input", { name: "invite", required: true, autocomplete: "off", value: invited?.[1] })),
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

// ── Espace de l'admin ────────────────────────────────────────────────────
async function rescue(name) {
  const link = `${location.origin}/#/mot-de-passe/${(await api("/api/resets", { name })).token}`, note = el("p", { role: "status", class: "muted" });
  const box = el("dialog", { class: "ask", onclose: () => box.remove() }, el("form", { method: "dialog" }, el("img", { src: "/static/art/dog8.png", alt: "" }), el("p", {}, `Le lien de secours de ${name}`),
    el("input", { readonly: true, value: link, "aria-label": "Lien de secours", onfocus: event => event.target.select() }),
    el("p", { class: "muted" }, localOnly() ? "Ce lien ne marche que sur ce PC. Pour un ami, ouvre le site par son adresse publique et recommence." : `Envoie-le à ${name}, et à personne d'autre. Il marche une seule fois, pendant 24 heures.`), note,
    el("div", { class: "row" }, el("button", { type: "button", class: "primary", onclick: run(async () => { await navigator.clipboard.writeText(link).then(() => { note.textContent = "Lien copié."; }, () => { note.textContent = "Copie le lien sélectionné."; }); }) }, "Copier le lien"), el("button", {}, "Fermer"))));
  document.body.append(box);
  box.showModal();
}

// La clé elle-même ne passe jamais par la page : le serveur dit seulement si Riot l'accepte.
const RIOT_KEY = { ok: ["good", "La clé marche. Les missions d'Among Legends sont vérifiées après chaque partie."], none: ["muted", "Aucune clé dans le fichier .env du site. Les missions restent sur déclaration."], refused: ["bad", "Riot refuse la clé : elle a expiré ou elle est mal copiée. Mets-en une nouvelle dans le fichier .env du site, enregistre, puis vérifie à nouveau."], down: ["muted", "Riot ne répond pas pour l'instant. Réessaie dans quelques minutes."] };
function riotKey() {
  const said = el("p", { role: "status", class: "muted" }, "Elle sert à vérifier les missions après une partie. Une clé de développement expire au bout de 24 heures.");
  const check = run(async () => { said.className = "muted"; said.textContent = "Je demande à Riot…"; const [tone, text] = RIOT_KEY[(await api("/api/riot/check", {})).state]; said.className = tone; said.textContent = text; });
  return el("section", { class: "panel" }, el("h2", {}, "La clé Riot"), said, el("div", { class: "row" }, el("button", { class: "small", onclick: check }, "Vérifier la clé")));
}

async function drawAdmin() {
  const here = location.hash;
  Object.assign(me, await api("/api/me"));
  if (location.hash !== here) return;
  const dog = dogs(me.players), note = el("p", { role: "status", class: "muted" });
  const test = game => run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id, test: true })).code}`; });
  clear(el("h1", {}, "Espace admin"),
    el("section", { class: "panel invite" }, el("img", { src: "/static/art/dog8.png", alt: "" }), el("div", { class: "stack" }, el("h2", {}, "Le code d'invitation"), el("div", { class: "row" }, el("code", {}, me.invite),
      el("button", { class: "small", onclick: run(() => give(inviteLink(), note, "Lien copié.")) }, "Copier le lien"),
      me.manage && el("button", { class: "small", onclick: run(async () => { if (await ask("Changer le code ? L'ancien code et les liens déjà envoyés ne marcheront plus. Les comptes existants ne changent pas.", "Changer le code")) { await api("/api/invite", {}); await drawAdmin(); } }) }, "Changer le code")), note)),
    el("section", { class: "stack" }, el("h2", {}, "Les comptes"), me.players.length ? el("ul", { class: "ranks accounts" }, me.players.map(name => el("li", {}, dog(name), el("strong", {}, playerLink(name)),
      el("button", { class: "small", onclick: run(() => rescue(name)) }, "Mot de passe oublié"),
      me.manage && el("button", { class: "small danger", onclick: run(async () => { if (await ask(`Supprimer le compte de ${name} pour toujours ? Il ne pourra plus se connecter et quittera les classements.`, "Supprimer le compte")) { await api("/api/accounts/delete", { name }); await drawAdmin(); } }) }, "Supprimer")))) : el("p", { class: "bubble" }, "Personne d'autre n'a encore de compte.")),
    riotKey(),
    el("section", { class: "panel" }, el("h2", {}, "Tester un jeu seul"), el("p", { class: "muted" }, "Des robots remplissent le salon et tu peux jouer à la place de chacun. Rien ne compte dans le classement."),
      el("div", { class: "row" }, me.games.map(game => el("button", { class: "small", onclick: test(game) }, `Tester ${game.name}`)))));
}

// ── Accueil ──────────────────────────────────────────────────────────────
function drawHome() {
  if (!$("rooms")) {
    openStage();
    const glide = () => $("games-title").scrollIntoView({ behavior: calmMotion() ? "auto" : "smooth" });
    clear(el("section", { class: "hero" }, el("div", { class: "hero-top" }, el("h1", {}, logo()), el("button", { class: "primary big", onclick: glide }, "Choisir un jeu"))),
      el("section", { class: "stack" }, el("h2", { id: "games-title" }, "À quoi on joue ?"), el("div", { id: "games" })),
      el("section", { id: "open", class: "stack" }, el("h2", { id: "rooms-title" }, "Salons ouverts"), el("div", { id: "rooms" })), el("section", { id: "best", class: "stack" }));
    drawn = {};
    drawBest().catch(() => {}); // le podium est un plus : l'accueil marche sans lui
  }
  const open = game => run(async () => { location.hash = `#/salon/${(await api("/api/rooms", { game: game.id })).code}`; });
  if (seat && !state.rooms.some(room => room.code === seat.code)) keepSeat(null);
  $("open").hidden = !state.rooms.length;
  zone("rooms", [state.rooms, state.games], ([rooms, games]) => rooms.map(room => { const dog = dogs(room.players), id = games.find(game => game.name === room.game)?.id; return el("article", { class: "room", "data-world": id },
    el("div", { class: "heads" }, room.players.map(name => dog(name))), el("h3", {}, `${room.test ? "Test, " : ""}${room.game}`), el("p", {}, `${room.phase === "Lobby" ? "En attente" : room.phase}, ${room.players.length} sur ${room.size}. ${room.players.join(", ")}`),
    el("button", { class: room.open ? "primary cover" : "cover", onclick: () => { location.hash = `#/salon/${room.code}`; } }, room.open ? "Rejoindre" : "Ouvrir")); }));
  const picture = (kind, game) => el("img", { src: `/static/art/${kind}-${game.id}.webp`, alt: "", onerror: event => event.target.remove() }); // un jeu sans image garde son nom
  zone("games", state.games, games => games.map(game => { const star = picture("star", game); star.className = "star"; return el("article", { class: "game" }, el("div", { class: "place" }, picture("card", game)), star,
    el("div", { class: "about" }, el("h3", {}, game.name), GAMES[game.id] && el("p", {}, GAMES[game.id])), el("button", { class: "cover", "aria-label": `Ouvrir un salon ${game.name}`, onclick: open(game) })); }));
  if (!$("code")) $("games").append(el("article", { class: "game guest" }, el("img", { src: "/static/art/dog8.png", alt: "" }), el("h3", {}, "Il manque quelqu'un ?"),
    el("button", { class: "primary", onclick: run(() => give(inviteLink(), $("invited"), "Lien copié. Colle-le à ton pote.")) }, "Inviter un pote"), el("p", { id: "invited", role: "status" }, "ou donne-lui le code ", el("code", { id: "code" }, me.invite))));
  tilt($("games"));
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

let scored = ""; // phase dont les scores sont à l'écran : en arrivant dessus, on remonte voir qui gagne
let roomGame = null; // jeu affiché : le salon peut en changer

// ── Salon ────────────────────────────────────────────────────────────────
function drawRoom() {
  if (!$("room-head") || roomGame !== state.game_id) {
    if ($("room-head")) scrollTo(0, 0);
    roomGame = state.game_id;
    clear(el("section", { id: "scene" }, el("div", { id: "room-head" }), el("div", { id: "latest", "aria-live": "polite" }), el("div", { id: "players" }), el("div", { id: "crew", class: "row" })), el("div", { id: "sound-slot", class: "slot" }),
      ...["results", "picker", "sheet", "dial", "ladder", "bomb", "quiz", "trivia", ...Object.keys(BOARDS), "actions", "evening", "gallery", "board", "cards", "sheets", "inbox"].map(id => el("div", { id, class: "slot stack" })), el("div", { class: "foot" }, el("div", { id: "exits", class: "row" }), el("div", { id: "side" })), el("div", { id: "test-tools" }));
    // Dans un jeu sans voix, il ne reste de ce bloc que « Cacher l'écran ».
    (state.calm ? $("side") : $("sound-slot")).append($("sound"));
    drawn = {}; dial = null; picker = null; ladder = null; bomb = null; quiz = null; trivia = null; stopBoards(); shownSheet = undefined; met = new Set(state.players.map(p => p.id));
  }
  const secret = alerts.isHidden(), waiting = state.phase === "Lobby", chosen = state.actions.find(a => a.fields.some(f => f.look === "map"));
  setWorld(state.game_id || state.game.toLowerCase().replaceAll(" ", "-"));
  $("scene").className = `scene${waiting ? " waiting" : ""}${state.dial || state.ladder || state.bomb || state.quiz || state.trivia || Object.keys(BOARDS).some(key => state[key]) ? " compact" : ""}`;
  // Son rôle secret passe avant tout ; après la game, la voix ne sert plus et descend.
  const voiced = !state.calm, soon = state.elapsed !== null || state.phase === "Draft";
  $("main").classList.toggle("roled", voiced && soon && state.cards.length > 0);
  $("main").classList.toggle("ended", voiced && !waiting && !soon);
  zone("test-tools", state.test ? [state.test, state.players.map(p => [p.id, p.name])] : null, data => data && drawTest(...data));
  zone("room-head", [state.game, state.phase, state.intro, state.elapsed !== null], ([game, phase, intro, timed]) => [
    el("h1", {}, game), el("div", { class: "row" }, !timed && el("strong", { class: "phase" }, phase === "Lobby" ? "Salon" : phase), timed && el("strong", { id: "clock", class: "phase" })), intro && el("p", { class: "bubble" }, intro)]);
  clock();
  // En grand : la phrase choisie par le jeu, sinon le dernier ordre reçu pendant une partie chronométrée. Une fiche se suffit à elle-même.
  const big = state.sheet || (state.circle && !state.scores) ? null : state.headline ?? (state.elapsed !== null ? state.messages[0]?.text || "En attente du prochain ordre." : null);
  zone("latest", [big, state.headline_image], ([text, image]) => {
    if (text === null) return null;
    if (secret) return el("div", { class: "order" }, el("p", { class: "latest" }, "Écran caché."));
    const [first, ...rest] = state.headline ? text.split("\n") : [text];
    return el("div", { class: "order" }, el("div", { class: image ? "pictured" : null }, image && el("img", { src: `/static/art/${image}.png`, alt: "" }), el("p", { class: "latest" }, first)), rest.length > 0 && el("p", { class: "after" }, rest.join("\n")));
  });
  const playing = $("scene").classList.contains("compact"); // pendant le jeu, chaque ligne gagnée remonte le plateau
  zone("players", [state.players, state.size, waiting, playing], ([players, size, room, tight]) => { const dog = dogs(players.map(p => p.name)); return el("ul", { class: "pack", "aria-label": `Joueurs, ${players.length} sur ${size}` }, players.map(p => {
    const fresh = !met.has(p.id); met.add(p.id);
    return el("li", { class: `${p.online ? "" : "away"}${fresh ? " fresh" : ""}` }, dog(p.name), el("strong", {}, p.name), [...p.tags.filter(tag => tag !== "Simulé" && !(tight && tag === "Hôte")), ...(p.online ? [] : ["Absent"])].map(tag => el("span", {}, tag)));
  }), room && Array.from({ length: Math.min(size - players.length, 3, Math.max(1, 6 - players.length)) }, () => el("li", { class: "free-seat" }, el("i"), el("span", {}, "Libre")))); });
  const joined = !state.actions.some(a => a.id === "join"), viewer = state.players.find(p => String(p.id) === as)?.name || me.name;
  keepSeat(joined && state.players.some(p => p.name === viewer) ? { code: state.code, as, game: state.game } : null);
  zone("crew", [waiting && !state.test && state.players.length < state.size ? me.invite : null, state.reactions?.length ? [state.reactions, dogOf(state.players.map(p => p.name), viewer)] : null, state.code, state.actions.some(a => a.ready === false)], ([invite, moods, code, short]) => {
    const note = el("p", { role: "status", class: "bubble" });
    return [moods && moodWheel(...moods, kind => {
      if (socket?.readyState !== WebSocket.OPEN) return false;
      socket.send(JSON.stringify({ react: kind }));
      showMood(viewer, kind);
      return true;
    }), invite && el("button", { class: short ? "primary" : null, onclick: run(() => give(inviteLink(code), note, "Lien copié. Il mène tout droit dans ce salon.")) }, "Inviter un pote"), invite && note];
  });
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
  drawLadder(secret ? null : state.ladder);
  drawBomb(secret ? null : state.bomb);
  drawQuiz(secret ? null : state.quiz);
  drawTrivia(secret ? null : state.trivia);
  const ending = state.scores ? state.phase : "";
  if (ending && ending !== scored) requestAnimationFrame(() => scrollTo(0, 0));
  scored = ending;
  const own = new Set();
  for (const key of Object.keys(BOARDS)) { drawBoardOf(key, secret ? null : state[key]); for (const id of state[key]?.own || []) own.add(id); }
  zone("gallery", state.game_id === "dessin" && state.scores && !secret ? state.scores.length : null, shown => shown && exhibition());
  zone("board", state.board, board => board && drawBoard(board));
  zone("cards", state.cards, cards => secret ? null : cards.map(card => { const role = RULES.find(game => game.id === state.game_id)?.roles.find(one => card.title.includes(one.name)), text = [el("h2", {}, card.title), el("p", {}, card.text), fields(card.fields)];
    return role ? el("article", { class: `panel secret r${role.dog}` }, el("div", {}, el("img", { src: `/static/art/dog${role.dog}.png`, alt: "" })), el("div", { class: "stack" }, text)) : el("article", { class: "panel" }, text); }));
  // Sortir du salon ne doit pas ressembler à jouer : ces boutons vont tout en bas.
  const leaves = a => a.kind === "danger" || ["leave", "claim_host"].includes(a.id), rest = state.actions.filter(a => a !== chosen && !own.has(a.id) && !leaves(a) && !a.fields.some(f => ["ladder", "bomb", "quiz", "trivia"].includes(f.look)) && !(state.trivia && a.kind === "primary" && a.id !== "join"));
  zone("actions", rest, actions => { if (secret || !actions.length) return null; const forms = actions.filter(a => a.fields.length), plain = actions.filter(a => !a.fields.length);
    return [forms.length > 0 && el("div", { class: "forms" }, forms.map(a => drawAction(a))), plain.length > 0 && el("div", { class: "go" }, plain.map(a => drawAction(a)))]; });
  zone("evening", secret ? null : state.evening, drawEvening);
  zone("exits", state.actions.filter(leaves), actions => actions.map(a => drawAction(a)));
  zone("inbox", state.messages.map(({ id, title, text }) => ({ id, title, text })), items => !secret && items.length > 0 && el("div", { class: "panel" }, el("h2", {}, "Tes messages"), el("ul", { class: "plain" }, items.map(m => el("li", {}, el("strong", {}, m.title), el("span", {}, m.text))))));
  zone("results", [state.scores, state.table, state.notes], drawResults);
}

// Entre deux parties : qui mène la soirée, et le prochain jeu sans refaire de salon.
function drawEvening(evening) {
  if (!evening) return null;
  const { crowns, games, count } = evening, dog = dogs(state.players.map(p => p.name));
  return [crowns.length > 0 && el("div", { class: "crowns" }, el("strong", {}, "Victoires de la soirée"), el("ul", {}, crowns.map(([name, n]) => el("li", {}, dog(name), name, el("b", {}, `${n}`))))),
    games.length > 0 && el("button", { class: "switch", onclick: () => pickGame(games, count) }, "Changer de jeu")];
}
function pickGame(games, count) {
  const code = state.code, box = el("dialog", { class: "swap", "aria-label": "Changer de jeu", onclose: () => box.remove(), onclick: event => { if (event.target === box) box.close(); } },
    el("h2", {}, "On joue à quoi ?"), el("p", {}, "Tout le monde te suit, sans refaire de salon."),
    el("div", { class: "swap-games" }, games.map(game => el("button", { type: "button", disabled: count > game.size, onclick: run(async () => { await api(`/api/rooms/${code}/game`, { game: game.id }); box.close(); }) }, el("img", { src: `/static/art/${game.id}.jpg`, alt: "" }), el("strong", {}, game.name), count > game.size && el("small", {}, `${game.size} joueurs max`)))),
    el("div", { class: "row" }, el("button", { type: "button", onclick: () => box.close() }, "Rester ici")));
  document.body.append(box); box.showModal();
}

// Le chien sort du bas de l'écran, à la place du joueur dans la meute.
function showMood(name, kind) {
  const names = state.players.map(p => p.name), i = names.indexOf(name);
  if (i >= 0) pop(name, dogOf(names, name), kind, (i + 1) / (names.length + 1));
}

// Le salon où l'on joue : la barre du haut y ramène depuis les autres pages.
function keepSeat(wanted) {
  if (JSON.stringify(seat) === JSON.stringify(wanted)) return;
  seat = wanted;
  try { sessionStorage.seat = JSON.stringify(seat); } catch { /* stockage bloqué */ }
  drawBack();
}
function drawBack() {
  $("back").hidden = !seat || location.hash.startsWith("#/salon/");
  if (seat) { $("back").textContent = "Retour au salon"; $("back").href = `#/salon/${seat.code}${seat.as ? `/${seat.as}` : ""}`; }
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

// Amène une zone sous les yeux, une fois qu'elle est dessinée.
const show = id => requestAnimationFrame(() => $(id)?.scrollIntoView({ behavior: calmMotion() ? "auto" : "smooth", block: "start" }));

// L'échelle garde aussi son élément ; la révélation, elle, ne se joue qu'une fois par manche.
function drawLadder(data) {
  const playing = data && !data.result;
  if (!playing) ladder = null;
  if (playing) {
    if (!ladder) {
      const mine = ladder = createLadder(slot => api(`/api/rooms/${state.code}/act`, { action: "place", as, tool: false, data: slot }).then(() => true, error => { if (ladder === mine) fail(error.message); return false; }));
      $("ladder").replaceChildren(ladder.node); drawn.ladder = "";
      show("ladder");
    }
    ladder.update(data);
  } else zone("ladder", data || null, shown => {
    if (!shown) return null;
    show("ladder");
    return drawReveal(shown, dogs(state.players.map(p => p.name)));
  });
}

function stopBoards() { for (const key of Object.keys(boards)) { boards[key].stop?.(); delete boards[key]; } }
function drawBoardOf(key, data) {
  if (!data) { boards[key]?.stop?.(); delete boards[key]; $(key).replaceChildren(); return; }
  if (!boards[key]) {
    const code = state.code, viewer = as;
    boards[key] = BOARDS[key]({
      act: (action, values = {}) => api(`/api/rooms/${code}/act`, { action, as: viewer, tool: false, data: values }).catch(error => { fail(error.message); throw error; }),
      live: value => { if (socket?.readyState !== WebSocket.OPEN) return false; socket.send(JSON.stringify({ live: value })); return true; },
    });
    $(key).replaceChildren(boards[key].node);
    show(key);
  }
  boards[key].update(data, dogs(state.players.map(p => p.name)), state);
}

function drawQuiz(data) {
  if (!data) { quiz = null; $("quiz").replaceChildren(); return; }
  if (!quiz) {
    const code = state.code, viewer = as;
    quiz = createQuiz(choice => api(`/api/rooms/${code}/act`, { action: "pick", as: viewer, tool: false, data: { choice } }).catch(error => { fail(error.message); throw error; }));
    $("quiz").replaceChildren(quiz.node);
    show("quiz");
  }
  quiz.update(data, dogs(state.players.map(p => p.name)));
}

// Le bouton « Question suivante » est dans la correction : sinon il passerait sous la liste des joueurs.
function drawTrivia(data) {
  if (!data) { trivia = null; $("trivia").replaceChildren(); return; }
  if (!trivia) {
    const code = state.code, viewer = as;
    trivia = createTrivia((action, values) => api(`/api/rooms/${code}/act`, { action, as: viewer, tool: false, data: values }).catch(error => { fail(error.message); throw error; }));
    $("trivia").replaceChildren(trivia.node);
    show("trivia");
  }
  trivia.update(data, dogs(state.players.map(p => p.name)), state.actions.find(a => a.kind === "primary" && a.id !== "join"));
}

// La bombe garde son élément pendant toute la manche : sur téléphone, le clavier reste ouvert.
function drawBomb(data) {
  if (!data) { bomb?.stop(); bomb = null; $("bomb").replaceChildren(); return; }
  if (!bomb) {
    const code = state.code, viewer = as;
    bomb = createBomb({
      send: word => api(`/api/rooms/${code}/act`, { action: "word", as: viewer, tool: false, data: { word } }),
      type: text => socket?.readyState === WebSocket.OPEN && socket.send(JSON.stringify({ live: text })),
    });
    $("bomb").replaceChildren(bomb.node);
    show("bomb");
  }
  bomb.update(data, dogs(state.players.map(p => p.name)));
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
  const settings = action.fields.length > 0 && el("div", { class: action.fields.length > 1 ? "fields" : "stack" }, action.fields.map(f => f.type === "checks" ? drawChecks(f) : f.type === "select" && f.options.length <= 12 ? drawOptions(f) : el("label", { class: f.wide ? "wide" : null }, f.label, drawField(action, f))));
  const folded = action.id === "start" && state.phase !== "Lobby"; // manche suivante : les réglages sont déjà bons, un clic suffit
  return el("form", { "data-id": (tool ? "test-" : "") + action.id, class: action.fields.length ? "panel" : null, onsubmit: send },
    folded ? el("details", {}, el("summary", {}, "Changer les réglages"), settings) : settings,
    action.note && el("p", { class: "muted" }, action.note), el("div", { class: "row" }, el("button", { disabled: action.ready === false, class: `${action.kind}${!tool && action.kind === "primary" ? " big" : ""}` }, action.label)));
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
  return [el("input", { name: f.name, required: !f.optional, maxlength: f.max, list: f.suggestions ? list : null, value: f.value, autocomplete: "off" }),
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
  const rank = (row, i) => el("li", { class: row.me ? "me" : null }, el("b", {}, `${i + 1}`), dog(row.name), el("strong", {}, playerLink(row.name)), el("span", {}, `${row.games} ${row.games > 1 ? unit : unit.replace(/s$/, "")}, ${row.wins} ${data.won || (data.unit ? "gagnée" : "victoire")}${row.wins > 1 ? "s" : ""}`), el("em", {}, `${row.points}`));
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
  $("me").replaceChildren(dogs([me.name])(me.name), el("span", {}, me.name));
  $("admin-link").hidden = !me.admin;
  mark();
}

// Le trait doré glisse d'une page à l'autre.
function mark() {
  const here = location.hash.match(/^#\/(scores|regles|admin|profil)/)?.[0] || "#/", links = [...document.querySelectorAll("#top nav a")];
  for (const link of links) { if (link.hash === here) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current"); }
  const on = links.find(link => link.hash === here), pill = $("mark");
  if (!on || $("top").hidden) return;
  pill.style.setProperty("--x", `${on.offsetLeft}px`); pill.style.setProperty("--w", `${on.offsetWidth}px`);
  if (pill.hidden) { pill.hidden = false; requestAnimationFrame(() => requestAnimationFrame(() => pill.classList.add("glides"))); } // la première fois, elle est déjà en place
}
new ResizeObserver(mark).observe(document.querySelector("#top nav"));

async function drawProfile(link) {
  let wanted = "";
  try { wanted = decodeURIComponent(link || ""); } catch { throw new Error("Ce lien de profil est incomplet."); }
  const here = location.hash, data = await api(`/api/profile?name=${encodeURIComponent(wanted || me.name)}`);
  if (location.hash !== here) return;
  const { name } = data, pages = data.pages || [data], badges = [...pages.flatMap(page => page.badges), ...(data.trophies || [])], played = pages.filter(page => page.stats.length), others = data.everyone.filter(other => other !== name), dog = dogs(data.everyone);
  const total = played.reduce((sum, page) => sum + (page.count || 0), 0), favorite = [...played].sort((a, b) => b.count - a.count)[0], won = badges.filter(b => b.done).length;
  const picture = el("div", { class: "portrait" }), choices = el("div", { class: "choices" }), offered = (me.dogs || DOGS.map((_, i) => i)).map(i => [i, DOGS[i] || MORE_DOGS[i]]).filter(([, label]) => label);
  const kennel = el("section", { class: "stack", hidden: name in (me.avatars || {}) }, el("h2", {}, "Choisis ton chien"), choices);
  const change = data.mine && el("button", { type: "button", "aria-expanded": String(!kennel.hidden), onclick: () => { kennel.hidden = !kennel.hidden; change.setAttribute("aria-expanded", String(!kennel.hidden)); if (!kennel.hidden) kennel.scrollIntoView({ behavior: "smooth", block: "nearest" }); } }, "Changer de chien");
  const paint = () => {
    const mine = dogOf([name], name);
    picture.className = `portrait d${mine}`;
    picture.replaceChildren(face(mine, "huge"));
    choices.replaceChildren(...offered.map(([i, label]) => el("button", { "aria-pressed": String(me.avatars[name] === i), onclick: run(async () => {
      await api("/api/avatar", { avatar: i });
      me.avatars = { ...me.avatars, [name]: i };
      paint(); drawMe();
      choices.querySelector("[aria-pressed=true]").focus({ preventScroll: true });
    }) }, face(i), label)));
  };
  paint();
  const badge = b => { const [emoji, ...words] = b.name.split(" "); return el("li", { class: b.done ? "done" : null }, el("i", { "aria-hidden": "true" }, emoji), el("strong", {}, words.join(" ")), el("span", {}, b.text), !b.done && el("small", {}, b.progress || "À débloquer")); };
  // Un seul jeu affiché à la fois : on en change en touchant son chien.
  const sheet = el("div", { class: "panel record" }), picks = played.map(page => el("button", { type: "button", onclick: () => turn(page) }, el("img", { src: `/static/art/star-${page.id}.webp`, alt: "" }), el("span", {}, page.game)));
  const turn = page => {
    picks.forEach((button, i) => button.setAttribute("aria-pressed", String(played[i] === page)));
    sheet.replaceChildren(el("div", { class: "stats" }, fields(page.stats)),
      el("div", { class: page.roles.length ? null : "pf-only" }, el("h3", {}, "Dernières parties"), el("ul", { class: "plain lines" }, page.history.map(g => el("li", {}, el("span", {}, el("strong", {}, g.role), `${g.won ? "Victoire" : "Défaite"}, ${day(g.date)}`), el("strong", { class: tone(g.points) }, signed(g.points)))))),
      page.roles.length > 0 ? el("div", {}, el("h3", {}, "Rôles joués"), el("ul", { class: "played" }, page.roles.map(([role, count]) => el("li", {}, role, el("b", {}, `${count}`))))) : "");
  };
  if (favorite) turn(favorite);
  clear(el("section", { class: "profile" }, picture, el("div", { class: "stack" }, el("h1", {}, name),
      played.length ? el("ul", { class: "pf-facts" }, el("li", {}, el("b", {}, `${total}`), total > 1 ? "manches jouées" : "manche jouée"), el("li", {}, el("b", {}, `${played.length}`), played.length > 1 ? "jeux essayés" : "jeu essayé"), el("li", {}, el("b", {}, `${won} sur ${badges.length}`), "succès"), el("li", {}, el("b", {}, favorite.game), "jeu préféré"))
        : el("p", {}, data.mine ? "Tes stats se rempliront après ta première partie." : "Pas encore de partie terminée."),
      data.mine && el("div", { class: "row" }, change, el("button", { class: "small", onclick: run(async () => { await api("/api/logout", {}); me = null; keepSeat(null); route(); }) }, "Se déconnecter")))),
    data.mine && kennel,
    played.length > 0 && el("section", { class: "stack" }, el("h2", {}, data.mine ? "Tes jeux" : "Ses jeux"), played.length > 1 && el("div", { class: "pf-games" }, picks), sheet),
    data.riot && (data.mine || data.riot.name) && drawRiot(data),
    badges.length > 0 && el("section", { class: "stack" }, el("header", { class: "heading" }, el("h2", {}, "Succès"), el("strong", { class: "phase" }, `${won} sur ${badges.length}`)), won > 0 && el("ul", { class: "medals" }, badges.filter(b => b.done).map(badge)), won < badges.length && el("details", { class: "medals-left", open: won === 0 }, el("summary", {}, `Encore ${badges.length - won} à débloquer`), el("ul", { class: "medals" }, badges.filter(b => !b.done).sort((a, b) => (b.near || 0) - (a.near || 0)).map(badge)))),
    others.length > 0 && el("section", { class: "stack" }, el("h2", {}, "Le reste de la meute"), el("div", { class: "mates" }, others.map(other => el("a", { href: profileHash(other) }, dog(other), other)))));
}

// Le pseudo LoL : il sert à vérifier les missions d'Among Legends après la partie.
function drawRiot({ mine, riot }) {
  if (!mine) return el("section", { class: "panel riot" }, el("h2", {}, "Sur League of Legends"), el("p", { class: "lol-name" }, riot.name));
  const note = el("p", { role: "status", class: "muted" }, riot.checks ? "Après une partie d'Among Legends, le site retrouve votre game chez Riot et vérifie les missions tout seul. Ton pseudo est visible par les joueurs du site." : "Le site n'a pas de clé Riot pour l'instant : les missions restent sur déclaration.");
  const input = el("input", { name: "riot", value: riot.name, placeholder: "Pseudo#EUW", maxlength: 24, autocomplete: "off", spellcheck: "false", "aria-label": "Ton pseudo LoL, avec ce qui suit le #" });
  const save = name => run(async event => { const { said } = await api("/api/riot", { name: name ?? input.value }); if (name === "") input.value = ""; note.textContent = said; });
  return el("section", { class: "panel riot" }, el("h2", {}, "Ton pseudo LoL"), el("form", { class: "tell", onsubmit: save() }, input, el("button", { class: "primary" }, "Relier")), note, riot.name && el("div", { class: "row" }, el("button", { class: "small", onclick: save("") }, "Oublier ce pseudo")));
}

// ── Règles ───────────────────────────────────────────────────────────────
function drawRules(id) {
  const offered = RULES.filter(rules => !me.games || me.games.some(game => game.id === rules.id)), game = offered.find(rules => rules.id === id) || offered[0]; // seulement les jeux que ce serveur propose
  setWorld(game.id);
  const points = list => el("ul", { class: "worths" }, list.map(([text, n]) => el("li", {}, el("b", { class: tone(n) }, signed(n)), el("span", {}, text))));
  clear(tabs("regles", offered, game.id),
    el("section", { class: "pitch" }, el("img", { src: `/static/art/${game.id}.jpg`, alt: "" }), el("div", {}, el("h1", {}, game.name), el("p", {}, game.pitch))),
    el("section", { class: "stack" }, el("h2", {}, "Une partie, étape par étape"), el("ol", { class: "steps" }, game.steps.map(([title, text]) => el("li", { class: "panel" }, el("h3", {}, title), el("p", {}, text))))),
    el("section", { class: "stack" }, el("h2", {}, game.rolesTitle || "Les rôles"), el("p", { class: "bubble" }, game.rolesIntro), el("div", { class: "roles" }, game.roles.map(role => el("article", { class: `role r${role.dog}` }, el("div", {}, el("img", { src: `/static/art/dog${role.dog}.png`, alt: "" })), el("h3", {}, role.name), el("p", {}, role.text), el("p", { class: "worth" }, role.points))))),
    game.more.length > 0 && el("section", { class: "more" }, game.more.map(([title, text]) => el("article", { class: "panel" }, el("h3", {}, title), el("p", {}, text)))),
    el("section", { class: "stack" }, el("h2", {}, "Les points"), el("div", { class: "panel" }, points(game.points))),
    el("section", { class: "stack" }, el("h2", {}, "Pour éviter les disputes"), el("div", { class: "questions" }, game.questions.map(([question, answer]) => el("details", { class: "panel" }, el("summary", {}, question), el("p", {}, answer))))));
}

// ── Mise à jour du site ──────────────────────────────────────────────────
// Une page ouverte avant une mise à jour ne connaît pas les nouveaux jeux. Elle se recharge seule quand ça ne gêne personne ; en pleine partie, elle le propose.
let stale = false;
function refreshIfOld() {
  stale = Boolean(state.version) && state.version !== document.querySelector("meta[name=version]").content;
  if (!stale) { $("stale").hidden = true; return false; }
  if (state.type === "room" && state.phase !== "Lobby" && roomGame === state.game_id) { $("stale").hidden = false; return false; }
  try {
    if (sessionStorage.fresh === state.version) return stale = false; // déjà rechargée pour cette version : on n'insiste pas
    sessionStorage.fresh = state.version;
  } catch { return stale = false; } // stockage bloqué
  location.reload();
  return true;
}
$("stale").querySelector("button").onclick = () => location.reload();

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
    if (message.type === "reaction") return state?.type === "room" && showMood(message.by, message.kind);
    if (message.type === "live") return Object.values(boards).find(board => board.live)?.live(message) ?? (bomb ? bomb.live(message) : dial?.live(message, () => dogs(state.players.map(p => p.name))(message.by)));
    state = message; stateAt = performance.now();
    if (refreshIfOld()) return;
    if (state.invite) me.invite = state.invite;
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
    keepSeat(null);
    clear(el("div", { class: "panel empty" }, el("img", { src: "/static/art/dog12.png", alt: "" }), el("h1", {}, "Ce salon n'existe plus"), el("p", {}, "La partie a été annulée, ou le salon est resté vide plus de 3 minutes."), el("a", { class: "button", href: "#/" }, "Retour à l'accueil")));
  } else if (state.type === "home") drawHome();
  else { drawRoom(); alerts.receive(`${state.code}/${as || ""}`, state.messages, quiet, state.calm); quiet = false; }
}

// ── Navigation ───────────────────────────────────────────────────────────
function route() {
  if (stale) return location.reload(); // on change de page : le bon moment pour prendre la nouvelle version
  disconnect();
  fail();
  state = null; drawn = {};
  $("top").hidden = !me;
  const reset = location.hash.match(/^#\/mot-de-passe\/([\w-]+)$/);
  if (reset) return drawReset(reset[1]);
  if (me && invitation()) history.replaceState(null, "", invitation()[2] ? `#/salon/${invitation()[2]}` : "#/"); // invité et connecté : tout droit dans le salon
  const room = me && location.hash.match(/^#\/salon\/(\w+)(?:\/(-?\d+))?$/);
  $("sound").hidden = !room;
  bomb?.stop(); bomb = null; stopBoards();
  setWorld();
  if (!me || !/^#?\/?$/.test(location.hash)) closeStage();
  $("main").classList.remove("drawing");
  clear();
  if (!me) return drawLogin();
  drawMe();
  drawBack();
  $("pops").replaceChildren();
  closeWheel();
  const section = location.hash.split("/")[1] || "";
  if (section !== shownSection) { scrollTo(0, 0); shownSection = section; }
  const page = location.hash.match(/^#\/(scores|regles)(?:\/([\w-]+))?$/);
  if (page?.[1] === "scores") return drawScores(page[2]).catch(error => fail(error.message));
  if (page) return drawRules(page[2]);
  if (location.hash === "#/admin" && me.admin) return drawAdmin().catch(error => fail(error.message));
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
$("error").onclick = () => fail();
addEventListener("hashchange", route);
const scrolled = () => document.body.classList.toggle("scrolled", scrollY > 24);
addEventListener("scroll", scrolled, { passive: true }); scrolled();
start();
