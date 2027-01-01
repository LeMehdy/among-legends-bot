// Tarot : la table ronde, le pli au milieu, les enchères, l'écart et la main en éventail.
import { calmMotion, el } from "./dom.js";
import { sound } from "./react.js";

const SIGNS = ["♠", "♥", "♦", "♣"], SUITS = ["pique", "cœur", "carreau", "trèfle"], FACES = { 11: ["V", 4, "Valet"], 12: ["C", 1, "Cavalier"], 13: ["D", 3, "Dame"], 14: ["R", 2, "Roi"] };
const TRUMPS = [21, 4, 0, 8, 5, 6, 7, 10, 1, 11, 16, 15, 20, 24, 19, 22, 14, 18, 17, 23, 9, 25]; // un chien par atout, l'Excuse en premier
const TIMES = { 1: "×1", 2: "×2", 3: "×4", 4: "×6" };
// Places autour de la table, en pourcentage : toi en bas, puis le jeu tourne vers la droite. Les plis tombent entre chaque joueur et le centre.
const PLACES = { 3: [[50, 92], [86, 30], [14, 30]], 4: [[50, 92], [89, 48], [50, 15], [11, 48]], 5: [[50, 92], [89, 55], [71, 15], [29, 15], [11, 55]] };
const SPOTS = { 3: [[50, 66], [65, 47], [35, 47]], 4: [[50, 65], [66, 52], [50, 44], [34, 52]], 5: [[50, 66], [68, 57], [59, 44], [41, 44], [32, 57]] };
const plural = (n, word) => `${n} ${word}${Math.abs(n) > 1 ? "s" : ""}`, signed = n => n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0";

const cardName = card => {
  if (card === 0) return "l'Excuse";
  if (card < 22) return card === 1 ? "le Petit" : `le ${card} d'atout`;
  const rank = (card - 22) % 14 + 1;
  return `${rank === 1 ? "As" : FACES[rank]?.[2] || rank} de ${SUITS[Math.floor((card - 22) / 14)]}`;
};

function cardFace(card) {
  const trump = card < 22, suit = trump ? 4 : Math.floor((card - 22) / 14), rank = trump ? card : (card - 22) % 14 + 1, face = !trump && FACES[rank], dog = trump ? TRUMPS[card] : face && face[1];
  const label = trump ? card || "✦" : rank === 1 ? "A" : face ? face[0] : rank, sign = trump ? "★" : `${SIGNS[suit]}\uFE0E`;
  return el("span", { class: `tr-card s${suit}${[0, 1, 21].includes(card) ? " bout" : ""}` }, el("b", {}, `${label}`, el("i", {}, sign)),
    dog || dog === 0 ? el("img", { src: `/static/art/dog${dog}.png`, alt: "", draggable: "false" }) : el("em", {}, sign), el("b", { class: "low" }, `${label}`, el("i", {}, sign)));
}
const back = () => el("span", { class: "tr-card back" });

export function createTarot({ act }) {
  const info = el("div", { class: "tr-info" }), cloth = el("div", { class: "tr-cloth" }), seats = el("ul", { class: "tr-seats", "aria-label": "Joueurs à table" }), middle = el("div", { class: "tr-middle" }), lay = el("div", { class: "tr-lay" });
  const ask = el("div", { class: "tr-ask", "aria-live": "polite" }), hand = el("div", { class: "tr-hand", role: "group", "aria-label": "Tes cartes" }), sums = el("div", { class: "tr-sums", hidden: true }), node = el("section", { class: "tarot" }, info, cloth, sums, ask, hand);
  const again = el("button", { type: "button", class: "small tr-again", hidden: true, onclick: () => review() }, "Dernier pli");
  cloth.append(middle, seats, lay, again);
  let data = null, dog = null, seen = "", key = "", raised = null, chosen = new Set(), slam = false, busy = false, sweep = 0, wasMine = false, looking = 0, fullAt = 0, handKey = "";
  const down = new Map(); // cartes du pli affiché

  async function send(action, values) {
    if (busy) return;
    busy = true; node.classList.add("busy");
    if (action === "play" && data.full) await new Promise(done => setTimeout(done, fullAt + 900 - Date.now())); // laisse à tous le temps de voir la dernière carte du pli
    try { await act(action, values); } catch { /* le message est déjà affiché */ } finally { busy = false; node.classList.remove("busy"); }
  }
  const place = (uid, list) => list[data.seats.length][data.seats.findIndex(seat => seat.id === uid)];
  const put = (item, [x, y]) => { item.style.setProperty("--x", `${x}%`); item.style.setProperty("--y", `${y}%`); return item; };
  const nameOf = uid => data.seats.find(seat => seat.id === uid)?.name;

  // ── La table ──
  function paintInfo() {
    const taker = data.seats.find(seat => seat.taker), camp = { taker: "Tu attaques", ally: `Tu es l'allié de ${taker?.name}`, defense: "Tu défends" }[data.camp];
    info.replaceChildren(...[el("span", {}, data.deals ? `Donne ${data.deal} sur ${data.deals}` : `Donne ${data.deal}`), data.contract && taker && el("span", { class: "gold" }, `${data.contract} de ${taker.name}`), data.slam && el("span", { class: "gold" }, "Chelem annoncé"),
      data.called !== null && data.step !== "call" && el("span", {}, `Appelle ${data.called_name}`), camp && el("span", { class: data.camp }, camp)].filter(Boolean));
    again.hidden = !data.previous.length || data.step !== "play";
  }

  function paintSeats() {
    seats.replaceChildren(...data.seats.map(seat => {
      const says = data.step === "bid" ? seat.bid || (seat.id === data.turn ? "…" : null) : null;
      const role = seat.taker ? "Preneur" : seat.ally ? "Allié" : seat.dealer && data.step === "bid" ? "Donne" : null;
      const shown = seat.handful && el("div", { class: "tr-shown", title: seat.handful[0] }, el("small", {}, seat.handful[0]), el("div", {}, seat.handful[1].map(cardFace)));
      return put(el("li", { class: [seat.id === data.turn && "turn", seat.id === data.me && "me", seat.taker && "taker", seat.ally && "ally"].filter(Boolean).join(" ") || null },
        says && seat.id !== data.me && el("span", { class: `tr-says${seat.bid && seat.bid !== "Passe" ? " bold" : ""}` }, says), dog(seat.name), el("strong", {}, seat.name), el("span", { class: "tr-state" }, [role && el("b", {}, role), data.step === "play" && plural(seat.tricks, "pli"), data.step === "bid" && (seat.id === data.me ? seat.bid || false : !role && plural(seat.total, "point"))].filter(Boolean)), shown), place(seat.id, PLACES));
    }));
    const busyMiddle = data.mine && (data.step === "bid" || data.step === "call"), dogCards = busyMiddle ? [] : data.step === "dog" && data.dog.length ? data.dog.map(cardFace) : data.hidden && data.step !== "play" ? Array.from({ length: data.hidden }, back) : [];
    middle.replaceChildren(...[dogCards.length > 0 && el("div", { class: "tr-dog" }, dogCards), dogCards.length > 0 && el("p", {}, data.step === "dog" && data.dog.length ? "Le chien" : "Le chien, face cachée"), data.news && !busyMiddle && el("p", { class: "tr-news" }, data.news)].filter(Boolean));
  }

  function fly(card, [dx, dy], out) {
    if (calmMotion()) return out?.();
    const away = { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(.55)`, opacity: out ? 0 : .4 }, run = card.animate(out ? [{}, away] : [away, {}], { duration: out ? 380 : 300, easing: out ? "ease-in" : "cubic-bezier(.2, .9, .3, 1)", fill: out ? "forwards" : "none" });
    if (out) run.onfinish = out;
  }
  const toward = (from, to) => [(to[0] - from[0]) / 100 * cloth.clientWidth, (to[1] - from[1]) / 100 * cloth.clientHeight];

  function paintTrick(first) {
    const mark = data.trick.length ? `${data.deal}/${data.trick[0].join("-")}` : "";
    if (mark !== key) { clearTimeout(sweep); sweep = 0; lay.replaceChildren(); down.clear(); key = mark; }
    else if (looking) { lay.replaceChildren(...[...down.values()]); }
    clearTimeout(looking); looking = 0;
    for (const [uid, card] of data.trick) {
      if (down.has(uid)) continue;
      const spot = place(uid, SPOTS), item = put(el("div", { class: "tr-down", "aria-label": `${nameOf(uid)} : ${cardName(card)}`, role: "img" }, cardFace(card)), spot);
      item.style.setProperty("--tilt", `${(card * 37 % 13) - 6}deg`);
      down.set(uid, item); lay.append(item);
      if (!first) { fly(item, toward(spot, place(uid, PLACES))); sound("card"); }
    }
    for (const [uid, item] of down) item.classList.toggle("best", uid === data.best);
    if (data.full && !sweep) fullAt = Date.now();
    if (data.full && !sweep) sweep = setTimeout(() => { // le gagnant ramasse
      for (const [uid, item] of down) fly(item, toward(place(uid, SPOTS), place(data.best ?? data.turn, PLACES)), () => item.remove());
    }, 1500);
  }

  function review() {
    clearTimeout(looking);
    lay.replaceChildren(...data.previous.map(([uid, card]) => put(el("div", { class: "tr-down past", role: "img", "aria-label": `${nameOf(uid)} : ${cardName(card)}` }, cardFace(card)), place(uid, SPOTS))));
    looking = setTimeout(() => { looking = 0; lay.replaceChildren(...(data.full ? [] : [...down.values()])); }, 2600);
  }

  // ── Ce qu'il y a à faire ──
  function paintAsk() {
    const out = [], left = data.keep - chosen.size;
    if (data.step === "bid" && data.mine) out.push(el("h2", {}, "À toi d'annoncer"), el("div", { class: "tr-bids" }, el("button", { type: "button", onclick: () => send("bid", { bid: "0" }) }, "Passer"), data.bids.map(([n, name]) => el("button", { type: "button", class: "primary", onclick: () => send("bid", { bid: String(n) }) }, name, el("small", {}, TIMES[n])))));
    else if (data.step === "call" && data.mine) out.push(el("h2", {}, "Appelle ton allié"), el("div", { class: "tr-calls" }, data.calls.map(card => el("button", { type: "button", "aria-label": `Appeler ${cardName(card)}`, onclick: () => send("call", { card: String(card) }) }, cardFace(card)))), el("p", {}, "Celui qui a cette carte joue avec toi, en secret."));
    else if (data.step === "dog" && data.mine) {
      const box = el("input", { type: "checkbox", onchange: event => { slam = event.target.checked; } }); box.checked = slam;
      out.push(el("p", { class: "tr-todo" }, !data.keep ? "Le chien reste caché. À toi de lancer la donne." : left ? `Choisis encore ${plural(left, "carte")} à écarter. Leurs points sont pour toi.` : "Ton écart est prêt."),
        el("div", { class: "row" }, el("button", { type: "button", class: "primary", disabled: left !== 0 && data.keep > 0, onclick: () => send("discard", { cards: [...chosen].join(","), slam: slam ? "yes" : "no" }) }, data.keep ? `Écarter (${chosen.size} sur ${data.keep})` : "Commencer"), el("label", { class: "tr-slam" }, box, "J'annonce le chelem")));
    } else if (data.step === "play" && data.mine) out.push(el("h2", {}, "À toi de jouer"), raised !== null && el("p", {}, `Touche encore ${cardName(raised)} pour la jouer.`));
    else if (data.step !== "result" && data.waits) out.push(el("p", { class: "tr-wait" }, data.step === "bid" ? `${data.waits} réfléchit à son annonce` : data.step === "call" ? `${data.waits} choisit qui appeler` : data.step === "dog" ? `${data.waits} prépare son jeu` : `À ${data.waits} de jouer`));
    if (data.handful) out.push(el("div", { class: "row" }, el("button", { type: "button", onclick: () => send("handful", {}) }, `Montrer ma ${data.handful[0].toLowerCase()} (${data.handful[1]} points)`), el("p", { class: "muted" }, "Avant ta première carte. Les points vont au camp qui gagne.")));
    ask.replaceChildren(...out.flat().filter(Boolean));
    const inside = data.mine && (data.step === "bid" || data.step === "call"); // les annonces se font au milieu du tapis
    if (inside !== (ask.parentNode === cloth)) inside ? cloth.append(ask) : sums.after(ask);
  }

  // ── Ta main ──
  function touch(card) {
    if (data.step === "dog" && data.mine && data.keep) {
      if (chosen.has(card)) chosen.delete(card); else if (chosen.size < data.keep) chosen.add(card);
      paintHand(); return paintAsk();
    }
    if (!data.mine || data.step !== "play" || !data.legal.includes(card)) return;
    if (finger && raised !== card) { raised = card; paintHand(); return paintAsk(); } // au doigt : un appui pour viser, un autre pour jouer
    raised = null; send("play", { card: String(card) });
  }
  function paintHand() {
    const discarding = data.step === "dog" && data.mine && data.keep > 0, playing = data.step === "play" && data.mine, spare = data.spare.length && data.firm.every(card => chosen.has(card));
    const mark = JSON.stringify(data.hand);
    if (mark !== handKey) {
      const gone = handKey ? new Set(JSON.parse(handKey)) : new Set();
      hand.replaceChildren(...data.hand.map(card => { const item = el("button", { type: "button", "data-card": card, "aria-label": cardName(card), onclick: () => touch(card) }, cardFace(card)); if (!gone.size && !calmMotion()) item.classList.add("dealt"); return item; }));
      handKey = mark; fan();
    }
    for (const item of hand.children) {
      const card = +item.dataset.card, can = discarding ? chosen.has(card) || data.firm.includes(card) || (spare && data.spare.includes(card)) : playing ? data.legal.includes(card) : true;
      item.classList.toggle("off", !can); item.classList.toggle("up", chosen.has(card) || raised === card); item.classList.toggle("new", data.fresh.includes(card));
      item.setAttribute("aria-disabled", String(!can || (!discarding && !playing)));
      if (discarding) item.setAttribute("aria-pressed", String(chosen.has(card))); else item.removeAttribute("aria-pressed");
    }
  }
  function fan() { // les cartes se chevauchent juste ce qu'il faut ; deux rangées sur un petit écran
    const width = hand.clientWidth, items = [...hand.children], n = items.length;
    if (!width || !n) return;
    const small = width < 620, rows = small ? Math.ceil(n / 9) : 1, drop = rows > 2 ? .72 : .98, size = small ? 76 : Math.min(112, Math.max(92, width / 10)), per = Math.ceil(n / rows), step = Math.min(size * .8, (width - size - 4) / Math.max(1, per - 1));
    hand.style.setProperty("--w", `${size}px`); hand.style.height = `${size * 1.72 + 26 + (rows - 1) * size * drop}px`;
    items.forEach((item, i) => {
      const row = Math.floor(i / per), at = i % per, count = Math.min(per, n - row * per), lean = at - (count - 1) / 2;
      item.style.left = `${(width - size - step * (count - 1)) / 2 + at * step}px`; item.style.top = `${22 + row * size * drop + (rows > 1 ? 0 : lean * lean * 14 / Math.max(20, count * count / 4))}px`;
      item.style.setProperty("--lean", `${rows > 1 ? 0 : lean * 14 / Math.max(8, count)}deg`); item.style.setProperty("--i", i); item.style.zIndex = i;
    });
  }
  let finger = false;
  hand.onpointerdown = event => { finger = event.pointerType === "touch"; };
  hand.onkeydown = () => { finger = false; };
  new ResizeObserver(fan).observe(hand);

  // ── Les comptes ──
  function paintSums() {
    const r = data.result;
    sums.hidden = !r; cloth.hidden = Boolean(r); hand.hidden = Boolean(r) || data.me === null; node.classList.toggle("counted", Boolean(r));
    if (!r) return sums.replaceChildren();
    const points = parseFloat(r.points.replace(",", ".")), gauge = el("div", { class: "tr-gauge", role: "img", "aria-label": `${r.points} points sur 91, il en fallait ${r.target}` }, el("i"), el("b", {}, el("span", {}, `${r.target} à faire`)));
    gauge.style.setProperty("--got", points / 91); gauge.style.setProperty("--need", r.target / 91);
    sums.replaceChildren(el("header", { class: r.won ? "won" : "lost" }, el("h2", {}, r.title), el("p", {}, `${r.contract}, ${r.points} points ${r.bouts}.`), gauge),
      el("ul", { class: "tr-gains" }, r.gains.map(([name, gain, total, attack]) => el("li", { class: attack ? "attack" : null }, dog(name), el("strong", {}, name, attack && el("small", {}, "Attaque")), el("b", { class: gain > 0 ? "good" : gain < 0 ? "bad" : "muted" }, signed(gain)), el("span", {}, plural(total, "point"))))),
      el("details", {}, el("summary", {}, "Le détail du calcul"), el("dl", {}, r.lines.map(([label, n]) => el("div", {}, el("dt", {}, label), el("dd", {}, signed(n)))), el("div", { class: "sum" }, el("dt", {}, "Contre chaque défenseur"), el("dd", {}, signed(r.each)))), el("p", {}, r.kept), el("div", { class: "tr-dog" }, r.aside.map(cardFace))));
  }

  function update(next, dogOf) {
    const now = JSON.stringify(next), first = !data;
    if (now === seen) return;
    if (!data || data.deal !== next.deal || data.step !== next.step) { chosen = new Set(); slam = false; }
    const turned = !data || data.turn !== next.turn || data.step !== next.step;
    data = next; dog = dogOf; seen = now;
    if (turned || !data.legal.includes(raised)) raised = null;
    for (const card of chosen) if (!data.hand.includes(card)) chosen.delete(card);
    paintInfo(); paintSums();
    if (!data.result) { paintSeats(); paintTrick(first); paintHand(); } else { lay.replaceChildren(); down.clear(); key = ""; clearTimeout(sweep); sweep = 0; handKey = ""; hand.replaceChildren(); }
    paintAsk();
    if (data.mine && !wasMine && !first) sound("turn");
    wasMine = data.mine; node.classList.toggle("mine", data.mine);
  }
  return { node, update, stop: () => { clearTimeout(sweep); clearTimeout(looking); } };
}
