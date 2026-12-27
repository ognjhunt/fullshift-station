import {h, button, quiet, say} from "../ui.js";
import {call} from "../page.js";

const guide = {
  ur5e: ["UR5e · PolyScope 5", "https://www.universal-robots.com/manuals/EN/PDF/SW5_26/user-manual-UR5e-PDF_online/710-965-00_UR5e_User_Manual_en_Global.pdf"],
  ur10e: ["UR10e · PolyScope 5", "https://www.universal-robots.com/manuals/EN/PDF/SW5_26/user-manual-UR10e-PDF_online/711-039-00_UR10e_User_Manual_en_Global.pdf"],
  xarm6: ["xArm 6 · UFACTORY Studio", "https://www.ufactory.cc/wp-content/uploads/2025/05/UFACTORY_Studio_User_Manual_V2.6.0.pdf"]
};
export const names = Object.fromEntries(Object.entries(guide).map(([key, [name]]) => [key, name]));

export function setupGuide(kit) {
  const maker = guide[kit.driver];
  if (!maker) return null;
  return h("p.small", {},
    h("a", {href:maker[1], target:"_blank", rel:"noopener noreferrer"}, maker[0] + " guide"),
    kit.driver === "xarm6" ? " · Check the installed tool, payload and world offset in Studio. The reader needs xArm 6 type 6 rich reports." :
    " · Check the active tool, payload and work features in PolyScope. The reader needs the matching e-Series controller and RTDE outputs.",
    " A qualified installer checks the physical setup in the manufacturer's software. Connection alone cannot prove accuracy.");
}

export function trial(kit, input, localViews) {
  const plan = kit.workcell;
  if (!plan) return null;
  const data = kit.cell || {state:"offline"};
  const labels = {fixture:"work area", tool:"tool", program:"program", grams:"load", tcp:"tool tip"};
  const complete = localViews && kit.verified && !kit.missing.length && kit.views.every(v => kit.aligned.includes(v));
  const action = {
    offline: "No fresh report. Ask the integrator to connect the job software to this installation.",
    simulation: "Simulator connected. A real trial is still needed.",
    fault: "Job software reported a problem. Have the operator check it before continuing.",
    mismatch: "Different settings · " + (data.fields || []).map(k => labels[k]).join(", ") + ". Check the assigned version with the integrator.",
    commissioning: "Program matches. Check the first box in the unpaid test.",
    matched: "Settings match. Physical trial reviewed. Fullshift reviews the example photos separately.",
    trial: !complete ? "Finish the robot and camera checks first." : data.rejected ?
      "The last trial failed. Resolve the issue and have the operator run a new attempt." : data.attempt ?
      "Review the actual result. The program finishing does not prove the part was right." :
      data.phase === "running" ? "The job program is running. Wait for the result." :
      "Have the qualified operator run one supervised example in the approved job software. Station only observes."
  };
  const review = async passed => {
    await call("hardware.reviewTrial", {
      id:kit.id, session:data.session, attempt:data.attempt, by:input.value.trim(), passed
    });
    if (passed && !location.hash.replace(/^#\/?/, "")) say("Physical trial reviewed. No work was billed.");
  };
  return h("div.stack.tight", {},
    h("h2", {}, "Check the job at this site"),
    h("p", {}, h("strong", {}, plan.program), " · " + plan.fixture),
    complete && data.state !== "matched" && h("p.small", {}, plan.tool + " · " + plan.grams + " g · Tip X, Y, Z in mm · " + plan.tcp.join(", ")),
    complete && data.state !== "matched" && h("p.small", {}, "Compare the tool, mounting, orientation, pickup and drop locations with the plan. Station only compares reported settings."),
    h("strong", {role:"status"}, action[data.state]),
    !kit.active && complete && data.attempt && h("div.stack.tight", {},
      h("label", {}, "Who inspected trial " + data.attempt + "?", input),
      button("I verified the finished part and placement", () => review(true)),
      quiet("The trial failed", () => review(false))),
    h("p.small", {}, "The setup test is unpaid. Only verified finishes count toward the target."));
}
