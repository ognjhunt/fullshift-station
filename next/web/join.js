/* Connecting this computer to its robot: a picture for the camera of a phone, and two words that the phone shows too. */
import { h, headline, button, quiet, svg } from "./ui.js";
import { qrcode } from "./qrcode.js";

/** The address as a picture. Around it stays the white edge that a camera needs. */
function picture(address) {
  const code = qrcode(0, "M"); code.addData(address); code.make();
  const n = code.getModuleCount(), all = [...Array(n).keys()];
  const el = svg(all.flatMap(y => all.filter(x => code.isDark(y, x)).map(x => `M${x + 4} ${y + 4}h1v1h-1z`)).join(""), n + 8);
  el.firstChild.setAttribute("fill", "#000"); el.firstChild.setAttribute("stroke", "none");
  return h("div.scan", { role: "img", "aria-label": "A picture for the camera of your phone" }, el);
}

/** What to show for `join`, from station/join.py: {words, side}. `press` says what a person pressed: start, right or leave. */
export function joining(join, press) {
  if (join.where !== undefined) return { words: [headline("Connected."), h("p.lead", {}, "This computer belongs to ", h("strong", {}, join.where || "its robot"), "."),
    button("That is right", () => press("right")), quiet("That is not our robot", () => press("leave"))] };
  if (join.off) return { words: [headline("Connect this computer."), h("p.lead", {}, "Fullshift then sends the job and the AI for this robot."), button("Connect to Fullshift", () => press("start"))] };
  const why = join.why && h("p.bad", { role: "status" }, join.why);
  if (!join.words) return { words: [headline(join.why ? "Not connected yet." : "One moment."), why || h("p.lead", {}, "Asking Fullshift for a picture to scan.")] };
  const address = `${join.office}/join/${join.code}`;
  return {
    words: [headline("Scan this with your phone."), h("p.lead", {}, "Use the phone on which you opened your private link. It asks which words you see here:"),
      h("p.two-words", {}, join.words), why,
      h("a.quiet", { href: `${address}/${location.port}`, target: "_blank", rel: "noopener" }, "My private link is open on this computer"), join.note && h("p.bad", { role: "status" }, join.note),
      h("p.small", {}, "No phone and no link? Call Fullshift and read out the two words. The picture is good for ten minutes, then a new one comes by itself.")],
    side: picture(address),
  };
}
