// Le tirage d'Ultimate Bravery, présenté comme une machine à sous. Seules les cases qui changent se remettent à tourner.
import { calmMotion, el } from "./dom.js";

const MASCOTS = { ok: "dog0", hard: "dog10", enfer: "dog13" };

function reel(icon, pool) {
  const strip = el("div", { class: "strip" }, el("img", { src: icon.image, alt: "" }));
  const item = el("li", {}, el("div", { class: "reel" }, strip), el("span", {}, icon.name));
  return { item, strip, pool, image: icon.image };
}

// `before` : la fiche affichée juste avant, ou null si la machine n'a encore rien montré. `spin` à faux : résultat direct.
export function createSlots(sheet, before, spin, foot) {
  const seen = new Set(before?.groups.flatMap((group, g) => group.icons.map((icon, i) => `${g}/${i}/${icon.image}`)) || []), reels = [];
  const groups = sheet.groups.map((group, g) => el("section", { class: `group g${g}${group.icons.length < 3 || group.small ? " half" : ""}` }, el("h3", {}, group.label), el(group.ordered ? "ol" : "ul", { class: `icons${group.small ? " small" : ""}` }, group.icons.map((icon, i) => {
    const one = reel(icon, group.reel || []);
    if (!seen.has(`${g}/${i}/${icon.image}`)) reels.push(one);
    return one.item;
  }))));
  const fresh = before?.image !== sheet.image, splash = el("img", { class: "splash", src: sheet.image, alt: "" }), square = el("div", { class: "strip" });
  const hero = el("div", { class: "champion" }, splash, el("div", { class: "reel big", hidden: true }, square), el("div", { class: "title" }, el("h2", {}, sheet.title), el("p", {}, sheet.tags.map(tag => el("span", { class: "tag" }, tag)))));
  const node = el("article", { class: `slots level-${sheet.level}` }, MASCOTS[sheet.level] && el("img", { class: "mascot", src: `/static/art/${MASCOTS[sheet.level]}.png`, alt: "" }), hero, el("div", { class: "windows" }, groups, foot));
  if (!spin || calmMotion() || !(reels.length || fresh)) return { node, done: Promise.resolve() };

  const running = [], turn = (strip, images, last, delay, time) => {
    const all = [...images, last].filter(Boolean);
    strip.replaceChildren(...all.map(src => el("img", { src, alt: "" })));
    const move = strip.animate([{ transform: "translateY(0)" }, { transform: `translateY(-${100 * (all.length - 1) / all.length}%)` }], { duration: time, delay, easing: "cubic-bezier(.2,.55,.25,1.03)", fill: "both" });
    running.push(move);
    return move.finished.catch(() => {}).then(() => { strip.replaceChildren(el("img", { src: last, alt: "" })); move.cancel(); });
  };
  const loop = (pool, n, shift) => pool.length ? Array.from({ length: n }, (_, i) => pool[(i + shift) % pool.length]) : [];
  node.classList.add("spinning");
  for (const { item } of reels) item.classList.add("turning");
  if (fresh) hero.classList.add("turning");
  const images = [sheet.image, ...reels.map(one => one.image), ...(sheet.reel || [])];
  const ready = Promise.race([Promise.all(images.map(src => { const image = new Image(); image.src = src; return image.decode().catch(() => {}); })), new Promise(resolve => setTimeout(resolve, 2500))]);
  const done = ready.then(async () => {
    const jobs = [];
    if (fresh) {
      const window = square.parentElement, pool = sheet.reel || [];
      window.hidden = !pool.length;
      jobs.push((pool.length ? turn(square, loop(pool, 14, 0), pool.at(-1), 0, 1700) : Promise.resolve()).then(() => { window.hidden = true; hero.classList.remove("turning"); hero.classList.add("landed"); }));
    }
    reels.forEach((one, i) => jobs.push(turn(one.strip, loop(one.pool, 9, i * 3), one.image, (fresh ? 900 : 0) + i * 130, 1100).then(() => { one.item.classList.remove("turning"); one.item.classList.add("landed"); })));
    node.onclick = () => running.forEach(move => { if (move.playState !== "idle") move.finish(); });
    await Promise.all(jobs);
    node.onclick = null; node.classList.remove("spinning");
  });
  return { node, done };
}
