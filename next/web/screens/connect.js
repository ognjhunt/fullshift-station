import { h, put, headline, button, quiet, field } from "../ui.js";
import { screen, call, go } from "../page.js";
import { beside } from "../runs.js";

/** The code from Fullshift, and then what Fullshift makes of the example photos. */
screen("connect", {
  title: "Fullshift",
  show(root, ctx) {
    let drawn = "";
    const update = state => {
      const { connected, away, page, setup } = state.fullshift, code = !connected || ctx.rest === "again";
      const key = code ? (state.fullshift.installing ? "visit" : "code") : JSON.stringify([away, setup]); if (key === drawn) return; drawn = key;
      if (code && state.fullshift.installing && ctx.rest !== "again") {
        return void put(root, h("div.words", {}, headline("Waiting for Fullshift."),
          h("p.lead", {}, "Station will connect automatically when Fullshift accepts this installation. Leave this window open."),
          quiet("Use a pairing code instead", () => go("connect/again"))));
      }
      if (code) {
        const box = field("The code", { autocomplete: "off", spellcheck: "false", maxlength: "24" });
        return void put(root, h("div.words", {}, headline("Connect it to Fullshift."), h("p.lead", {}, "Get a code from Fullshift and type it here. It works for 10 minutes."),
          !state.fullshift.onsite && h("a", { href: page, target: "_blank", rel: "noopener" }, "Open Fullshift"),
          h("form.stack", { onsubmit: event => { event.preventDefault(); event.target.querySelector(".button").click(); } }, box, h("div.line", {}, button("Connect", async () => { await call("fullshift.connect", { code: box.input.value }); await ctx.refresh(); go(""); })))));
      }
      const failed = setup.ready === false, photos = [...(setup.practice || []).filter(one => one.when === "after").map(one => ({ ...one, when: "finished" })), ...(setup.mistake || []).filter(one => one.when === "after").map(one => ({ ...one, when: "mistake" }))];
      put(root, h("div.stage", {}, h("div.words", {},
        failed ? [headline("These photos do not show it."), h("p.lead", {}, setup.because), button("Take the photos again", () => call("setup.again")),
          h("div.line", {}, !state.fullshift.managed && quiet("Change the words", () => go("job/edit")), quiet("Change the cameras", () => go("cameras")))]
          : state.fullshift.scheduled ? [headline("Review the examples in Fullshift."), h("p.lead", {}, away ? "Station will retry when Fullshift is available." : "Monitoring waits for Fullshift to accept these photos."),
            !state.fullshift.onsite && h("a", { href: page, target: "_blank", rel: "noopener" }, "Open job")]
          : [headline("Fullshift is trying your photos."), h("p.lead", {}, "It looks at them a few times without knowing which one is finished. Only when it is right every time does it count jobs here."),
            h("p.muted", {}, away ? "Fullshift does not answer. Station keeps trying." : setup.because || "This takes about a minute.")]), h("div.pictures", {}, beside(photos, ["finished", "mistake"]))));
    };
    update(ctx.state);
    return { update };
  },
});
