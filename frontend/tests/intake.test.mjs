import { test } from "node:test";
import assert from "node:assert/strict";
import {
  addFiles,
  submission,
  validate,
  processingLabel,
} from "../src/features/claim-intake/submission.ts";
import { connect } from "../src/services/api.ts";
import { defaults, query } from "../src/features/claims/queue.ts";
import { jobFromHash } from "../src/features/claims/domain.ts";
const info = {
  claim: crypto.randomUUID(),
  policy: " Test-policy ",
  network: "no",
};
const pdf = new File(["%PDF-1.4"], "scan.pdf", { type: "application/pdf" });
const photo = new File([new Uint8Array([255, 216, 255])], "photo.jpg", {
  type: "image/jpeg",
});
test("unseen claim preserves ordered single and multiple document payloads", async () => {
  for (const list of [[photo], [pdf, photo]]) {
    const docs = await addFiles([], list);
    const body = await submission(info, docs, async (f) => f.name);
    assert.deepEqual(body, {
      claim_id: info.claim,
      policy_number: "Test-policy",
      network: false,
      files: list.map((f) => f.name),
    });
  }
});
test("unknown hospital status stays distinct from non-network", async () => {
  const docs = await addFiles([], [pdf]);
  const body = await submission(
    { ...info, network: "unknown" },
    docs,
    async (f) => f.name,
  );
  assert.equal(body.network, null);
});
test("invalid policy, network, duplicate, disguised, unsupported and absent files", async () => {
  for (const bad of [{ network: "" }, { policy: " " }, { claim: "" }])
    assert.throws(() => validate({ ...info, ...bad }));
  await assert.rejects(
    addFiles([], [pdf, new File([pdf], "other.pdf", { type: pdf.type })]),
    /Duplicate/,
  );
  await assert.rejects(
    addFiles([], [new File(["text"], "bad.pdf", { type: pdf.type })]),
    /contents/,
  );
  await assert.rejects(addFiles([], [new File(["text"], "a.txt")]));
  await assert.rejects(submission(info, []));
});
test("expired officer session and duplicate response do not trigger automatic resubmission", async (t) => {
  let expired = 0;
  const api = connect("", "", () => expired++);
  const mock = t.mock.method(
    globalThis,
    "fetch",
    async () => new Response("", { status: 401 }),
  );
  await assert.rejects(api("", info), /expired/);
  assert.equal(expired, 1);
  mock.mock.mockImplementation(async () => new Response("", { status: 409 }));
  await assert.rejects(api("", info), /already exists/);
  assert.equal(mock.mock.callCount(), 2);
});
test("sample requests omit officer cookies, filters and refresh links are stable", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () =>
    Response.json({ rows: [] }),
  );
  await connect("sample-viewer", "", () => {})(query(defaults(true)));
  assert.equal(fetch.mock.calls[0].arguments[1].credentials, "omit");
  assert.match(fetch.mock.calls[0].arguments[0], /source=sample/);
  assert.equal(jobFromHash("#/desk/" + info.claim), info.claim);
  assert.equal(
    processingLabel("processing", "queued"),
    "Queued for assessment",
  );
  assert.equal(processingLabel("failed"), "Processing failed");
  assert.equal(processingLabel("ready"), "Ready for officer review");
});

test("M7 review explains unknown network and preserves non-network rates", async () => {
  const { principal, outstanding } =
    await import("../src/features/claims/domain.ts");
  const { deductions } =
    await import("../src/features/claim-review/deductions.ts");
  assert.match(
    outstanding([], ["verify_hospital_network"])[0].action,
    /reassessment/,
  );
  const assessment = {
    result: {
      decision: "partial",
      fraud_flags: [],
      fields: { total_billed: 50000 },
      payable_amount: 42500,
    },
    reasons: [],
    citations: [],
    policy_rules: { network_rate: 15, deduction: 7500, applied_rate: 15 },
    ledger: [
      { billed: 50000, pre_cap: 50000, payable: 42500, clauses: ["2.1"] },
    ],
  };
  assert.match(principal(assessment), /Non-network/);
  assert.deepEqual(deductions(assessment).labels, ["Co-pay"]);
});
