import { test } from "node:test";
import assert from "node:assert/strict";
import {
  amounts,
  mayReassess,
  maySelect,
  jobFromHash,
  principal,
  readable,
  outstanding,
  rupees,
} from "../src/features/claims/domain.ts";

const assessment = {
  result: {
    decision: "partial",
    fields: { total_billed: 125.18 },
    fraud_flags: [],
  },
  reasons: [],
  citations: [],
  ledger: [
    {
      billed: 100.05,
      pre_cap: 100.05,
      payable: 80.04,
      clauses: ["2.1", "6.1"],
    },
    { billed: 25.13, pre_cap: 0, payable: 0, clauses: ["5.1"] },
  ],
};
test("paise reconcile between exclusions and other deductions", () => {
  assert.deepEqual(amounts(assessment), {
    sum: 125.18,
    excluded: 25.13,
    other: 20.01,
    gap: 0,
  });
  assert.match(rupees(123456.7), /1,23,456\.70/);
});
test("discrepancies stay separate from policy deductions", () => {
  const a = {
    ...assessment,
    result: { ...assessment.result, fields: { total_billed: 126 } },
  };
  assert.equal(amounts(a).gap, -0.82);
  assert.equal(amounts({ ...a, reasons: ["policy_unavailable"] }).other, null);
  assert.equal(amounts({ ...a, ledger: [] }).excluded, null);
});
test("zero recommendation uses the actual policy evidence", () => {
  const rejection = {
    ...assessment,
    result: { ...assessment.result, decision: "reject" },
    ledger: [{ billed: 1, payable: 0, clauses: ["3.2"] }],
    citations: [{ clause: "3.2", quote: "Applicable waiting period" }],
  };
  assert.equal(principal(rejection), "§3.2 · Applicable waiting period");
  assert.doesNotMatch(
    principal({ ...rejection, citations: [] }),
    /waiting period/,
  );
});
test("query tasks retain independent issues and useful labels", () => {
  const checks = outstanding(
    ["total_mismatch"],
    ["verify_ocr_amount", "total_mismatch"],
  );
  assert.equal(checks.length, 2);
  assert.equal(readable(checks[1].code), "Verify extracted amount");
  assert.deepEqual(checks[1].fields, ["total_billed"]);
  assert.match(
    principal({
      ...assessment,
      result: {
        ...assessment.result,
        decision: "query",
        fraud_flags: ["total_mismatch"],
      },
    }),
    /Billing discrepancy/,
  );
});
test("public, reviewed and evaluation claims do not expose bulk actions", () => {
  const row = { source: "sample", status: "ready", operator: true };
  assert.equal(maySelect(row, true, true), false);
  assert.equal(maySelect(row, false, false), false);
  assert.equal(maySelect(row, false, true), true);
  assert.equal(maySelect({ ...row, reviewed_at: "today" }, false, true), false);
  assert.equal(
    maySelect({ ...row, source: "manual", status: "processing" }, false),
    false,
  );
  assert.equal(mayReassess(row, true), false);
  assert.equal(mayReassess({ ...row, source: "eval" }, false), false);
  assert.equal(
    mayReassess(
      { ...row, source: "manual", reviewed_at: "today", operator: false },
      false,
    ),
    false,
  );
});
test("direct claim routes accept only job UUIDs", () => {
  const job = "aed00beb-96d6-431c-b2c4-e99c08efacdd";
  for (const area of ["desk", "sample"])
    assert.equal(jobFromHash("#/" + area + "/" + job), job);
  assert.equal(jobFromHash("#/sample/queue"), "");
  assert.equal(jobFromHash("#/desk"), "");
});
