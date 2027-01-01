// Tu me connais ? : une question sur un joueur, quatre réponses. À la révélation, chaque chien va sur la réponse choisie.
import { calmMotion, el } from "./dom.js";

export function createQuiz(send) {
  const node = el("section", { class: "quiz" });
  let key = "", data = null, parts = null, chosen = null, shownResult = false;

  function build(dog) {
    chosen = data.picked; shownResult = false;
    const count = el("span", { class: "tag" }, `${data.number} sur ${data.size}${data.adult ? ", 18+" : ""}`), status = el("p", { class: "bubble", role: "status" });
    const buttons = data.options.map((text, i) => {
      const heads = el("div", { class: "sitting" }), button = el("button", { type: "button", onclick: () => pick(i) }, el("b", {}, "ABCD"[i]), el("span", {}, text));
      return { button, heads, item: el("li", { class: `o${i}` }, button, heads) };
    });
    node.replaceChildren(el("header", {}, dog(data.subject, "huge"), el("div", { class: "asked" }, count, el("h2", {}, data.question))), el("ul", { class: "choices4" }, buttons.map(b => b.item)), status);
    parts = { buttons, status };
  }
  async function pick(i) {
    if (!data.can || chosen === i) return;
    const before = chosen, asked = key;
    chosen = i; paint();
    try { await send(String(i)); } catch { if (key === asked && !data.result) { chosen = before; paint(); } }
  }
  function paint() {
    parts.buttons.forEach(({ button, item }, i) => {
      item.classList.toggle("mine", chosen === i);
      button.setAttribute("aria-pressed", String(chosen === i));
      button.disabled = !data.can;
    });
  }

  function update(next, dog) {
    data = next;
    const now = `${data.number}/${data.question}`;
    if (now !== key) { key = now; build(dog); }
    if (data.result) {
      if (shownResult) return;
      shownResult = true;
      const { answer, picks, title } = data.result;
      node.classList.add("shown");
      parts.status.className = "verdict"; parts.status.textContent = title;
      parts.buttons.forEach(({ item, heads }, i) => {
        item.classList.toggle("right", i === answer);
        item.classList.toggle("wrong", i !== answer);
        heads.replaceChildren(...picks[i].map(([name, points]) => el("span", { title: name }, dog(name), el("strong", {}, name), points > 0 && el("em", {}, `+${points}`))));
      });
      chosen = data.picked; paint();
      if (!calmMotion()) node.querySelectorAll(".sitting span").forEach((head, n) => head.animate([{ transform: "translateY(-46px) scale(.5)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 420, delay: 250 + n * 110, fill: "backwards", easing: "cubic-bezier(.2, 1.6, .4, 1)" }));
      return;
    }
    node.classList.remove("shown");
    if (chosen === null) chosen = data.picked;
    paint();
    const wait = data.waiting.length > 3 ? `${data.waiting.length} joueurs` : data.waiting.join(" et ");
    parts.status.textContent = data.can && chosen === null ? data.mine ? "C'est toi ! Réponds franchement, les autres devinent." : `Qu'est-ce que ${data.subject} va répondre ?` : `On attend ${wait || "la suite"}…`;
  }
  return { node, update };
}
