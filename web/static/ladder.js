// Classement à l'aveugle : dix barreaux, un nom à la fois. L'élément reste en place d'un état à l'autre : le nom vole jusqu'à sa place.
import { calmMotion, el } from "./dom.js";

export function createLadder(send) {
  const count = el("span", { class: "tag" }), name = el("strong", { "aria-live": "polite" }), wait = el("p", { role: "status" }), title = el("h2"), hint = el("p", { class: "bubble" });
  const card = el("div", { class: "coming" }, count, name, wait), rungs = el("ol", { class: "rungs" }), node = el("section", { class: "ladder" }, el("header", {}, title, hint), card, rungs);
  const steps = Array.from({ length: 10 }, (_, i) => {
    const text = el("span"), button = el("button", { type: "button", onclick: () => put(i) }, el("b", {}, `${i + 1}`), text);
    rungs.append(el("li", {}, button));
    return { button, text };
  });
  let shown = null, key = "", sending = false;

  function fill(i, value) {
    const { button, text } = steps[i];
    if (text.textContent === (value || "")) return;
    text.textContent = value || "";
    button.classList.toggle("full", Boolean(value));
  }
  function lock(open) {
    steps.forEach(({ button, text }, i) => { button.disabled = !open || Boolean(text.textContent); button.setAttribute("aria-label", text.textContent ? `Place ${i + 1} : ${text.textContent}` : `Mettre à la place ${i + 1}`); });
    node.classList.toggle("open", open);
  }
  async function put(i) {
    if (sending || !shown?.can_place) return;
    const from = name.getBoundingClientRect(), before = shown;
    sending = true;
    fill(i, shown.item);
    lock(false);
    const to = steps[i].text.getBoundingClientRect();
    if (!calmMotion()) steps[i].text.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(1.5)`, transformOrigin: "0 0" }, { transform: "none", transformOrigin: "0 0" }], { duration: 380, easing: "cubic-bezier(.3, 1.3, .5, 1)" });
    card.classList.add("placed");
    const ok = await send({ slot: String(i) });
    sending = false;
    if (!ok && shown === before) { fill(i, null); card.classList.remove("placed"); lock(true); }
    else if (shown !== before) update(shown);
  }

  function update(data) {
    shown = data;
    if (sending) return;
    title.textContent = data.title; hint.textContent = data.hint;
    if (key !== `${data.round}/${data.step}`) {
      key = `${data.round}/${data.step}`;
      count.textContent = `${data.step + 1} sur ${data.size}`; name.textContent = data.item;
      card.classList.remove("placed", "drop"); void card.offsetWidth; card.classList.add("drop");
    }
    rungs.hidden = !data.slots;
    data.slots?.forEach((value, i) => fill(i, value));
    card.classList.toggle("placed", Boolean(data.slots) && !data.can_place);
    wait.textContent = data.can_place ? "Touche une place libre." : `${data.waiting.join(" et ")} réfléchit${data.waiting.length > 1 ? "ent" : ""}…`;
    lock(data.can_place);
  }
  return { node, update };
}

// La révélation : du 10e au 1er, puis le score.
export function drawReveal({ title, hint, kind, result }, dog) {
  const { rows, names, scores } = result, late = i => { const node = i; return n => { n.style.setProperty("--d", `${node}s`); return n; }; };
  const at = i => late((rows.length - i) * .42), end = late(rows.length * .42 + .7);
  const head = el("div", { class: "duel" }, names.map((name, i) => el("div", {}, dog(name), el("strong", {}, name), scores && end(el("b", {}, `${scores[i]}`, el("small", {}, ` sur ${result.best}`))))));
  const list = kind === "avis"
    ? rows.map((row, i) => at(i)(el("li", { class: row.same ? "same" : null }, el("span", { class: "cell" }, row.cells[0]), el("b", {}, `${i + 1}`), el("span", { class: "cell" }, row.cells[1]))))
    : rows.map((row, i) => at(i)(el("li", {}, row.marks.length > 0 && mark(row.marks[0], names[0]), el("div", {}, el("b", {}, `${i + 1}`), el("strong", {}, row.text), row.value && el("span", {}, row.value)), row.marks.length > 1 && mark(row.marks[1], names[1]))));
  const node = el("section", { class: `reveal ${kind}`, onclick: () => node.classList.add("done") }, el("header", {}, el("h2", {}, title), el("p", { class: "bubble" }, hint)), head, el("ol", {}, list),
    end(el("div", { class: "verdict" }, el("h2", {}, result.title), el("p", {}, result.text))), result.source && el("p", { class: "bubble source" }, `Source : ${result.source}`));
  return node;
}
const mark = ({ at, points }, name) => el("span", { class: `mark w${points}`, title: `${name} l'a mis ${at === 1 ? "1er" : `${at}e`}` }, el("i", {}, at === 1 ? "1er" : `${at}e`), el("b", {}, points ? `+${points}` : "0"));
