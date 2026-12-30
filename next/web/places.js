/* What the robot found out about the place it stands in: a few pictures with the names on them. A person can put a name right. */
import { h, field, quiet } from "./ui.js";

let open = false;      // it is drawn anew after each change, and stays as the person left it

export function places({ names, pictures, places }, act) {
  const list = names.map((name, i) => {
    const box = field(name, { value: name, maxlength: 40 }, "input");
    box.input.addEventListener("change", () => act("place", { name, new: box.input.value }));
    return h("li", {}, h("div.stack.tight", {}, box, h("span.small", {}, places[i].slice(name.length + 2)), quiet("This is wrong, forget it", () => act("place", { name, new: "" }))));
  });
  return h("details", { open, ontoggle: event => { open = event.target.open; } }, h("summary", {}, `What it knows of this place (${names.length})`), h("div.stack.tight", {},
    ...Array.from({ length: pictures }, (_, n) => h("img", { src: `place/${n}?${encodeURIComponent(names.join())}`, alt: "What the robot saw, with the names on it" })),
    names.length ? h("ul.rows", {}, list) : h("p.small", {}, "It has no names yet. The AI gives them when it starts.")));
}
