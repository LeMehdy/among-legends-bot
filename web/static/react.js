// Les réactions : le chien d'un joueur surgit en bas de l'écran chez tout le monde.
import { el } from "./dom.js";

export const MOODS = { ouaf: ["Aboyer", "Ouaf !"], rire: ["Rire", "Ha ha !"], snif: ["Pleurer", "Snif…"], grrr: ["Grogner", "Grrr !"] };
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

// Les quatre boutons, avec la tête du joueur. `send` rend faux si la réaction n'est pas partie.
export function moodButtons(kinds, dog, send) {
  const row = el("div", { class: "moods", role: "group", "aria-label": "Faire réagir ton chien" }, kinds.filter(kind => MOODS[kind]).map(kind =>
    el("button", { type: "button", "aria-label": MOODS[kind][0], title: MOODS[kind][0], onclick: () => {
      if (row.classList.contains("rest") || !send(kind)) return;
      row.classList.add("rest"); // le serveur refuse les réactions trop rapprochées
      setTimeout(() => row.classList.remove("rest"), 750);
    } }, el("img", { src: `/static/art/dog${dog}-${kind}.png`, alt: "" }))));
  return row;
}
