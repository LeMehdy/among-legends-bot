// Bomb Party : la bombe au centre, les joueurs en cercle, et un seul champ où l'on voit écrire celui qui la tient.
import { calmMotion, el } from "./dom.js";

const plain = text => text.toLowerCase().replaceAll("œ", "oe").replaceAll("æ", "ae").normalize("NFD").replace(/[^a-z]/g, "");

// Tic-tac et explosion, fabriqués par le navigateur. Le rythme suit l'âge de la bombe et ne dit rien du moment de l'explosion.
function createSound() {
  let context = null, muted = false;
  try { muted = localStorage.bombMuted === "1"; } catch { /* stockage bloqué */ }
  const ready = () => { if (muted) return null; context ??= new AudioContext(); if (context.state === "suspended") context.resume().catch(() => {}); return context.state === "running" ? context : null; };
  function note(from, to, length, volume, type) {
    const audio = ready();
    if (!audio) return;
    const at = audio.currentTime, tone = audio.createOscillator(), gain = audio.createGain();
    tone.type = type; tone.frequency.setValueAtTime(from, at); tone.frequency.exponentialRampToValueAtTime(to, at + length);
    gain.gain.setValueAtTime(volume, at); gain.gain.exponentialRampToValueAtTime(.001, at + length);
    tone.connect(gain).connect(audio.destination); tone.start(at); tone.stop(at + length);
  }
  return {
    tick: high => note(high ? 1250 : 940, high ? 900 : 700, .05, .09, "square"),
    pass: () => note(420, 840, .13, .12, "triangle"),
    miss: () => note(190, 120, .2, .13, "sawtooth"),
    mine: () => { note(660, 670, .12, .14, "triangle"); setTimeout(() => note(990, 1000, .18, .14, "triangle"), 110); },
    boom() {
      const audio = ready();
      if (!audio) return;
      const buffer = audio.createBuffer(1, audio.sampleRate, audio.sampleRate), data = buffer.getChannelData(0), noise = audio.createBufferSource(), filter = audio.createBiquadFilter(), gain = audio.createGain();
      for (let i = 0; i < data.length; i++) data[i] = (Math.random() * 2 - 1) * (1 - i / data.length) ** 3;
      noise.buffer = buffer; filter.type = "lowpass"; filter.frequency.value = 700; gain.gain.value = .5;
      noise.connect(filter).connect(gain).connect(audio.destination); noise.start();
      note(130, 35, .6, .35, "sine");
    },
    get muted() { return muted; },
    toggle() { muted = !muted; try { localStorage.bombMuted = muted ? "1" : "0"; } catch { /* stockage bloqué */ } },
    close: () => context?.close().catch(() => {}),
  };
}

export function createBomb({ send, type }) {
  const sound = createSound(), seats = el("ul", { "aria-label": "Joueurs de la manche" }), needle = el("div", { class: "needle" }), letters = el("b", { "aria-live": "assertive" }), device = el("div", { class: "device" }, el("img", { src: "/static/art/bombe.png", alt: "" }), letters);
  const arena = el("div", { class: "arena" }, needle, device, seats), input = el("input", { "aria-label": "Ton mot", autocomplete: "off", autocapitalize: "none", autocorrect: "off", spellcheck: "false", enterkeyhint: "send" });
  const why = el("p", { class: "why", role: "status" }), bonus = el("div", { class: "bonus", role: "img" }), form = el("form", { class: "word" }, input, el("button", { class: "primary" }, "Envoyer"));
  const hush = el("button", { type: "button", class: "small hush", onclick: () => { sound.toggle(); label(); } }), node = el("section", { class: "bombparty" }), label = () => { hush.textContent = sound.muted ? "Remettre les bruits" : "Couper les bruits"; };
  let data = null, drawnRound = "", people = new Map(), angle = 0, timer = 0, litAt = 0, before = {}, dog = null;
  label();

  // Le champ reste le même toute la manche : le retirer fermerait le clavier du téléphone. Hors de ton tour, il montre le mot des autres.
  input.addEventListener("beforeinput", event => { if (!data?.mine) event.preventDefault(); });
  input.addEventListener("input", () => { if (data?.mine) type(input.value.slice(0, data.max)); });
  form.onsubmit = event => {
    event.preventDefault();
    const word = input.value.trim();
    if (!data?.mine || !word) return;
    const turn = data.turn;
    send(word).catch(error => { if (data?.turn === turn && data.mine) refuse(error.message); }); // la bombe est peut-être déjà passée
    input.focus();
  };

  function refuse(text) {
    why.textContent = text; why.classList.add("bad");
    form.classList.remove("no"); void form.offsetWidth; form.classList.add("no");
    sound.miss();
  }
  function beat() {
    clearTimeout(timer);
    if (data?.step !== "play" || !node.isConnected) return;
    const age = (performance.now() - litAt) / 1000, every = Math.max(230, 900 - age * 32);
    device.style.setProperty("--beat", `${every * 2}ms`);
    if (!document.hidden) sound.tick(data.mine);
    timer = setTimeout(beat, every);
  }
  const marked = (word, group) => { // les lettres imposées ressortent dans le mot trouvé
    const at = group ? plain(word).indexOf(group) : -1;
    return at < 0 || plain(word).length !== word.length ? word : [word.slice(0, at), el("mark", {}, word.slice(at, at + group.length)), word.slice(at + group.length)];
  };

  function sit() {
    people = new Map();
    seats.replaceChildren(...data.seats.map(({ name }, i) => {
      const a = i / data.seats.length * 2 * Math.PI, hearts = el("div", { class: "hearts", role: "img" }), said = el("span", { class: "said" }), seat = el("li", {}, dog(name), el("strong", { title: name }, name), hearts, said);
      seat.style.setProperty("--x", Math.sin(a).toFixed(4)); seat.style.setProperty("--y", (-Math.cos(a)).toFixed(4));
      people.set(name, { seat, hearts, said, a: a * 180 / Math.PI, lives: 0, word: "", at: i });
      return seat;
    }));
  }

  function update(next, dogOf) {
    const old = data;
    data = next; dog = dogOf;
    if (data.step === "result") {
      clearTimeout(timer);
      if (old?.step === "result" && old.round === data.round) return;
      node.replaceChildren(el("h2", {}, data.title), data.text ? el("p", { class: "bubble" }, data.text) : "", el("ol", { class: "final" }, data.ranks.map(row => el("li", {}, dog(row.name), el("div", {}, el("strong", {}, row.name), el("span", {}, `${row.words} mot${row.words > 1 ? "s" : ""}`)), el("b", {}, row.points ? `+${row.points}` : "0")))));
      return;
    }
    const round = `${data.round}/${data.seats.map(seat => seat.name)}`;
    if (drawnRound !== round || old?.step === "result") { drawnRound = round; sit(); node.replaceChildren(arena, form, why, bonus, hush); before = {}; angle = 0; }
    litAt = performance.now() - data.lit * 1000;
    const fresh = data.turn !== before.turn, blast = data.step === "boom" && before.step !== "boom", first = before.turn === undefined;
    for (const { name, lives, word } of data.seats) {
      const person = people.get(name);
      person.seat.classList.toggle("on", name === data.who && data.step === "play");
      person.seat.classList.toggle("dead", lives === 0);
      person.seat.classList.toggle("hurt", blast && name === data.who);
      if (person.lives !== lives) { person.lives = lives; person.hearts.replaceChildren(...Array.from({ length: Math.max(3, lives) }, (_, i) => el("i", { class: i < lives ? null : "lost" }))); person.hearts.setAttribute("aria-label", `${lives} vie${lives > 1 ? "s" : ""}`); }
      if (person.word !== word) { person.word = word; person.said.replaceChildren(...[marked(word, before.letters)].flat()); }
    }
    if (fresh) {
      const to = people.get(data.who).a;
      angle += ((to - angle) % 360 + 360) % 360; // toujours dans le même sens
      needle.style.setProperty("--turn", `${angle}deg`);
      letters.textContent = data.letters.toUpperCase();
      letters.classList.remove("new"); void letters.offsetWidth; letters.classList.add("new");
      input.value = ""; why.textContent = ""; why.classList.remove("bad"); form.classList.remove("no");
      if (!first && !data.mine) sound.pass();
    }
    form.classList.toggle("mine", data.mine);
    form.hidden = !data.alphabet && !data.seats.some(seat => seat.lives); // un spectateur voit aussi le mot s'écrire
    input.maxLength = data.max;
    input.placeholder = data.mine ? `Un mot avec ${data.letters.toUpperCase()}` : data.step === "play" ? `${data.who} cherche…` : "";
    if (data.mine && (fresh || before.step !== "play")) { input.focus({ preventScroll: true }); sound.mine(); navigator.vibrate?.(60); }
    if (data.miss[0] !== before.miss && data.miss[1] && !first) { if (!data.mine) input.value = data.miss[1]; else input.select(); refuse(data.mine ? data.miss[2] : `${data.miss[1]} : ${data.miss[2].toLowerCase()}`); }
    arena.querySelector(".boom")?.remove();
    if (data.step === "boom") {
      const lost = data.seats.find(seat => seat.name === data.who);
      arena.append(el("div", { class: "boom" }, el("strong", {}, "Boum !")));
      input.value = "";
      why.classList.remove("bad");
      why.textContent = `${lost.lives ? `${data.who} perd une vie.` : `${data.who} n'a plus de vie !`}${data.examples.length ? ` Il y avait : ${data.examples.join(", ")}.` : ""}`;
      if (blast) { sound.boom(); if (!first && !calmMotion()) arena.animate([{ transform: "translate(-9px, 5px)" }, { transform: "translate(8px, -6px)" }, { transform: "translate(-5px, -3px)" }, { transform: "none" }], { duration: 320 }); }
    }
    bonus.hidden = !data.alphabet;
    if (data.alphabet) { bonus.replaceChildren(...data.alphabet.map(([letter, got]) => el("i", { class: got ? "got" : null }, letter))); bonus.setAttribute("aria-label", `Lettres bonus : ${data.alphabet.filter(([, got]) => got).length} sur ${data.alphabet.length}`); }
    const starts = data.step === "play" && before.step !== "play";
    before = { turn: data.turn, step: data.step, letters: data.letters, miss: data.miss[0] };
    if (starts) requestAnimationFrame(beat); // l'élément doit être dans la page
    if (data.step !== "play") clearTimeout(timer);
  }

  return { node, update, live: ({ turn, text }) => { if (data?.step === "play" && !data.mine && turn === data.turn) { input.value = text; why.textContent = ""; why.classList.remove("bad"); } }, stop: () => { clearTimeout(timer); data = null; sound.close(); } };
}
