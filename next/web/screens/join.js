import { h, put } from "../ui.js";
import { screen, call } from "../page.js";
import { joining } from "../join.js";

/** A program from Fullshift's Office begins here, until somebody has said which robot this computer belongs to. */
screen("join", {
  title: "Connect this computer",
  show(root, ctx) {
    let drawn = "";
    const update = ({ join }) => {
      const key = JSON.stringify(join); if (!join || key === drawn) return; drawn = key;
      const { words, side } = joining(join, what => call("join.press", { do: what }));
      put(root, h("div.stage", {}, h("div.words", {}, words), side));
    };
    update(ctx.state);
    return { update };
  },
});
