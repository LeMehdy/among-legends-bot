// Le décor de l'accueil : des calques fixes derrière la page. Défiler, c'est avancer entre les chiens, du plein jour au soir.
import { el, calmMotion } from "./dom.js";

const ease = t => t * t * (3 - 2 * t), clamp = t => Math.min(1, Math.max(0, t));
const layer = name => el("img", { class: name, src: `/static/art/home-${name}.webp`, alt: "" });
let live = null;

export function openStage() {
  if (live) return;
  const day = el("i", { class: "sky day" }), dusk = el("i", { class: "sky dusk" }), veil = el("i", { class: "veil" });
  const [far, pug, blue, red, grass] = ["fond", "carlin", "bleu", "roux", "herbe"].map(layer);
  const petals = el("div", { class: "petals" }, Array.from({ length: 14 }, () => el("i")));
  const node = el("div", { id: "stage", "aria-hidden": "true" }, day, dusk, el("div", { class: "frame" }, far, pug, blue, red), petals, grass, veil);
  document.body.prepend(node);
  document.body.classList.add("staged");
  let now = -1, x = 0, y = 0, lookX = 0, lookY = 0, frame = 0;
  const paint = () => {
    frame = 0;
    const want = clamp(scrollY / (innerHeight * .95)), calm = calmMotion();
    now = now < 0 || calm ? want : now + (want - now) * .16;
    if (Math.abs(want - now) < .0006) now = want;
    x += (lookX - x) * .08; y += (lookY - y) * .08;
    const go = calm ? 0 : now, e = ease(go), zoom = 1 + .22 * e;
    const set = (item, dx, dy, scale, turn = 0) => { item.style.transform = `translate3d(${dx.toFixed(3)}%, ${dy.toFixed(3)}%, 0) scale(${scale.toFixed(4)}) rotate(${turn.toFixed(2)}deg)`; };
    set(day, x * -.4, y * -.3, zoom + .02); set(dusk, x * -.4, y * -.3, zoom + .02);
    set(far, x * -1.2, y * -1 + e * 60, 1 + e * .7);
    set(pug, x * -3, y * -2 + e * 95, 1 + e * 1.5);
    set(red, x * 1.4 - go ** 1.6 * 118, y + e * 14, 1 + e * .75, -8 * e);
    set(blue, x * 1.4 + go ** 1.6 * 118, y + e * 18, 1 + e * .75, 8 * e);
    set(grass, x * 1, e * 45, 1.04 + e * .5);
    dusk.style.opacity = ease(clamp((now - .1) / .8)); veil.style.opacity = clamp((now - .25) / .75);
    for (const item of [far, pug]) item.style.opacity = 1 - clamp((now - .4) / .35);
    for (const item of [red, blue]) item.style.opacity = calm ? 1 - now : 1 - clamp((now - .7) / .25);
    node.classList.toggle("deep", now > .995);
    const hero = document.querySelector(".hero-top"); // le logo s'efface en premier
    if (hero) hero.style.opacity = 1 - clamp(now / .5);
    if (now !== want || Math.abs(lookX - x) + Math.abs(lookY - y) > .01) wake();
  };
  const wake = () => { frame ||= requestAnimationFrame(paint); };
  const look = event => { if (event.pointerType !== "mouse" || calmMotion()) return; lookX = event.clientX / innerWidth * 2 - 1; lookY = event.clientY / innerHeight * 2 - 1; if (now < 1) wake(); };
  addEventListener("scroll", wake, { passive: true }); addEventListener("resize", wake); addEventListener("pointermove", look, { passive: true });
  live = () => { cancelAnimationFrame(frame); removeEventListener("scroll", wake); removeEventListener("resize", wake); removeEventListener("pointermove", look); node.remove(); document.body.classList.remove("staged"); live = null; };
  paint();
}
export const closeStage = () => live?.();

// Les cartes de jeu penchent vers la souris, et le chien se détache du décor.
export function tilt(cards) {
  cards.onpointermove = event => {
    const card = event.pointerType === "mouse" && !calmMotion() && event.target.closest(".game");
    if (!card) return;
    const box = card.getBoundingClientRect();
    card.style.setProperty("--rx", ((event.clientX - box.left) / box.width * 2 - 1).toFixed(3)); card.style.setProperty("--ry", ((event.clientY - box.top) / box.height * 2 - 1).toFixed(3));
  };
}
