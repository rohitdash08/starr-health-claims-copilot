import { test } from "node:test";
import assert from "node:assert/strict";
import { planBatch } from "../src/features/claim-intake/batchPlan.ts";
const item = { claim_id: "CASE-1", policy_number: "S1", files: ["bill.pdf"] };
const map = new Map([
  ["claims/CASE-1/bill.pdf", { size: 100, type: "application/pdf" }],
  ["gold_set_20.json", { size: 40 }],
]);
test("batch uses only listed evidence and preserves false", () => {
  const [row] = planBatch([{ ...item, network: false }], map, true);
  assert.equal(row.network, false);
  assert.equal(row.files.length, 1);
});
test("network default is an explicit officer choice", () =>
  assert.throws(() => planBatch([item], map)));
test("batch rejects duplicate IDs and missing documents", () => {
  assert.throws(() => planBatch([item, item], map, true));
  assert.throws(() => planBatch([item], new Map(), true));
});
test("batch rejects paths and reserved sample IDs", () => {
  for (const change of [
    { files: ["../bill.pdf"] },
    { claim_id: "sample-CLM001" },
  ])
    assert.throws(() => planBatch([{ ...item, ...change }], map, true));
});
