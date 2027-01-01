// Quiz DOGaming : une question, une réponse à écrire (Cash) ou des choix à demander (Carré, Duo), puis la correction.
import { calmMotion, el } from "./dom.js";

const points = n => `${n} point${n > 1 ? "s" : ""}`, MODES = { cash: "Cash", carre: "Carré", duo: "Duo" };

export function createTrivia(act) {
  const node = el("section", { class: "trivia" });
  let asked = "", drawn = "", data = null, busy = false;

  // Un seul envoi à la fois : deux appuis rapides ne doivent pas prendre Carré puis Duo.
  async function send(action, values) {
    if (busy) return;
    busy = true; node.classList.add("busy");
    try { await act(action, values); } catch { /* le message est déjà affiché */ } finally { busy = false; node.classList.remove("busy"); }
  }

  function head() {
    return el("header", { class: "asked" }, el("div", { class: "facts" }, el("span", { class: "tag count" }, `${data.number} sur ${data.size}`), el("span", { class: "tag" }, data.theme), el("span", { class: "tag" }, data.level)),
      data.title && el("p", { class: "from" }, data.title), el("h2", {}, data.question));
  }

  function chooseMode() {
    const input = el("input", { "aria-label": "Ta réponse", placeholder: "Écris ta réponse", maxlength: data.max, autocomplete: "off", autocapitalize: "none", autocorrect: "off", spellcheck: "false", enterkeyhint: "send" });
    const form = el("form", { class: "cash", onsubmit: event => { event.preventDefault(); const answer = input.value.trim(); if (answer) send("cash", { answer }); else input.focus(); } },
      el("p", {}, el("strong", {}, "Cash"), el("b", {}, points(data.worth.cash))), el("div", {}, input, el("button", { class: "primary" }, "Répondre")));
    const help = (mode, count) => el("button", { type: "button", onclick: () => send("help", { mode }) }, el("strong", {}, MODES[mode]), el("span", {}, `${count} choix`), el("b", {}, points(data.worth[mode])));
    if (matchMedia("(hover: hover)").matches) requestAnimationFrame(() => input.focus({ preventScroll: true }));
    return [form, el("div", { class: "help", role: "group", "aria-label": "Demander des choix" }, help("carre", 4), help("duo", 2))];
  }

  const choices = () => el("ul", { class: "choices4" }, data.choices.map((text, i) => el("li", { class: `o${i}` }, el("button", { type: "button", onclick: () => send("choose", { choice: String(i) }) }, el("b", {}, "ABCD"[i]), el("span", {}, text)))));

  function waiting() {
    const names = data.waiting.length > 3 ? `${data.waiting.length} joueurs` : data.waiting.join(" et ");
    return el("div", { class: "sent" }, data.answer !== null && el("p", { class: "said" }, el("span", {}, `Ta réponse en ${MODES[data.mode]}`), el("strong", {}, data.answer)), el("p", { class: "bubble", role: "status" }, `On attend ${names || "la suite"}…`));
  }

  function result(dog, next) {
    const { answer, note, rows, voided, ours, host } = data.result;
    return [el("div", { class: `truth${voided ? " off" : ""}`, role: "status" }, el("span", {}, voided ? "Question annulée, personne ne marque" : "La bonne réponse"), el("strong", {}, answer), note && el("p", {}, note)),
      next && el("button", { type: "button", class: "primary big", onclick: () => send(next.id, {}) }, next.label),
      el("ol", { class: "marks" }, rows.map(row => el("li", { class: row.right && !voided ? "good" : null }, dog(row.name),
        el("div", {}, el("strong", {}, row.name), el("span", {}, row.mode ? `${MODES[row.mode]} : ${row.text}` : "Pas de réponse")),
        host && !voided && row.mode === "cash" && !row.right && el("button", { type: "button", class: "small", "aria-label": `Compter juste la réponse de ${row.name}`, onclick: () => send("accept", { who: String(row.id) }) }, "Compter juste"),
        el("b", { class: "won" }, row.gain ? `+${row.gain}` : "0"), el("em", {}, points(row.total))))),
      !ours && el("p", { class: "credit" }, "Question d'", el("a", { href: "https://www.openquizzdb.org/", target: "_blank", rel: "noopener" }, "OpenQuizzDB"), ", licence ", el("a", { href: "https://creativecommons.org/licenses/by-sa/4.0/deed.fr", target: "_blank", rel: "noopener" }, "CC BY-SA 4.0"))];
  }

  function update(next, dog, go) {
    data = next;
    const question = `${data.number}/${data.question}`, step = JSON.stringify([question, data.result, data.can, data.mode, data.result ? go : null, data.can ? null : data.waiting]);
    if (step === drawn) return; // la réponse en train d'être écrite reste là quand les autres répondent
    const revealed = data.result && !drawn.includes('"rows"'), fresh = question !== asked;
    drawn = step; asked = question;
    node.replaceChildren(head(), ...[data.result ? result(dog, go) : !data.can ? waiting() : data.mode ? choices() : chooseMode()].flat().filter(Boolean));
    // Descendu lire la correction : on remonte à la nouvelle question, ou à la réponse.
    if ((fresh || revealed) && node.getBoundingClientRect().top < 0) node.scrollIntoView({ behavior: calmMotion() ? "auto" : "smooth", block: "start" });
    if (calmMotion()) return;
    const pop = (item, delay) => item.animate([{ transform: "translateY(14px) scale(.97)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 320, delay, fill: "backwards", easing: "cubic-bezier(.2, 1.25, .4, 1)" });
    if (fresh) pop(node.firstElementChild, 0);
    if (revealed) [node.querySelector(".truth"), ...node.querySelectorAll(".marks li")].forEach((item, i) => pop(item, i * 70));
  }
  return { node, update };
}
