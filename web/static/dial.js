// Le cadran : un demi-disque, un chien qui glisse sur le bord, et un volet qui s'ouvre sur la cible.
// Les positions vont de 0 (tout à gauche) à 100 (tout à droite).
const NS = "http://www.w3.org/2000/svg";
const CX = 540, CY = 560, FACE = 420, RIM = 478; // centre, rayon du disque, rayon où glisse le chien
const WIDTH = 1080, HEIGHT = 640, SEND_EVERY = 40; // ms entre deux envois pendant le geste
const COLORS = { 4: "#ff4f9a", 3: "#ff9a3d", 2: "#ffd84d" };
const still = matchMedia("(prefers-reduced-motion: reduce)");

const svg = (tag, props = {}, ...children) => {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
  node.append(...children);
  return node;
};
const html = (tag, className, ...children) => { const node = document.createElement(tag); node.className = className; node.append(...children); return node; };
const clamp = (x, low, high) => Math.min(high, Math.max(low, x));
const point = (value, radius) => { const a = Math.PI * value / 100; return [CX - radius * Math.cos(a), CY - radius * Math.sin(a)]; };
// Part de disque entre deux positions, coupée aux bords du cadran.
function slice(from, to, radius) {
  const [a, b] = [clamp(from, 0, 100), clamp(to, 0, 100)];
  if (b <= a) return "";
  const [x1, y1] = point(a, radius), [x2, y2] = point(b, radius);
  return `M${CX} ${CY}L${x1} ${y1}A${radius} ${radius} 0 0 1 ${x2} ${y2}Z`;
}

// Un ressort : la valeur rejoint son but en gardant son élan.
class Spring {
  constructor(at, stiffness, damping) { Object.assign(this, { at, goal: at, speed: 0, stiffness, damping }); }
  jump(to) { this.at = this.goal = to; this.speed = 0; }
  step(dt) {
    for (let left = dt; left > 0; left -= 1 / 240) {
      const part = Math.min(left, 1 / 240);
      this.speed += ((this.goal - this.at) * this.stiffness - this.speed * this.damping) * part;
      this.at += this.speed * part;
    }
    if (Math.abs(this.goal - this.at) < .01 && Math.abs(this.speed) < .05) { this.jump(this.goal); return false; }
    return true;
  }
}

export function createDial(send) {
  let data = null, dragging = false, frame = 0, before = 0, sentAt = 0, sendTimer = 0, revealTimers = [], waiting = false;
  const needle = new Spring(50, 260, 26), shutter = new Spring(0, 60, 13), target = new Spring(0, 190, 15);

  // ── Dessin ─────────────────────────────────────────────────────────────
  const wedges = svg("g"), bulbs = svg("g"), cover = svg("g", { "clip-path": "url(#dial-face)" });
  const half = radius => `M${CX - radius} ${CY}A${radius} ${radius} 0 0 1 ${CX + radius} ${CY}Z`;
  const lid = svg("g", {}, svg("path", { d: half(FACE + 4), fill: "url(#dial-lid)" }));
  for (const [x, y, size, turn] of [[250, 470, 1, -30], [345, 300, .8, 12], [540, 215, 1.05, -8], [735, 305, .85, 24], [835, 470, 1, 38], [430, 430, .7, 30], [655, 440, .75, -18]])
    lid.append(svg("g", { transform: `translate(${x} ${y}) rotate(${turn}) scale(${size})`, fill: "#ffffff30" }, svg("ellipse", { cx: 0, cy: 16, rx: 27, ry: 22 }), ...[[-32, -8], [-12, -26], [12, -26], [32, -8]].map(([cx, cy]) => svg("ellipse", { cx, cy, rx: 10, ry: 13 }))));
  lid.append(svg("path", { d: `M${CX - FACE} ${CY - 3}H${CX + FACE}`, stroke: "#ffffffb0", "stroke-width": 7 }));
  cover.append(lid);
  const lamps = Array.from({ length: 25 }, (_, i) => { const [x, y] = point(i * 100 / 24, RIM); const lamp = svg("circle", { cx: x, cy: y, r: 7 }); bulbs.append(lamp); return lamp; });
  const arm = svg("g", {}, svg("path", { d: `M-15 0L-6 ${-FACE + 10}Q0 ${-FACE - 8} 6 ${-FACE + 10}L15 0Z`, fill: "#2b1052" }), svg("path", { d: `M-6 -40L-2 ${-FACE + 24}`, stroke: "#ffffff60", "stroke-width": 4, "stroke-linecap": "round" }));
  const drawing = svg("svg", { viewBox: `0 0 ${WIDTH} ${HEIGHT}`, "aria-hidden": "true" },
    svg("defs", {}, svg("clipPath", { id: "dial-face" }, svg("path", { d: half(FACE) })),
      svg("linearGradient", { id: "dial-lid", x1: 0, y1: 0, x2: 0, y2: 1 }, svg("stop", { offset: 0, "stop-color": "#45e6dc" }), svg("stop", { offset: 1, "stop-color": "#0f9fb8" })),
      svg("radialGradient", { id: "dial-paper", cx: .5, cy: 1, r: 1 }, svg("stop", { offset: .3, "stop-color": "#fff" }), svg("stop", { offset: 1, "stop-color": "#e6dcff" }))),
    svg("path", { class: "case-shadow", d: `M22 ${CY}A518 518 0 0 1 1058 ${CY}V${CY + 32}Q1058 ${CY + 72} 1018 ${CY + 72}H62Q22 ${CY + 72} 22 ${CY + 32}Z` }),
    svg("path", { class: "case", d: `M22 ${CY}A518 518 0 0 1 1058 ${CY}V${CY + 18}Q1058 ${CY + 58} 1018 ${CY + 58}H62Q22 ${CY + 58} 22 ${CY + 18}Z` }),
    bulbs, svg("path", { d: half(FACE + 12), fill: "#2b1052" }), svg("path", { d: half(FACE), fill: "url(#dial-paper)" }),
    svg("g", { "clip-path": "url(#dial-face)" }, wedges), cover, arm,
    // Le moyeu est une truffe.
    svg("ellipse", { cx: CX, cy: CY + 4, rx: 66, ry: 48, fill: "#2b1052" }), svg("ellipse", { cx: CX - 22, cy: CY + 12, rx: 13, ry: 10, fill: "#12052a" }), svg("ellipse", { cx: CX + 22, cy: CY + 12, rx: 13, ry: 10, fill: "#12052a" }), svg("ellipse", { cx: CX - 14, cy: CY - 20, rx: 24, ry: 9, fill: "#ffffff70" }));
  const rider = html("div", "rider"), burst = html("div", "burst"), gain = html("div", "gain");
  const stage = html("div", "stage", drawing, burst, rider, gain);
  const left = html("p", "extreme"), right = html("p", "extreme"), bubble = html("div", "clue"), who = html("p", "holder"), verdict = html("div", "verdict");
  verdict.setAttribute("role", "status");
  who.setAttribute("aria-hidden", "true");
  const node = html("section", "dial", bubble, stage, html("div", "extremes", left, who, right), verdict);

  function paint(dt) {
    const at = needle.at, lean = clamp(needle.speed * .22, -28, 28), [x, y] = point(at, RIM), open = shutter.at;
    arm.setAttribute("transform", `translate(${CX} ${CY}) rotate(${at * 1.8 - 90 - lean * .12})`);
    // Le chien se penche dans son élan.
    rider.style.transform = `translate(${x / WIDTH * 100}cqw, ${y / WIDTH * 100}cqw) translate(-50%, -50%) rotate(${(at - 50) * .35 + lean}deg) scale(${1 + Math.min(Math.abs(needle.speed) / 900, .1)})`;
    lid.setAttribute("transform", `rotate(${-180 * open} ${CX} ${CY})`);
    wedges.setAttribute("transform", `translate(${CX} ${CY}) scale(${Math.max(0, target.at)}) translate(${-CX} ${-CY})`);
    lamps.forEach((lamp, i) => { const near = Math.exp(-(((i * 100 / 24) - at) ** 2) / 90); lamp.setAttribute("r", 6 + 9 * near); lamp.setAttribute("fill", `color-mix(in srgb, #fff6b0 ${Math.round(30 + 70 * near)}%, #8f5fe8)`); });
    return dt;
  }
  function loop(time) {
    const dt = Math.min((time - before) / 1000, .05);
    before = time;
    const busy = [needle, shutter, target].map(spring => spring.step(dt)).some(Boolean);
    paint();
    frame = busy ? requestAnimationFrame(loop) : 0;
  }
  function wake() {
    if (still.matches) { for (const spring of [needle, shutter, target]) spring.jump(spring.goal); paint(); return; }
    if (!frame) { before = performance.now(); frame = requestAnimationFrame(loop); }
  }

  // ── Geste ──────────────────────────────────────────────────────────────
  function flush() { clearTimeout(sendTimer); sendTimer = 0; sentAt = performance.now(); send(Math.round(needle.goal * 100) / 100); }
  function move(value) {
    needle.goal = clamp(value, 0, 100);
    stage.setAttribute("aria-valuenow", Math.round(needle.goal));
    wake();
    if (!sendTimer) sendTimer = setTimeout(flush, Math.max(0, SEND_EVERY - (performance.now() - sentAt)));
  }
  function aim(event) {
    const box = drawing.getBoundingClientRect(), dx = (event.clientX - box.left) / box.width * WIDTH - CX, dy = CY - (event.clientY - box.top) / box.height * HEIGHT;
    // Sous l'axe, on reste collé au bord le plus proche.
    move(dy <= 0 ? (dx < 0 ? 0 : 100) : (1 - Math.atan2(dy, dx) / Math.PI) * 100);
  }
  function drop() { if (!dragging) return; dragging = false; node.classList.remove("held"); needle.stiffness = 260; needle.damping = 26; if (sendTimer) flush(); }
  stage.addEventListener("pointerdown", event => {
    if (!data?.can_move || event.button) return;
    event.preventDefault(); stage.focus({ preventScroll: true });
    stage.setPointerCapture(event.pointerId);
    dragging = true; node.classList.add("held"); needle.stiffness = 900; needle.damping = 52; // sous le doigt, il suit sans traîner
    aim(event);
  });
  stage.addEventListener("pointermove", event => { if (dragging) aim(event); });
  for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) stage.addEventListener(end, drop);
  stage.addEventListener("keydown", event => {
    const step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10, Home: -100, End: 100 }[event.key];
    if (!step || !data?.can_move) return;
    event.preventDefault();
    move(needle.goal + step);
  });

  // ── Cible ──────────────────────────────────────────────────────────────
  function drawTarget() {
    const parts = [];
    let outer = 0;
    const zones = [...data.zones].sort((a, b) => a[0] - b[0]);
    for (const [reach, points] of [...zones].reverse()) parts.push(svg("path", { d: slice(data.target - reach, data.target + reach, FACE), fill: COLORS[points] || "#ffd84d", stroke: "#fff", "stroke-width": 4 }));
    for (const [reach, points] of zones) {
      const middle = (outer + reach) / 2;
      for (const side of outer ? [-1, 1] : [0]) {
        const at = data.target + side * middle;
        if (at < 1.5 || at > 98.5) continue;
        const [x, y] = point(at, FACE * .8);
        parts.push(svg("text", { x, y, transform: `rotate(${at * 1.8 - 90} ${x} ${y})`, "text-anchor": "middle", "dominant-baseline": "central" }, String(points)));
      }
      outer = reach;
    }
    wedges.replaceChildren(...parts);
  }
  function confetti(count) {
    if (still.matches) return;
    const [x, y] = point(needle.at, RIM);
    burst.replaceChildren(...Array.from({ length: count }, (_, i) => {
      const bit = html("i", ""), angle = Math.PI * 2 * i / count + Math.random(), far = 9 + Math.random() * 22;
      bit.style.left = `${x / WIDTH * 100}%`; bit.style.top = `${y / HEIGHT * 100}%`;
      bit.style.background = ["#ff4f9a", "#ffd84d", "#45e6dc", "#a8ec1e", "#fff"][i % 5];
      bit.animate([{ transform: "translate(-50%,-50%) scale(0)", opacity: 1 }, { transform: `translate(${Math.cos(angle) * far}cqw, ${Math.sin(angle) * far}cqw) rotate(${angle * 200}deg)`, opacity: 1, offset: .55, easing: "ease-in" }, { transform: `translate(${Math.cos(angle) * far * 1.15}cqw, ${Math.sin(angle) * far + 16}cqw) rotate(${angle * 420}deg)`, opacity: 0 }],
        { duration: 1300 + Math.random() * 700, easing: "cubic-bezier(.1,.8,.3,1)", fill: "forwards" });
      return bit;
    }));
  }
  function stopReveal() { revealTimers.forEach(clearTimeout); revealTimers = []; waiting = false; }
  function conclude(animated) {
    waiting = false;
    const { points, title, text } = data.verdict;
    const [x, y] = point(needle.goal, FACE * .5);
    gain.textContent = points ? `+${points}` : "0";
    gain.style.left = `${x / WIDTH * 100}%`; gain.style.top = `${y / HEIGHT * 100}%`;
    gain.className = "gain on";
    const heading = html("h2", ""), line = html("p", "");
    heading.textContent = title; line.textContent = text;
    verdict.replaceChildren(heading, line);
    if (animated && points >= 3) confetti(points === 4 ? 70 : 28);
  }

  return {
    node,
    // Nouvel état du salon. `rider` : photo du joueur qui tient le curseur, `author` : photo de celui qui donne l'indice.
    update(next, faces, hide) {
      const first = !data, fresh = first || next.round !== data.round, wasOpen = shutter.goal === 1, target_ = hide ? null : next.target;
      const cardChanged = first || next.left !== data.left || next.right !== data.right, revealed = Boolean(next.verdict) && !hide, newVerdict = revealed && (fresh || !data.verdict || !verdict.childNodes.length);
      if (dragging && !next.can_move) drop();
      const holdsValue = data && !fresh && dragging;
      data = { ...next, target: target_ };
      node.className = `dial${next.can_move ? " free" : ""}${dragging ? " held" : ""}${next.verdict ? " shown" : ""}${next.team === null ? "" : ` team${next.team}`}`;
      left.textContent = next.left; right.textContent = next.right;
      if (cardChanged && !first && !still.matches) for (const label of [left, right]) label.animate([{ transform: "scale(.8) rotate(-3deg)" }, { transform: "none" }], { duration: 420, easing: "cubic-bezier(.2,1.8,.4,1)" });
      rider.replaceChildren(faces.rider);
      who.textContent = next.moving && next.by ? `${next.by} tient le curseur` : "";
      if (next.clue) {
        const said = html("strong", ""); said.textContent = next.clue;
        if (bubble.dataset.said !== `${next.round}${next.clue}`) { bubble.replaceChildren(faces.author, said); bubble.dataset.said = `${next.round}${next.clue}`; }
        bubble.hidden = false;
      } else { bubble.hidden = true; bubble.dataset.said = ""; }
      if (next.can_move) { stage.tabIndex = 0; stage.setAttribute("role", "slider"); stage.setAttribute("aria-label", `Curseur entre ${next.left} et ${next.right}`); stage.setAttribute("aria-valuemin", 0); stage.setAttribute("aria-valuemax", 100); stage.setAttribute("aria-valuenow", Math.round(next.value)); }
      else for (const name of ["tabindex", "role", "aria-label", "aria-valuemin", "aria-valuemax", "aria-valuenow"]) stage.removeAttribute(name);
      if (!holdsValue) needle.goal = next.value;
      if (fresh || !revealed) { if (fresh) stopReveal(); if (!waiting) { gain.className = "gain"; verdict.replaceChildren(); burst.replaceChildren(); } }
      if (target_ === null) { stopReveal(); shutter.goal = 0; target.goal = 0; }
      else if (!wasOpen || fresh) {
        drawTarget();
        stopReveal();
        // D'abord le volet, ensuite la cible qui surgit, enfin les points.
        const late = fresh && !first && wasOpen ? 500 : revealed && !first ? 350 : 0;
        if (late && wasOpen) { shutter.goal = 0; target.goal = 0; }
        if (first && revealed) { needle.jump(next.value); shutter.jump(1); target.jump(1); conclude(false); }
        else {
          waiting = revealed;
          revealTimers = [setTimeout(() => { shutter.goal = 1; wake(); }, late), setTimeout(() => { target.goal = 1; wake(); }, late + 420)];
          if (revealed) revealTimers.push(setTimeout(() => conclude(true), still.matches ? 0 : late + 1250));
        }
      } else if (newVerdict && !waiting) conclude(true); // celui qui voyait déjà la cible
      if (first) { needle.jump(next.value); paint(); }
      wake();
    },
    // Geste d'un autre joueur, reçu en direct.
    live(message, face) {
      if (!data?.moving || message.round !== data.round) return;
      if (dragging) { clearTimeout(sendTimer); sendTimer = 0; drop(); }
      needle.goal = message.value;
      if (data.can_move) stage.setAttribute("aria-valuenow", Math.round(message.value));
      if (data.by !== message.by) { data.by = message.by; rider.replaceChildren(face()); who.textContent = `${message.by} tient le curseur`; }
      wake();
    },
    // Le joueur de cette page prend le curseur.
    take(name, face) { if (data.by !== name) { data.by = name; rider.replaceChildren(face()); who.textContent = `${name} tient le curseur`; } },
  };
}
