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
