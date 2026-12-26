import test from "node:test";
import assert from "node:assert/strict";
import { lifecycle } from "../src/features/claim-review/lifecycle.ts";
import { rupees } from "../src/features/claims/domain.ts";
const base = { status: "ready", attempts: 1, assessment: {}, source: "manual" };
const phases = (data, state) =>
  Object.fromEntries(lifecycle(data, state).stages);
test("historical assessments do not imply OCR or verification events", () => {
  const result = phases(base);
  assert.equal(result.Extraction, "unavailable");
  assert.equal(result["Fraud checks"], "unavailable");
  assert.equal(result.Assessment, "completed");
  assert.equal(result.Received, "unavailable");
});
test("isolate failed attempts and retain previous recommendation during reassessment", () => {
  const data = {
    ...base,
    history: [{ revision: 2, attempts: 2, state: "processing" }],
    events: [
      { revision: 1, attempt: 2, stage: "Policy lookup" },
      { revision: 2, attempt: 1, stage: "Policy lookup" },
      { revision: 2, attempt: 2, stage: "OCR and extraction" },
    ],
  };
  assert.equal(phases(data).Extraction, "reassessing");
  assert.equal(phases(data)["Policy lookup"], "pending");
  data.history[0].state = "failed";
  assert.equal(phases(data).Extraction, "unavailable");
  assert.equal(phases(data).Assessment, "unavailable");
  assert.match(lifecycle(data).status, /previous result retained/);
});
test("settlement completion requires verified reconciliation", () => {
  const reviewed = { ...base, reviewed_at: "2026-01-01" };
  for (const [state, label] of [
    [undefined, "unavailable"],
    ["unconfirmed", "attention"],
    ["pending", "active"],
    ["matched", "completed"],
  ])
    assert.equal(phases(reviewed, state).Settlement, label);
});
test("Indian grouping, paise and unavailable totals", () => {
  assert.equal(rupees("12345678.90"), "₹1,23,45,678.90");
  assert.equal(rupees(0), "₹0.00");
  assert.equal(rupees(null), "Unavailable");
});

import { activity } from "../src/features/claim-review/activity.ts";
import { deductions } from "../src/features/claim-review/deductions.ts";
import { groupSources } from "../src/features/assistant/sources.ts";
test("timeline orders events, uses roles and only exposes approved fields", () => {
  const rows = activity({
    roster: { one: "Test Officer" },
    officer_roles: { one: "senior" },
    audit: [
      {
        actor: "assessment-worker",
        event: "refresh_failed",
        at: "2026-02-01",
        detail: {
          error: "HTTPStatusError",
          failure: "internal exception",
          token: "secret",
          attempt: 3,
        },
      },
      {
        actor: "one",
        event: "correction",
        at: "2026-01-01",
        detail: {
          reason: " ",
          revision: 0,
          prior_value: 0,
          change: { field: "age", value: false },
        },
      },
      {
        actor: "one",
        event: "review",
        at: "2026-03-01",
        detail: {
          before: null,
          after: { decision: "reject", payable_amount: 0, reason: null },
        },
      },
    ],
  });
  assert.equal(rows[0].person, "Test Officer");
  assert.equal(rows[0].role, "Senior officer");
  assert.deepEqual(Object.fromEntries(rows[0].rows), {
    Revision: "v0",
    Field: "Age",
    "Previous value": "0",
    "Requested value": "No",
  });
  assert.equal(rows[1].status, "Failed");
  assert.equal(rows[1].person, "Automated assessment");
  assert.match(rows[2].rows[0][1], /₹0.00/);
  assert.doesNotMatch(
    JSON.stringify(rows),
    /HTTPStatusError|secret|internal exception|assessment-worker/,
  );
});
test("room line rounding reconciles to the ledger without changing it", () => {
  const a = {
    result: { fields: { total_billed: 30000 } },
    reasons: [],
    ledger: [5714.28, 5714.29, 5714.29].map((payable) => ({
      clauses: ["4.2"],
      billed: 10000,
      pre_cap: 5714.28,
      payable,
    })),
  };
  a.ledger[2].pre_cap = 5714.29;
  const copy = structuredClone(a);
  const { room, adjustment } = deductions(a);
  assert.equal(room, 1285715);
  assert.equal(adjustment, -1);
  assert.equal(room + adjustment, 1285714);
  assert.deepEqual(a, copy);
  a.ledger[0].clauses.push("6.1");
  assert.equal(deductions(a).adjustment, 0);
});
test("group citations without dropping lines or conflicts", () => {
  const facts = ["A", "B", "C"].map((text, i) => ({
    text,
    source: "bill",
    ordinal: 0,
    page: i === 2 ? 2 : 1,
    line: i,
  }));
  const groups = groupSources(facts);
  assert.equal(groups.length, 2);
  assert.deepEqual(
    groups.flatMap(([, values]) => values),
    facts,
  );
});
test("a failed replay does not imply failed fraud checks", () => {
  const failed = {
    ...base,
    history: [{ state: "failed", revision: 1, attempts: 1 }],
    events: [
      {
        revision: 1,
        attempt: 1,
        stage: "Financial assessment and fraud verification",
      },
    ],
    audit: [
      {
        event: "refresh_failed",
        detail: { revision: 1, failure: "Policy version changed" },
      },
    ],
  };
  assert.equal(phases(failed)["Fraud checks"], "unavailable");
});
