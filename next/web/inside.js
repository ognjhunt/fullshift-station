/* Which part of a camera's picture Fullshift may see when the arms have stopped: two corners, clicked once by somebody at the robot. */
import { h, button, ask, say } from "./ui.js";

export async function inside(view, act) {
  await act("still");
  const image = h("img", { src: `still/${view}?${Date.now()}`, alt: `What “${view}” sees` });
  try { await image.decode(); }                // before it is there, every click would be its upper left corner
  catch { throw Object.assign(new Error(`No picture came from “${view}”. Check the camera and try again.`), { told: true }); }
  let corners = [];
  const shade = h("div.shade", { hidden: true }), words = h("p.small", { role: "status" });
  const done = button("Show only this part", async () => { await act("inside", { view, corners }); say("Saved."); finish(true); }, { disabled: true });
  const draw = () => {
    words.textContent = ["Click one corner of the inside of the box.", "Now click the corner across from it.", "Is everything of the room outside the frame? To choose again, click a new corner."][corners.length];
    done.disabled = corners.length < 2;
    const [a, b = a] = corners;
    shade.hidden = !a;
    if (a) Object.assign(shade.style, { left: `${Math.min(a[0], b[0]) * 100}%`, top: `${Math.min(a[1], b[1]) * 100}%`, width: `${Math.abs(a[0] - b[0]) * 100}%`, height: `${Math.abs(a[1] - b[1]) * 100}%` });
  };
  image.addEventListener("click", event => {
    const box = image.getBoundingClientRect();
    corners = [...(corners.length < 2 ? corners : []), [(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height]];
    draw();
  });
  let finish;
  draw();
  await ask({ title: `What may Fullshift see of “${view}”?`, roomy: true, close: "Later", body: end => { finish = end; return h("div.stack", {},
    h("p", {}, "When the arms stop, Fullshift gets a few pictures to find out why. Of this camera it gets only what lies inside your frame."),
    h("figure.photo.aim", {}, h("div.frame", {}, image, shade)), words, done); } });
}
