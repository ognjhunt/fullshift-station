/* The only building blocks. A screen is made of these and nothing else. */

const SVG = "http://www.w3.org/2000/svg";

/** h("p.lead", {onclick}, "Words", node, …). Class names after dots. A false or null child is skipped. */
export function h(tag, props, ...children) {
  if (props instanceof Node || typeof props === "string" || Array.isArray(props)) { children.unshift(props); props = null; }
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = [el.className, value].filter(Boolean).join(" ");
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "value" || key === "checked" || key === "disabled" || key === "srcObject") el[key] = value;
    else if (key === "data") Object.assign(el.dataset, value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  add(el, children);
  return el;
}

export function add(el, children) {
  for (const child of [children].flat(9)) if (child !== null && child !== undefined && child !== false) el.append(child);
  return el;
}

let pressed = null, owed = null;
/** Fill `el` with something new. If that takes away what had the focus, or the button that was just pressed, the first new
 *  thing gets it, so someone without a mouse goes on from there and a screen reader says what is new. */
export function put(el, ...children) {
  const held = [pressed, document.activeElement].filter(one => one && one !== el && el.contains(one));
  el.replaceChildren(); add(el, children);
  if (held.length && !held.some(one => el.contains(one))) { if (held.includes(pressed)) pressed = null; owed = el; }
  if (owed && owed.contains(el)) {                                    // also when the new content only comes with a later put
    const lost = [document.body, null].includes(document.activeElement), next = lost && el.querySelector("h1, h2, button, input, textarea");
    if (next) { if (next.matches("h1, h2")) next.tabIndex = -1; next.focus({ preventScroll: true }); }
    if (next || !lost) owed = null;
  }
  return el;
}

/** A headline says the state or the question. Its full stop is the one orange thing on the page. */
export function headline(text, long = text.length > 34) {
  const end = /[.]$/.test(text);
  return h("h1" + (long ? ".long" : ""), { tabindex: "-1" }, end ? text.slice(0, -1) : text, end && h("span.stop", {}, "."));
}

/** A button does what it says. While it works it is busy; if it cannot, the reason appears under it. */
export function button(label, act, { kind = "", key = "", disabled = false, title } = {}) {
  const el = h("button.button" + (kind ? "." + kind.replace(/ /g, ".") : ""), { type: "button", disabled, title }, label, key && h("span.key", {}, key));
  el.addEventListener("click", event => run(el, act, event));
  return el;
}

export function quiet(label, act, { disabled = false } = {}) {
  const el = h("button.quiet", { type: "button", disabled }, label);
  el.addEventListener("click", event => run(el, act, event));
  return el;
}

export async function run(el, act, event) {
  if (el.getAttribute("aria-busy") === "true" || !act) return;
  trouble(el, "");
  const slow = setTimeout(() => el.setAttribute("aria-busy", "true"), 160);
  pressed = el; el.dataset.working = "1"; el.disabled = true;
  try { return await act(event); }
  catch (error) { if (!error.shown) trouble(el, words(error)); }
  finally { clearTimeout(slow); el.removeAttribute("aria-busy"); delete el.dataset.working; el.disabled = false; if (el.isConnected && document.activeElement === document.body) el.focus({ preventScroll: true }); }
}

export const words = error => error && error.message && error.told ? error.message
  : (console.error(error), "That did not work. Nothing was changed. Try it once more.");

/** Say what went wrong next to the thing that was pressed. */
export function trouble(el, text) {
  const home = el.closest(".words, dialog, .tile, .receipt, .stack") || el.parentElement;
  if (!home) return text && say(text);
  let line = home.querySelector(":scope > .trouble");
  if (!line && text) { line = h("p.trouble", { role: "alert" }); (el.closest(".line, .choices, form") || el).after(line); if (line.parentElement !== home) home.append(line); }
  if (line) line.textContent = text;
}

export function photo(source, caption, { alt = "", whole = false, onclick, pressed, tag } = {}) {
  const inner = typeof source === "string" ? h("img", { src: source, alt: alt || caption || "", loading: "lazy" }) : source;
  return h((onclick ? "button" : "figure") + ".photo" + (whole ? ".whole" : ""),
    { onclick, type: onclick && "button", "aria-pressed": pressed === undefined ? null : String(pressed), "aria-label": onclick && (alt || caption) },
    inner, caption && h(onclick ? "span.tag" : "figcaption", {}, caption), tag);
}

/** A picture kept in the station folder. */
export const file = path => "/files/" + localStorage.getItem("station files") + "/" + String(path).split("/").map(encodeURIComponent).join("/");

export const fact = (label, value, kind = "") => h("dl.fact" + (kind ? "." + kind : ""), {}, h("dt", {}, label), h("dd", {}, value));
export const facts = (...list) => h("div.facts", {}, list);

export function rows(list, tag = "ul") {
  return h(tag + ".rows", {}, list.filter(Boolean).map(row => row instanceof Node ? row
    : h("li" + (row[3] ? "." + row[3] : ""), {}, h("span.name", {}, row[0]), h("span.value" + (row[2] ? "." + row[2] : ""), {}, row[1]))));
}

/** One answer out of a few: choices([["above", "Above"], …], picked, value => …) */
export function choices(options, picked, choose, label = "") {
  const box = h("div.choices", { role: "group", "aria-label": label });
  const draw = value => put(box, options.map(([key, text, off]) =>
    h("button.choice", { type: "button", "aria-pressed": String(key === value), disabled: !!off, onclick: () => { if (key !== value || choose.length > 1) { draw(key); choose(key, value); } } }, text)));
  draw(picked);
  box.pick = draw;
  return box;
}

export function field(label, props = {}, tag = "input") {
  const input = h(tag, { ...props });
  const el = h("label.field", {}, h("span", {}, label), input);
  el.input = input;
  return el;
}

/** A sentence that can be changed where it stands. */
export function sentence(text, changed, label) {
  const el = h("textarea.say-it", { rows: "1", "aria-label": label, spellcheck: "true" });
  el.value = text;
  const fit = () => { el.style.height = "auto"; el.style.height = el.scrollHeight + "px"; };
  el.addEventListener("input", fit);
  el.addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); el.blur(); } });
  el.addEventListener("change", () => changed(el.value.trim() || text));
  requestAnimationFrame(fit); addEventListener("resize", fit, { passive: true });
  return el;
}

export const more = (summary, ...children) => h("details", {}, h("summary", {}, summary), h("div.stack", {}, children));

export function svg(path, size = 24, stroke = 2.6) {
  const el = document.createElementNS(SVG, "svg"); el.setAttribute("viewBox", `0 0 ${size} ${size}`); el.setAttribute("aria-hidden", "true");
  const line = document.createElementNS(SVG, "path"); line.setAttribute("d", path); line.setAttribute("fill", "none"); line.setAttribute("stroke", "currentColor");
  line.setAttribute("stroke-width", stroke); line.setAttribute("stroke-linecap", "round"); line.setAttribute("stroke-linejoin", "round");
  el.append(line); return el;
}

/** yes, no, or ask. The word is always there for someone who does not see the colour. */
export function mark(kind, big = false) {
  const el = h("span.mark" + (kind === "no" ? ".no" : kind === "ask" ? ".ask" : kind === "off" ? ".off" : "") + (big ? ".big" : ""), { role: "img", "aria-label": { yes: "yes", no: "no", ask: "can't tell", off: "no answer" }[kind] });
  el.append(kind === "yes" ? svg("M5 12.5l4.6 4.6L19 7.4", 24, 3.2) : kind === "no" ? svg("M6.5 6.5l11 11M17.5 6.5l-11 11", 24, 3.2) : kind === "ask" ? "?" : svg("M6 12h12", 24, 3.2));
  return el;
}
export const markFor = answer => mark({ finished: "yes", "not finished": "no", "can't tell": "ask", refused: "ask" }[answer] || "off");

let quietTimer;
/** The small message at the bottom. It says what just happened, and can take it back. */
export function say(text, { undo, label = "Undo", seconds = 6 } = {}) {
  const box = document.getElementById("said"); clearTimeout(quietTimer);
  put(box, h("div", {}, h("span", {}, text), undo && h("button", { type: "button", onclick: async () => { put(box); try { await undo(); } catch (error) { say(words(error)); } } }, label)));
  quietTimer = setTimeout(() => put(box), (undo ? seconds + 4 : seconds) * 1000);
}

/** A question in front of the page. Resolves with what the pressed action returned, or null when it was closed. */
export function ask({ title, body = [], actions = [], roomy = false, close = "Close" }) {
  return new Promise(resolve => {
    let answer = null;
    const box = h("dialog" + (roomy ? ".roomy" : ""), { "aria-label": title });
    const done = value => { answer = value; box.close(); };
    add(box, h("div.stack", {}, h("h2", { tabindex: "-1", autofocus: true }, title), typeof body === "function" ? body(done) : typeof body === "string" ? h("p.lead", {}, body) : body,
      h("div.line", {}, actions.map(([label, act, kind], i) => (kind === "quiet" ? quiet : button)(label, async () => done(act ? await act() : label), { kind: kind || (i ? "plain" : "") })),
        close && quiet(close, () => box.close()))));
    box.addEventListener("close", () => { box.remove(); resolve(answer); });
    box.addEventListener("click", event => { if (event.target === box) box.close(); });
    document.body.append(box); box.showModal();
  });
}

/** 2:14 PM today, Dec 20 at 2:14 PM before that. */
export function clock(value, formats) {
  const at = value instanceof Date ? value : new Date(value);
  if (isNaN(at)) return "an unknown time";
  // Each list shares its formatters only for the duration of one draw.
  const local = (method, options) => {
    if (!formats || !globalThis.Intl?.DateTimeFormat) return at[method]("en-US", options);
    if (!formats[method]) formats[method] = new Intl.DateTimeFormat("en-US", options);
    return formats[method].format(at);
  };
  const time = local("toLocaleTimeString", { hour: "numeric", minute: "2-digit" });
  if (at.toDateString() === new Date().toDateString()) return time;
  return local("toLocaleDateString", { month: "short", day: "numeric" }) + " at " + time;
}

export function lasting(seconds) {
  seconds = Math.max(0, Math.round(seconds));
  if (seconds < 60) return seconds + " s";
  const minutes = Math.floor(seconds / 60), hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min ${seconds % 60 ? (seconds % 60) + " s" : ""}`.trim();
}

export function plural(word, n) {
  if (n === 1 || !word) return word || "";
  return /(s|x|ch|sh|z)$/.test(word) ? word + "es" : /[^aeiou]y$/.test(word) ? word.slice(0, -1) + "ies" : word + "s";
}
export const count = (n, word) => `${n} ${plural(word, n)}`;
export const listed = (list, last = "and") => list.length < 2 ? (list[0] || "") : list.slice(0, -1).join(", ") + ` ${last} ` + list[list.length - 1];
export const capital = text => text.slice(0, 1).toUpperCase() + text.slice(1);
export const sleep = ms => new Promise(done => setTimeout(done, ms));
