import assert from "node:assert/strict";
import {quality} from "../web/quality.js";
const miss = {answer:"not finished"};
assert.equal(quality([]),"");
assert.match(quality([miss]),/isolated miss/);
assert.match(quality([miss,miss,miss]),/Repeated misses/);
for (const answer of ["finished","can't tell","waiting","refused","not a job"]) {
  assert.equal(quality([{answer},miss,miss,miss]),"");
}
assert.equal(quality([{...miss,timing:"stopped"}]),"");
