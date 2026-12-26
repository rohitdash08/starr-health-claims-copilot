import { test } from "node:test";
import assert from "node:assert/strict";
import {
  checkFiles,
  reviewSummary,
  invoiceChecks,
  valid,
  stage,
  sources,
  paise,
} from "../src/features/claims/domain.ts";
test("review supersedes recommendation", () =>
  assert.equal(stage({ reviewed_at: "today", status: "ready" }), "Reviewed"));
test("money calculation preserves paise", () =>
  assert.equal(paise(0.1) + paise(0.2), 30));
test("no guessed evidence", () =>
  assert.equal(
    sources(
      [{ fields: [{ field: "total_billed", value: 8 }] }],
      "total_billed",
      9,
    )[0].match,
    false,
  ));
test("upload limits", () => {
  checkFiles([new File(["abc"], "a.pdf", { type: "application/pdf" })]);
  for (const files of [
    [],
    [new File(["a"], "x")],
    Array(65).fill({}),
    [{ type: "image/png", size: 21000000 }],
    Array(5).fill({ type: "image/png", size: 20000000 }),
  ])
    assert.throws(() => checkFiles(files));
});
for (const [decision, payable_amount, expected, reason = "checked"] of [
  ["query", 0, true],
  ["reject", 1, false],
  ["approve", 100, true],
  ["approve", 50, false],
  ["partial", 100, false],
  ["partial", 50.25, true],
  ["partial", 1.222, false],
  ["query", 0, false, "  "],
  ["reject", 0, true],
])
  test(decision + " " + payable_amount + " " + expected, () =>
    assert.equal(valid({ decision, payable_amount, reason }, 100), expected),
  );

import { reviewTasks } from "../src/features/claims/domain.ts";
test("conflicting amount opens the exact file, page and line", () => {
  const p = {
    ordinal: 3,
    page: 2,
    amount_review: { line: 0, original: "4900", candidate: "4000" },
  };
  const [task] = reviewTasks([{ ordinal: 0 }, p]);
  assert.equal(task.page, p);
  assert.equal(task.line, 0);
  assert.equal(task.label, "File 4 · p. 2");
  assert.notEqual(task.original, task.candidate);
});
test("no provisional banner for ordinary bills", () =>
  assert.deepEqual(reviewTasks([{}]), []));

test("older claims do not display invented checks", () =>
  assert.deepEqual(reviewSummary({}), []));
test("review distinguishes withheld explanations from approvals", () => {
  const result = reviewSummary({
    workflow: { outcome: "review", corrections: 1 },
    reasoning: { state: "citation_mismatch" },
  });
  assert.match(result[0], /Resolve/);
  assert.match(result[1], /Original evidence retained/);
  assert.match(result[2], /withheld/);
});

test("duplicate review links only valid invoice source lines", () => {
  const page = {
    ordinal: 0,
    page: 1,
    kind: "bill",
    lines: [{}],
    invoices: [{ line: 0 }, { line: 99 }],
  };
  assert.equal(invoiceChecks([page], []).length, 0);
  const links = invoiceChecks([page], ["verify_invoice_collision"]);
  assert.equal(links.length, 1);
  assert.equal(links[0].line, 0);
  assert.equal(links[0].page, page);
});

import { coreAction } from "../src/features/claims/domain.ts";
test("core actions require ownership and a recoverable state", () => {
  for (const state of ["not_sent", "unconfirmed", "attention"]) {
    assert.ok(coreAction(state, true));
    assert.equal(coreAction(state, false), null);
  }
  for (const state of ["pending", "matched", "unknown", ""])
    assert.equal(coreAction(state, true), null);
});
test("approve exactly eligible amount when excluded lines exist", () => {
  const approve = {
    decision: "approve",
    reason: "Clause 5.1",
    payable_amount: 90,
  };
  assert.equal(valid(approve, 100, 90), true);
  assert.equal(valid({ ...approve, payable_amount: 100 }, 100, 90), false);
  assert.equal(valid(approve, 100), false);
});

import { outstanding } from "../src/features/claims/domain.ts";
test("independent identity and financial checks retain source fields", () => {
  const checks = outstanding(
    ["total_mismatch"],
    ["verify_spelling", "total_mismatch", "unclassified_item"],
  );
  assert.deepEqual(
    checks.map((c) => c.fields),
    [["total_billed"], ["patient_name"], ["total_billed"]],
  );
  assert.match(checks[2].action, /charge/);
});
