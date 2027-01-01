// Gribouille : une feuille partagée en direct, des réponses à côté, et l'exposition des dessins à la fin.
import { calmMotion, el } from "./dom.js";

const W = 1600, H = 1000, WIDTHS = [8, 18, 36, 70, 130];
export const COLORS = ["#ffffff", "#15131c", "#8b8896", "#5b3420", "#e5262b", "#ff7a1a", "#ffc51f", "#fff27a", "#3fbf4a", "#15693a", "#37c9d6", "#2367e0", "#1a2a80", "#8a3fd1", "#ff6fb0", "#f6b48c", "#b8743f", "#bfe3ff"];
const NAMES = ["Blanc", "Noir", "Gris", "Marron", "Rouge", "Orange", "Jaune", "Jaune clair", "Vert", "Vert foncé", "Turquoise", "Bleu", "Bleu nuit", "Violet", "Rose", "Peau claire", "Peau mate", "Bleu ciel"];
const rgb = COLORS.map(c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)));

// Une feuille rejoue les mêmes gestes chez tout le monde : traits, remplissages, retour en arrière.
function createSheet(scale = 1) {
  const canvas = el("canvas", { width: W * scale, height: H * scale }), pen = canvas.getContext("2d", { willReadFrequently: true });
  let ops = [];
  function blank() { pen.setTransform(1, 0, 0, 1, 0, 0); pen.fillStyle = "#fff"; pen.fillRect(0, 0, canvas.width, canvas.height); pen.setTransform(scale, 0, 0, scale, 0, 0); pen.lineCap = pen.lineJoin = "round"; }
  function stroke(op, from = 3) { // `from` : premier point à tracer
    pen.strokeStyle = pen.fillStyle = COLORS[op[1]]; pen.lineWidth = WIDTHS[op[2]];
    if (op.length === 5) { pen.beginPath(); pen.arc(op[3], op[4], WIDTHS[op[2]] / 2, 0, 7); pen.fill(); return; }
    pen.beginPath(); pen.moveTo(op[Math.max(3, from - 2)], op[Math.max(4, from - 1)]);
    for (let i = Math.max(5, from); i < op.length; i += 2) pen.lineTo(op[i], op[i + 1]);
    pen.stroke();
  }
  function fill(color, x, y) {
    const image = pen.getImageData(0, 0, canvas.width, canvas.height), { data, width, height } = image, [r, g, b] = rgb[color], at = (Math.floor(y * scale) * width + Math.floor(x * scale)) * 4, start = [data[at], data[at + 1], data[at + 2]];
    if (start[0] === undefined || Math.abs(start[0] - r) + Math.abs(start[1] - g) + Math.abs(start[2] - b) < 6) return;
    const same = i => Math.abs(data[i] - start[0]) + Math.abs(data[i + 1] - start[1]) + Math.abs(data[i + 2] - start[2]) < 110, seen = new Uint8Array(width * height), stack = [at / 4];
    while (stack.length) {
      let p = stack.pop(), x0 = p % width; const row = p - x0;
      while (x0 >= 0 && !seen[row + x0] && same((row + x0) * 4)) x0--;
      let up = false, down = false;
      for (let x1 = x0 + 1; x1 < width && !seen[row + x1] && same((row + x1) * 4); x1++) {
        const q = row + x1; seen[q] = 1;
        const a = q >= width && !seen[q - width] && same((q - width) * 4), z = q < width * (height - 1) && !seen[q + width] && same((q + width) * 4);
        if (a && !up) stack.push(q - width); if (z && !down) stack.push(q + width);
        up = a; down = z;
      }
    }
    for (let i = 0; i < seen.length; i++) if (seen[i] || (i % width && seen[i - 1]) || seen[i + 1] || seen[i - width] || seen[i + width]) { data[i * 4] = r; data[i * 4 + 1] = g; data[i * 4 + 2] = b; } // un pixel de plus : pas de liseré blanc
    pen.putImageData(image, 0, 0);
  }
  const play = op => op[0] === "l" ? stroke(op) : fill(op[1], op[2], op[3]);
  const redraw = () => { blank(); ops.forEach(play); };
  blank();
  return {
    canvas, get ops() { return ops; },
    apply(kind, v = []) {
      if (kind === "all") { ops = v.map(op => [...op]); redraw(); }
      else if (kind === "l") { ops.push(["l", ...v]); stroke(ops.at(-1)); }
      else if (kind === "+") { const op = ops.at(-1); if (op?.[0] === "l") { const from = op.length; op.push(...v); stroke(op, from); } }
      else if (kind === "f") { ops.push(["f", ...v]); fill(...v); }
      else if (kind === "u") { ops.pop(); redraw(); }
      else if (kind === "c") { ops = []; blank(); }
    },
  };
}

const icon = path => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); for (const d of path) { const p = document.createElementNS(svg.namespaceURI, "path"); p.setAttribute("d", d); svg.append(p); } return svg; };
const ICONS = { pen: ["M4 20l1-5L16 4l4 4L9 19z", "M14 6l4 4"], fill: ["M5 12l7-8 8 8-8 8z", "M5 12h15", "M21 16c1 2 1 4-.5 4S19 18 21 16"], erase: ["M4 15L14 5l6 6-9 9H8z", "M9 10l6 6", "M11 20h9"], undo: ["M8 5L4 9l4 4", "M4 9h9a6 6 0 010 12h-3"], clear: ["M5 7h14", "M10 7V4h4v3", "M7 7l1 13h8l1-13"] };

const gallery = []; // dessins vus par cette page, pour l'exposition de fin

export function createSketch({ act, live }) {
  const sheet = createSheet(), node = el("section", { class: "sketch" }), word = el("div", { class: "blanks", "aria-live": "polite" }), timer = el("b", { class: "timer" }), info = el("span", { class: "tag" }), bar = el("i"), head = el("header", {}, timer, el("div", {}, word, info), el("div", { class: "tempo" }, bar));
  const veil = el("div", { class: "veiled" }), paper = el("div", { class: "paper" }, sheet.canvas, veil), ring = el("i", { class: "nib" }), tools = el("div", { class: "toolbar", role: "toolbar", "aria-label": "Outils de dessin" }), list = el("ol", { class: "crew" }), chat = el("ol", { class: "talk", "aria-live": "polite", "aria-label": "Réponses" });
  const input = el("input", { "aria-label": "Ta réponse", autocomplete: "off", autocapitalize: "none", autocorrect: "off", spellcheck: "false", enterkeyhint: "send" }), form = el("form", { class: "reply" }, input, el("button", { class: "primary" }, "Envoyer"));
  let data = null, color = 1, size = 1, tool = "pen", drawing = null, queue = [], ends = 0, total = 1, ticker = 0, shot = 0, said = 0, before = "";
  paper.append(ring);
  node.append(head, paper, tools, el("aside", {}, list, chat, form));

  // ── Outils ──
  const swatches = COLORS.map((c, i) => { const b = el("button", { type: "button", class: "swatch", "aria-label": NAMES[i], title: NAMES[i], onclick: () => { color = i; if (tool === "erase") tool = "pen"; paint(); } }); b.style.setProperty("--c", c); return b; });
  const sizes = WIDTHS.map((w, i) => { const b = el("button", { type: "button", class: "width", "aria-label": `Épaisseur ${i + 1} sur 5`, onclick: () => { size = i; paint(); } }, el("i")); b.style.setProperty("--d", `${6 + i * 6}px`); return b; });
  const pick = (id, label) => el("button", { type: "button", class: "tool", title: label, "aria-label": label, onclick: () => { tool = id; paint(); } }, icon(ICONS[id]));
  const modes = { pen: pick("pen", "Crayon"), fill: pick("fill", "Pot de peinture"), erase: pick("erase", "Gomme") };
  const undo = () => send("u"), wipe = () => send("c");
  tools.append(el("div", { class: "colors" }, swatches), el("div", { class: "modes" }, Object.values(modes), el("span"), sizes, el("span"), el("button", { type: "button", class: "tool", title: "Annuler le dernier trait (Ctrl+Z)", "aria-label": "Annuler le dernier trait", onclick: undo }, icon(ICONS.undo)), el("button", { type: "button", class: "tool", title: "Tout effacer", "aria-label": "Tout effacer", onclick: wipe }, icon(ICONS.clear))));
  function paint() {
    swatches.forEach((b, i) => b.setAttribute("aria-pressed", String(i === color && tool !== "erase")));
    sizes.forEach((b, i) => b.setAttribute("aria-pressed", String(i === size)));
    for (const [id, b] of Object.entries(modes)) b.setAttribute("aria-pressed", String(id === tool));
    ring.style.setProperty("--d", `${WIDTHS[size] / W * 100}%`); ring.style.setProperty("--c", COLORS[tool === "erase" ? 0 : color]);
    ring.hidden = tool === "fill";
  }
  paint();
  const mine = () => data?.mine && data.step === "draw";
  function send(kind, v = []) { if (!mine()) return; if (!live({ turn: data.turn, s: kind, v })) return false; sheet.apply(kind, v); return true; }

  // ── Le trait ── les points partent par petits paquets, et s'affichent tout de suite chez celui qui dessine.
  const spot = event => { const box = sheet.canvas.getBoundingClientRect(); return [Math.round(Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)) * W), Math.round(Math.min(1, Math.max(0, (event.clientY - box.top) / box.height)) * H)]; };
  function flush() { while (queue.length) live({ turn: data.turn, s: "+", v: queue.splice(0, 60) }); }
  function push(event) {
    for (const e of event.getCoalescedEvents?.().length ? event.getCoalescedEvents() : [event]) {
      const [x, y] = spot(e);
      if (Math.hypot(x - drawing[0], y - drawing[1]) < 5) continue;
      drawing = [x, y]; queue.push(x, y); sheet.apply("+", [x, y]);
    }
  }
  sheet.canvas.addEventListener("pointerdown", event => {
    if (!mine() || event.button) return;
    event.preventDefault();
    const at = spot(event);
    if (tool === "fill") { send("f", [color, ...at]); return; }
    flush();
    if (!send("l", [tool === "erase" ? 0 : color, size, ...at])) return;
    drawing = at; sheet.canvas.setPointerCapture(event.pointerId);
  });
  sheet.canvas.addEventListener("pointermove", event => {
    if (!mine()) return;
    const box = sheet.canvas.getBoundingClientRect(); ring.style.transform = `translate(${event.clientX - box.left}px, ${event.clientY - box.top}px) translate(-50%, -50%)`; ring.classList.toggle("on", event.pointerType === "mouse");
    if (drawing) push(event);
  });
  const lift = () => { if (drawing) { drawing = null; if (mine()) flush(); queue = []; } };
  sheet.canvas.addEventListener("pointerup", lift); sheet.canvas.addEventListener("pointercancel", lift); sheet.canvas.addEventListener("pointerleave", () => ring.classList.remove("on"));
  const sender = setInterval(() => { if (drawing && queue.length && mine()) flush(); }, 45);
  const keys = event => { if (mine() && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") { event.preventDefault(); undo(); } };
  addEventListener("keydown", keys);

  form.onsubmit = async event => {
    event.preventDefault();
    const text = input.value.trim();
    input.focus({ preventScroll: true });
    if (!text) return;
    input.value = "";
    try { await act("guess", { text }); } catch { if (!input.value) input.value = text; }
  };

  function tick() {
    const left = Math.max(0, ends - performance.now());
    timer.textContent = String(Math.ceil(left / 1000)); bar.style.transform = `scaleX(${Math.min(1, left / total)})`;
    head.classList.toggle("hurry", data?.step === "draw" && left < 10500 && left > 0);
  }
  ticker = setInterval(tick, 200);

  function cover(dog) {
    if (data.step === "pick") {
      veil.replaceChildren(...(data.mine ? [el("h2", {}, "Tu dessines quoi ?"), el("div", { class: "picks" }, data.choices.map((text, i) => el("button", { type: "button", onclick: event => { for (const b of event.currentTarget.parentElement.children) b.disabled = true; act("pick", { word: String(i) }).catch(() => { for (const b of veil.querySelectorAll("button")) b.disabled = false; }); } }, el("strong", {}, text), el("span", {}, data.themes[i]))))]
        : [dog(data.drawer), el("h2", {}, `${data.drawer} choisit son mot`), el("p", {}, `Tour ${data.round} sur ${data.rounds}`)]));
    } else if (data.step === "reveal") {
      const heart = el("button", { type: "button", class: `heart${data.liked ? " on" : ""}`, disabled: !data.like || data.liked, onclick: () => act("like", {}).catch(() => {}) }, el("i", { "aria-hidden": "true" }, "♥"), ` ${data.likes || ""}`);
      heart.setAttribute("aria-label", data.liked ? `Tu adores ce dessin, ${data.likes} cœur${data.likes > 1 ? "s" : ""}` : `Donner un cœur au dessin, ${data.likes} pour l'instant`);
      veil.replaceChildren(el("div", { class: "answer" }, el("p", {}, data.why), el("h2", {}, data.word.join("")), heart));
    } else veil.replaceChildren();
    veil.className = `veiled on-${data.step}`;
  }

  function update(next, dog) {
    const old = data;
    data = next; ends = performance.now() + data.left * 1000;
    if (old?.turn !== data.turn || old.step !== data.step) { total = Math.max(1000, data.left * 1000); if (data.step !== "draw") { drawing = null; queue = []; } }
    if (data.step === "pick" && old?.turn !== data.turn) sheet.apply("c");
    node.className = `sketch on-${data.step}${data.mine ? " mine" : ""}`;
    const look = JSON.stringify([data.step, data.turn, data.likes, data.liked, data.like, data.why]);
    if (look !== before) { const first = !before.startsWith(`["${data.step}",${data.turn}`); before = look; cover(dog); if (first && !calmMotion()) veil.firstElementChild?.animate([{ transform: "scale(.8)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 320, easing: "cubic-bezier(.2, 1.3, .4, 1)" }); }
    const letters = data.word;
    word.replaceChildren(...(!letters ? [] : data.knows ? [el("strong", {}, letters.join(""))] : groups(letters).map(group => el("span", {}, group.map(c => el("i", { class: c === null ? "gap" : null }, c ?? "")), el("small", {}, `${group.filter(c => c === null || /[\p{L}\p{N}]/u.test(c)).length}`)))));
    if (letters && !data.knows) word.setAttribute("aria-label", `Mot de ${groups(letters).map(g => g.length).join(" et ")} lettres`); else word.removeAttribute("aria-label");
    info.textContent = data.step === "pick" ? `Tour ${data.round} sur ${data.rounds}` : data.mine ? `À toi de dessiner, ${data.theme}` : `${data.theme}, par ${data.drawer}`;
    tools.hidden = !(data.mine && data.step === "draw");
    list.replaceChildren(...data.ranks.map(row => el("li", { class: `${row.found ? "got" : ""}${row.draws ? " draws" : ""}` }, dog(row.name), el("strong", {}, row.name), el("span", {}, row.gain === null ? `${row.total}` : row.gain ? `+${row.gain}` : "0"))));
    const near = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 60;
    chat.replaceChildren(...data.chat.map(([name, text, kind]) => el("li", { class: `k-${kind}` }, kind === "found" ? `${name} a trouvé !` : [el("b", {}, name), ` ${text}`, kind === "near" && el("em", {}, "Tu y es presque !")])));
    if (!data.chat.length) chat.append(el("li", { class: "k-hint" }, data.mine ? "Les réponses s'affichent ici." : "Écris tout ce qui te passe par la tête."));
    if (near || said !== data.chat.length) chat.scrollTop = chat.scrollHeight;
    said = data.chat.length;
    form.hidden = !data.can; input.maxLength = data.max; input.placeholder = data.knows ? "Parle avec ceux qui savent" : "C'est quoi ?";
    if (data.can && old?.step !== "draw" && matchMedia("(hover: hover)").matches) input.focus({ preventScroll: true });
    if (data.step === "reveal" && shot !== data.turn && sheet.ops.length) {
      shot = data.turn;
      const small = el("canvas", { width: 640, height: 400 }); small.getContext("2d").drawImage(sheet.canvas, 0, 0, 640, 400);
      if (data.turn === 1) gallery.length = 0;
      gallery.push({ small, word: data.word.join(""), by: data.drawer });
    }
    tick();
  }
  const groups = letters => { const out = [[]]; for (const c of letters) c === " " ? out.push([]) : out.at(-1).push(c); return out; };
  return { node, update, live: message => { if (message.turn === data?.turn) sheet.apply(message.s, message.v); }, stop: () => { clearInterval(ticker); clearInterval(sender); removeEventListener("keydown", keys); } };
}

// À la fin : tous les dessins que cette page a vus passer.
export function exhibition() {
  if (!gallery.length) return null;
  const save = item => { const big = el("canvas", { width: 640, height: 450 }), pen = big.getContext("2d"); pen.fillStyle = "#fff"; pen.fillRect(0, 0, 640, 450); pen.drawImage(item.small, 0, 0); pen.fillStyle = "#1b0d35"; pen.font = "600 24px Fredoka, sans-serif"; pen.fillText(`${item.word}, par ${item.by}`, 16, 434); big.toBlob(blob => { const link = el("a", { href: URL.createObjectURL(blob), download: `${item.word}.png` }); link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 4000); }); };
  return [el("h2", {}, "L'exposition"), el("div", { class: "gallery" }, gallery.map(item => el("figure", {}, item.small, el("figcaption", {}, el("strong", {}, item.word), el("span", {}, `par ${item.by}`), el("button", { type: "button", class: "small", "aria-label": `Enregistrer le dessin ${item.word}`, onclick: () => save(item) }, "Garder")))))];
}
