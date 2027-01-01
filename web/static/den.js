// L'Imposteur : ta carte, puis la meute en cercle avec ses indices en bulles. On vote en touchant un chien.
import { calmMotion, el } from "./dom.js";

const ROLES = { meute: "De la meute", imposteur: "L'imposteur", saddoggo: "Le SadDoggo" };
let covered = false; // carte retournée : utile quand on joue dans la même pièce

export function createDen({ act }) {
  const node = el("section", { class: "den" }), top = el("div", { class: "hand" }), pack = el("ul", { class: "seats" });
  node.append(top, pack);
  let data = null, dog = null, aimed = null, step = "", seen = "", busy = false;

  async function send(action, values) {
    if (busy) return;
    busy = true;
    try { await act(action, values); aimed = null; } catch { /* le message est déjà affiché */ } finally { busy = false; }
  }

  function card() {
    const word = data.sad ? "Aucun mot" : data.word;
    return el("button", { type: "button", class: `word-card${covered ? " covered" : ""}${data.sad ? " sad" : ""}`, "aria-pressed": String(covered), onclick: () => { covered = !covered; paintTop(); } },
      covered ? [el("img", { src: "/static/art/dog11.png", alt: "" }), el("span", {}, "Carte cachée, touche pour la voir")]
        : [el("span", {}, data.theme), data.sad && el("img", { src: "/static/art/dog12.png", alt: "" }), el("strong", {}, word), el("span", {}, data.sad ? "Tu es le SadDoggo : bluffe" : "Touche pour cacher")]);
  }

  // Ce qu'il y a à faire maintenant, dit une seule fois.
  function prompt() {
    const speaker = data.seats.find(seat => seat.speaking), target = data.seats.find(seat => seat.id === aimed), voted = data.seats.filter(seat => seat.voted).length, alive = data.seats.filter(seat => !seat.out).length;
    const news = data.news && el("p", { class: "news" }, data.news);
    if (data.can === "clue" || data.can === "guess") {
      const clue = data.can === "clue", input = el("input", { maxlength: data.max, autocomplete: "off", autocapitalize: "none", spellcheck: "false", enterkeyhint: "send", "aria-label": clue ? "Ton indice, en un seul mot" : "Le mot de la meute", placeholder: clue ? "Un seul mot" : "Le mot de la meute" });
      if (matchMedia("(hover: hover)").matches) requestAnimationFrame(() => input.focus({ preventScroll: true }));
      return [news, el("h2", {}, clue ? "À toi, donne un indice" : "Démasqué ! Devine le mot de la meute"), el("form", { class: "tell", onsubmit: event => { event.preventDefault(); const text = input.value.trim(); if (text) send(data.can, { text }); else input.focus(); } }, input, el("button", { class: "primary" }, clue ? "Dire" : "Tenter")),
        el("p", { class: "muted" }, clue ? "Assez précis pour que la meute te reconnaisse, assez vague pour ne pas donner le mot." : "Un seul essai. Les petites fautes passent.")];
    }
    if (data.step === "vote") return [news, el("h2", {}, data.can !== "vote" ? "La meute vote" : data.mine !== null && !target ? "Vote enregistré" : "Qui est l'infiltré ?"),
      data.can === "vote" && (target ? el("button", { type: "button", class: "primary big", onclick: () => send("vote", { who: String(aimed) }) }, `Voter contre ${target.name}`) : el("p", {}, data.mine === null ? "Débattez, puis touche le chien que tu veux éliminer." : "Tu peux encore changer d'avis en touchant un autre chien.")),
      el("p", { class: "muted", role: "status" }, `${voted} vote${voted > 1 ? "s" : ""} sur ${alive}`)];
    if (data.step === "guess") return [news, el("h2", {}, `${data.seats.find(seat => seat.guessing)?.name} cherche le mot…`)];
    return [news, el("h2", {}, `C'est à ${speaker?.name} de parler`), el("p", { class: "muted" }, `${data.turn}. Compare les indices avec ton mot.`)];
  }

  function paintTop() { top.replaceChildren(...[data.word || data.sad ? card() : null, el("div", { class: "prompt" }, prompt())].filter(Boolean)); }

  function seat(one) {
    const state = one.role ? ROLES[one.role] : one.guessing ? "Devine…" : one.speaking ? "Réfléchit…" : data.step === "vote" && one.voted ? "A voté" : one.me ? "Toi" : "";
    const body = [el("div", { class: "speech" }, one.clues.map(([turn, text]) => el("p", { class: text ? null : "mute", title: turn }, text || "Rien dit")), one.speaking && el("p", { class: "dots", "aria-label": "Réfléchit" }, el("i"), el("i"), el("i"))),
      dog(one.name), el("strong", {}, one.name), el("span", { class: "state" }, state),
      one.against.length > 0 && el("span", { class: "against", role: "img", "aria-label": `Voté par ${one.against.join(", ")}` }, one.against.map(name => dog(name)))];
    const aim = aimed === one.id || (aimed === null && data.mine === one.id);
    return el("li", { class: [one.speaking && "speaks", one.out && "gone", aim && "aimed", one.role && `is-${one.role}`].filter(Boolean).join(" ") || null, "data-id": one.id },
      one.choice ? el("button", { type: "button", "aria-pressed": String(aim), "aria-label": `Viser ${one.name}`, onclick: () => { aimed = one.id; paint(); } }, body) : el("div", {}, body));
  }

  function paint() { paintTop(); pack.replaceChildren(...data.seats.map(seat)); }

  function update(next, dogOf) {
    const now = JSON.stringify(next), told = new Set(data?.number === next.number ? data.seats.flatMap(one => one.clues.map(([turn]) => `${one.id}/${turn}`)) : []), first = !data;
    if (now === seen) return;
    const typed = top.querySelector("input")?.value, before = step;
    data = next; dog = dogOf; seen = now; step = `${data.number}/${data.step}/${data.turn}/${data.can}`;
    if (step !== before) aimed = null;
    top.hidden = data.step === "result";
    paint();
    const input = top.querySelector("input");
    if (input && typed && step === before) input.value = typed;
    if (first || calmMotion()) return;
    for (const one of data.seats) one.clues.forEach(([turn], i) => { if (!told.has(`${one.id}/${turn}`)) pack.querySelector(`[data-id="${one.id}"] .speech`)?.children[i]?.animate([{ transform: "translateY(16px) scale(.5)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 380, easing: "cubic-bezier(.2, 1.4, .4, 1)" }); });
  }
  return { node, update };
}
