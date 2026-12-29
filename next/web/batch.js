/* A batch on the robot's page: many rounds from one press. How many are right, what it does now, and one red button. */
import { h, headline, button, quiet, count } from "./ui.js";

const DOES = { looks: "It checks what lies there.", works: "It works on the next one.", rests: "The motors are warm. They rest a while, then it goes on by itself.", measures: "Something was moved. It is getting to know the table again." };

const tally = one => h("div.tally", {}, h("strong", {}, one.right), h("span", {}, "right"),
  h("p", {}, [`${one.wrong} not right`, `${one.unsure} not sure`, count(one.minutes, "minute")].join(" · ")));

/** While it runs. `stop` is the red button. */
export function working({ batch, question }, { act, stop, talk }) {
  return [headline(batch.ending ? "Stopping." : "It keeps going."), tally(batch),
    h("p.lead", { role: "status" }, batch.ending ? "It ends this one and does not begin another." : DOES[batch.doing] || ""),
    h("div.line", {}, stop(), !batch.ending && quiet("Stop after this one", () => act("batch/enough"))),
    question && [h("div.asks", {}, h("strong", {}, "It asks: "), h("span", {}, question)), talk("Your answer", "Say it")],
    h("p.small", {}, "Stop holds both arms where they are. In danger use the red button on the guard, never this one.")];
}

/** After it ended, until something else is tried. `leave` goes back to the usual page. */
export function ended({ batch }, { act, leave }) {
  const { state, say, asks, on, missing, right } = batch, go = again => () => act("batch", { on: again });
  if (state === "asks") return [headline("Is this right?"),
    h("div.shots", {}, asks.pictures.map(name => h("figure.photo", {}, h("img", { src: `try/${asks.id}/${name}`, alt: "What the robot saw after the last one" })))),
    h("div.line", {}, button("Yes, it is right", () => act("batch/answer", { right: true })), button("No", () => act("batch/answer", { right: false }), { kind: "plain" })),
    h("p.small", {}, `This is number ${batch.round}. The robot says it is done, and its check is not sure. ${right} right so far.`)];
  const well = state === "over", ready = "Start only when the guard is shut and nobody is near.";
  return [headline(well ? (right ? "All done." : "Nothing to do.") : "It stopped."), h("p.lead", {}, say), tally(batch),
    on && [button("Go on", go(true)), h("p.small", {}, `It goes on with this count. ${ready}`)],
    well && !missing && [button("Start the next batch", go(false)), h("p.small", {}, `Put new things out first. ${ready}`)],
    h("div.line", {}, on && !missing && quiet("Start a new batch", go(false)), quiet("Back", leave))];
}

/** On the usual page: the button once it is allowed, and before that what is still missing. */
export const offer = ({ batch, ready }, { act }) => batch.missing ? h("p.small", {}, batch.missing)
  : [button("Start a batch", () => act("batch", {}), { disabled: !ready }), h("p.small", {}, "It does one after the other and checks each, until nothing is left or something looks wrong.")];
