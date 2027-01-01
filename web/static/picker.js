// Choix du rôle sur la carte et de la difficulté en images. L'élément reste en place d'un état à l'autre : le chien glisse au lieu de sauter.
import { el } from "./dom.js";

const SPOTS = { top: [17, 15], jungle: [29, 50], mid: [50, 48], bot: [84, 82], support: [60, 86], random: [13, 84] }; // en % de la carte
const FACES = { random: "die", ok: "dog0", hard: "dog10", enfer: "dog13" };

export function createPicker(send) {
  const tokens = new Map(), form = el("form", { class: "picker", onsubmit: event => event.preventDefault() });
  const map = el("div", { class: "map" }), pack = el("div", { class: "tokens" }), levels = el("div", { class: "levels" }), taken = new Map();
  form.append(el("fieldset", {}, el("legend", {}, "Place ton chien"), map), el("fieldset", {}, el("legend", {}, "Choisis ta difficulté"), levels));
  const pick = () => { form.dataset.level = form.elements.level.value; move("", form.elements.role.value, 0); send(Object.fromEntries(new FormData(form))); };
  const radio = (name, value) => el("input", { type: "radio", name, value, onchange: pick });

  function move(name, role, rank) {
    const token = tokens.get(name), [x, y] = SPOTS[role] || SPOTS.random;
    // Ceux qui laissent le hasard décider attendent en file à côté de la base.
    const [left, top] = name && role === "random" ? [27 + rank * 6, 94] : [x, y];
    token.style.setProperty("--x", left);
    token.style.setProperty("--y", top);
    token.classList.toggle("waits", Boolean(name) && role === "random");
  }

  function build([role, level]) {
    map.append(...(role.spots || role.options).map(([value, label]) => {
      const box = radio("role", value), who = el("small"), spot = el("label", { class: `spot at-${value}` }, box, el("i"), el("span", {}, label, who));
      spot.style.left = `${SPOTS[value]?.[0]}%`; spot.style.top = `${SPOTS[value]?.[1]}%`;
      taken.set(value, { box, who, spot });
      return spot;
    }), pack);
    levels.append(...level.options.map(([value, label]) => el("label", { class: `level is-${value}` }, radio("level", value), el("img", { src: `/static/art/${FACES[value] || "die"}.png`, alt: "" }),
      el("strong", {}, label), el("span", {}, level.about?.[value]), level.bonus?.[value] && el("b", {}, level.bonus[value]))));
  }

  // `mine` et `others[].picture` : photos des joueurs.
  function update(action, mine, others) {
    const [role, level] = action.fields;
    if (!taken.size) build([role, level]);
    for (const [value, { box, who, spot }] of taken) {
      const owner = others.find(other => value !== "random" && other.role === value);
      box.disabled = Boolean(owner); spot.classList.toggle("taken", Boolean(owner)); who.textContent = owner ? owner.name : "";
    }
    const wanted = [{ name: "", role: role.value, picture: mine }, ...others];
    for (const [name, token] of tokens) if (!wanted.some(w => w.name === name)) { token.remove(); tokens.delete(name); }
    let rank = 0;
    for (const { name, role: at, picture } of wanted) {
      if (!tokens.has(name)) { const token = el("div", { class: name ? "token" : "token me" }); tokens.set(name, token); pack.append(token); }
      if (tokens.get(name).dataset.picture !== picture) { tokens.get(name).dataset.picture = picture; tokens.get(name).replaceChildren(el("img", { src: picture, alt: "" })); }
      move(name, at, name && at === "random" ? rank++ : 0);
    }
    form.elements.role.value = role.value; form.elements.level.value = level.value;
    form.dataset.level = level.value;
  }
  return { node: form, update };
}
