import { test } from "node:test";
import assert from "node:assert/strict";
import { checkFiles, valid, stage, sources, paise } from "../src/domain.ts";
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

import { reviewTasks } from "../src/domain.ts";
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
