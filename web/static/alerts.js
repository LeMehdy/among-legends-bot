// Voix, son et notifications, communs à tous les jeux.
const $ = id => document.getElementById(id);
const synth = window.speechSynthesis;
const FRESH = 180; // secondes : au-delà, un message manqué n'est plus lu tout haut
let armed = false, hidden = false, talking = false,  audio = null, current = null, voices = [], latest = null, calm = false, onHide = () => {};
let prefs = {}, heard = {};
try { prefs = JSON.parse(localStorage.alerts || "{}"); heard = JSON.parse(sessionStorage.heard || "{}"); } catch { /* stockage bloqué */ }
const keep = () => { try { localStorage.alerts = JSON.stringify(prefs); sessionStorage.heard = JSON.stringify(heard); } catch { /* idem */ } };

export const isHidden = () => hidden;
const say = text => { $("sound-state").textContent = text; };
const LISTEN = "Tu dois entendre deux notes, puis ma voix. Sinon, vérifie que l'onglet n'est pas en muet (clic droit sur l'onglet) et que Windows envoie le son au bon casque.";
// Le navigateur coupe le son à chaque rechargement, jusqu'au premier clic sur la page.
const touched = () => navigator.userActivation?.hasBeenActive ?? false;

function arm(text) {
  armed = true;
  $("arm").hidden = true;
  $("sound").classList.remove("off");
  try { audio = new AudioContext(); } catch { /* pas de son, la voix suffit */ }
  chime();
  speak(text);
  if (!prefs.armed) { prefs.armed = true; keep(); }
}

function loadVoices() {
  voices = synth ? synth.getVoices().filter(v => /^fr/i.test(v.lang)) : [];
  $("voice").replaceChildren(...(voices.length ? voices.map(v => new Option(v.name, v.voiceURI)) : [new Option("Aucune voix française trouvée", "")]));
  const best = voices.find(v => v.voiceURI === prefs.voice) || voices.find(v => /natural/i.test(v.name)) || voices[0];
  if (best) $("voice").value = best.voiceURI;
}

const spoken = text => text.replace(/\p{Extended_Pictographic}|\uFE0F/gu, "").replace(/\bPO\b/g, "P O").replace(/\/(\p{L})/gu, "slash $1")
  .replace(/\p{Lu}{4,}/gu, word => word.toLowerCase()).replace(/[«»]/g, "");

export function speak(text, interrupt = false) {
  if (!synth) return say("Ce navigateur ne sait pas lire un texte. Essaie avec Chrome ou Edge.");
  if (interrupt) { synth.cancel(); talking = false; }
  synth.resume(); // Chrome reste parfois en pause après une longue attente
  const words = current = new SpeechSynthesisUtterance(spoken(text)); // gardé en mémoire : sinon Chrome peut couper la lecture
  const voice = voices.find(v => v.voiceURI === $("voice").value);
  if (voice) words.voice = voice;
  words.lang = "fr-FR"; words.rate = +$("rate").value; words.volume = +$("volume").value;
  let started = false;
  const failed = () => { if (current === words) say("La voix n'a pas pu parler. Choisis-en une autre dans « Régler la voix »."); };
  words.onstart = () => { started = talking = true; ready(); };
  words.onend = () => { talking = false; };
  words.onerror = event => { talking = false; if (!["canceled", "interrupted"].includes(event.error)) failed(); };
  synth.speak(words);
  setTimeout(() => { if (!started && !talking) failed(); }, 4000);
}

function chime() {
  if (!audio) return;
  audio.resume();
  [660, 880].forEach((pitch, i) => {
    const osc = audio.createOscillator(), gain = audio.createGain(), at = audio.currentTime + i * .13;
    osc.frequency.value = pitch;
    gain.gain.setValueAtTime(.15 * $("volume").value, at);
    gain.gain.exponentialRampToValueAtTime(.001, at + .25);
    osc.connect(gain).connect(audio.destination);
    osc.start(at); osc.stop(at + .26);
  });
}

function notify(message) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  try {
    // Écran caché : la notification ne montre rien, au cas où l'écran est partagé.
    const note = new Notification(hidden ? "Nouveau message" : message.title, { body: hidden ? (calm ? "Il t'attend sur le site." : "Il est lu dans ton casque.") : message.text, icon: "/static/art/icon.png", silent: calm });
    note.onclick = () => { window.focus(); note.close(); };
  } catch { /* certains téléphones n'acceptent pas les notifications d'une page ouverte */ }
}

function ready() {
  const allowed = "Notification" in window && Notification.permission === "granted";
  say(allowed ? "Voix et notifications actives. Garde cette page ouverte (épingle l'onglet) et ton casque sur les oreilles."
    : "Voix active, mais les notifications sont bloquées par le navigateur. Garde cette page ouverte et ton casque sur les oreilles.");
}

// Messages du salon, du plus récent au plus ancien. Chacun n'est annoncé qu'une fois, même après une coupure.
// `silent` : ce jeu se suit à l'écran, sans voix ni son. Seules les notifications déjà acceptées restent.
export function receive(room, messages, quiet = false, silent = false) {
  if (silent && !calm) synth?.cancel();
  calm = silent;
  $("sound").classList.toggle("calm", calm);
  latest = messages[0] || null;
  $("replay").hidden = !armed || !latest;
  // Son déjà activé avant le rechargement, et un clic a eu lieu depuis : on le rallume tout seul.
  if (!calm && !armed && prefs.armed && touched()) arm("Son rallumé.");
  $("sound").classList.toggle("off", !armed && !calm);
  const fresh = messages.filter(m => m.id > (heard[room] || 0) && m.age < FRESH).reverse();
  if (!armed && !calm) {
    if (fresh.length) say("Le son est coupé et un message t'attend. Active la voix pour l'entendre.");
    return;
  }
  if (messages.length) { heard[room] = messages[0].id; keep(); }
  if (!fresh.length || quiet) return;
  if (!calm) chime();
  for (const message of fresh) { notify(message); if (!calm) speak(message.text); }
}

export const announce = text => { if (armed && !calm) { chime(); speak(text); } };

export function setup(changed, replayRoom) {
  onHide = changed;
  loadVoices();
  synth?.addEventListener?.("voiceschanged", loadVoices);
  for (const id of ["rate", "volume"]) if (prefs[id]) $(id).value = prefs[id];
  for (const id of ["voice", "rate", "volume"]) $(id).onchange = () => { prefs[id] = $(id).value; keep(); };
  say(prefs.armed ? "Le son est coupé depuis le rechargement de la page. Clique n'importe où pour le rallumer." : "Le son est coupé. Active la voix, puis mets ton casque. Sans ça, tu n'entendras pas tes ordres.");
  const wake = () => { if (!calm && !armed && prefs.armed && !$("sound").hidden) { arm("Son rallumé."); replayRoom(); } };
  for (const event of ["click", "keyup"]) addEventListener(event, wake);
  $("arm").onclick = async () => {
    if (!armed) arm("Voix activée. Bonne partie.");
    if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission();
    ready();
    replayRoom();
  };
  $("replay").onclick = () => latest && speak(latest.text, true);
  $("test").onclick = () => {
    if (armed) { chime(); speak("Voilà ma voix.", true); } else { arm("Voilà ma voix."); replayRoom(); }
    $("sound-help").textContent = LISTEN;
  };
  $("hide").onclick = () => {
    hidden = !hidden;
    $("hide").textContent = hidden ? "Montrer l'écran" : "Cacher l'écran";
    $("hide").setAttribute("aria-pressed", hidden);
    onHide();
  };
}
