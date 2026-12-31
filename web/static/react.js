// Les émotes : le chien d'un joueur surgit en bas de l'écran chez tout le monde.
import { el } from "./dom.js";

export const MOODS = { ouaf: ["Aboyer", "Ouaf !"], rire: ["Rire", "Ha ha !"], snif: ["Pleurer", "Snif…"], grrr: ["Grogner", "Grrr !"],
  coeur: ["Envoyer de l'amour", "Je t'aime !"], quoi: ["Être choqué", "Quoi ?!"], dodo: ["Dormir", "Zzz…"], gg: ["Féliciter", "GG !"] };
const SHOWN = 2300; // millisecondes
const out = new Map(); // un seul chien à la fois par joueur

// `dog` : numéro du chien. `at` : place dans la largeur de l'écran, de 0 à 1.
export function pop(name, dog, kind, at) {
  if (!MOODS[kind]) return;
  out.get(name)?.remove();
  const node = el("div", { class: `pop ${kind}` }, el("strong", {}, MOODS[kind][1]), el("img", { src: `/static/art/dog${dog}-${kind}.png`, alt: "" }), el("span", {}, name));
  node.style.setProperty("--at", at);
  out.set(name, node);
  document.getElementById("pops").append(node);
  setTimeout(() => { node.remove(); if (out.get(name) === node) out.delete(name); }, SHOWN);
}

// La roue : un bouton, ou la touche T maintenue, ouvre toutes les émotes autour du chien. `send` rend faux si l'émote n'est pas partie.
let current = null, wheel = null, restUntil = 0, mouse = null;

export function moodWheel(kinds, dog, send) {
  const list = kinds.filter(kind => MOODS[kind]), button = el("button", { type: "button", class: "emotes", "aria-haspopup": "dialog", title: "Émotes (maintiens la touche T)", "aria-label": "Ouvrir la roue des émotes", onclick: () => open() }, el("img", { src: `/static/art/dog${dog}-${list[1] || list[0]}.png`, alt: "" }));
  current = { list, dog, send, button };
  for (const kind of list) new Image().src = `/static/art/dog${dog}-${kind}.png`; // prêtes avant la première ouverture
  return button;
}

function open(at) {
  if (wheel || !current?.button.isConnected || document.querySelector("dialog[open]")) return;
  const { list, dog, send, button } = current, step = 360 / list.length, before = document.activeElement;
  const label = el("strong", { "aria-live": "polite" }, "Choisis"), ring = el("div", { class: "ring" }), node = el("div", { class: "wheel", tabindex: "-1", role: "dialog", "aria-modal": "true", "aria-label": "Émotes" }, ring);
  const size = Math.min(innerWidth - 24, innerHeight - 40, 500), half = size / 2, clamp = (v, max) => Math.min(Math.max(v, half + 12), Math.max(half + 12, max - half - 12));
  const x = clamp(at?.x ?? innerWidth / 2, innerWidth), y = clamp(at?.y ?? innerHeight / 2, innerHeight);
  let pick = -1;
  const choose = i => { if (i === pick) return; pick = i; items.forEach((item, n) => item.classList.toggle("on", n === i)); ring.classList.toggle("picked", i >= 0); if (i >= 0) ring.style.setProperty("--turn", `${i * step}deg`); label.textContent = i >= 0 ? MOODS[list[i]][1] : "Choisis"; };
  const close = () => { if (!wheel) return; wheel = null; node.remove(); (before?.isConnected ? before : button).focus?.({ preventScroll: true }); };
  const fire = i => { close(); if (i < 0 || Date.now() < restUntil) return; if (send(list[i])) restUntil = Date.now() + 750; }; // le serveur refuse les émotes trop rapprochées
  const items = list.map((kind, i) => { const item = el("button", { type: "button", "aria-label": MOODS[kind][0], onfocus: () => choose(i), onclick: event => { event.stopPropagation(); fire(i); } }, el("img", { src: `/static/art/dog${dog}-${kind}.png`, alt: "" })); item.style.setProperty("--a", `${i * step}deg`); return item; });
  ring.append(el("i"), ...items, el("div", { class: "hub" }, label));
  for (const [key, value] of [["--size", `${size}px`], ["--left", `${x}px`], ["--up", `${y}px`], ["--step", `${step}deg`]]) ring.style.setProperty(key, value);
  const aim = event => { const dx = event.clientX - x, dy = event.clientY - y, far = Math.hypot(dx, dy); return far < size * .17 || far > size * .62 ? -1 : Math.round((Math.atan2(dx, -dy) * 180 / Math.PI + 360) / step) % list.length; };
  node.onpointermove = event => choose(aim(event));
  node.onclick = event => fire(aim(event));
  node.onkeydown = event => {
    if (event.key === "Escape") close();
    const move = { ArrowRight: 1, ArrowDown: 1, Tab: event.shiftKey ? -1 : 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (move) { event.preventDefault(); items[(Math.max(pick, move > 0 ? -1 : 0) + move + list.length) % list.length].focus(); }
  };
  document.body.append(node);
  wheel = { close, fire: () => fire(pick), picked: () => pick >= 0, since: Date.now() };
  (at ? node : items[0]).focus({ preventScroll: true });
  choose(-1);
}
export const closeWheel = () => wheel?.close();

const typing = event => event.target.closest?.("input:not([type=radio], [type=checkbox]), select, textarea");
addEventListener("pointermove", event => { mouse = { x: event.clientX, y: event.clientY }; }, { passive: true });
addEventListener("keydown", event => { if (event.key.toLowerCase() !== "t" || event.repeat || event.ctrlKey || event.metaKey || event.altKey || typing(event)) return; if (wheel) wheel.close(); else open(mouse || {}); });
// Relâcher sur une émote l'envoie. Un appui bref laisse la roue ouverte.
addEventListener("keyup", event => { if (event.key.toLowerCase() !== "t" || !wheel) return; if (wheel.picked()) wheel.fire(); else if (Date.now() - wheel.since > 300) wheel.close(); });
addEventListener("blur", closeWheel);
