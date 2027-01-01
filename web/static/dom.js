// Crée un élément : el("p", { class: "muted" }, "texte", enfant…). Les valeurs vides sont ignorées.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  // Espace insécable devant la ponctuation double : « : » ne part jamais seul à la ligne.
  node.append(...children.flat(Infinity).filter(child => child !== null && child !== undefined && child !== false).map(child => typeof child === "string" ? child.replace(/ (?=[:!?;»])/g, "\u00a0").replace(/« /g, "«\u00a0") : child));
  return node;
}
export const calmMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// Une question dans le style du site, à la place de la fenêtre grise du navigateur. Rend vrai si le joueur accepte.
export function ask(text, yes) {
  return new Promise(resolve => {
    const box = el("dialog", { class: "ask", onclose: () => { box.remove(); resolve(box.returnValue === "yes"); } },
      el("form", { method: "dialog" }, el("img", { src: "/static/art/dog2.png", alt: "" }), el("p", {}, text),
        el("div", { class: "row" }, el("button", { class: "primary", value: "yes" }, yes), el("button", { value: "no" }, "Retour"))));
    document.body.append(box);
    box.showModal();
  });
}
