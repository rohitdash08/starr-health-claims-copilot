// Standalone smoke test against the built portal and an isolated fixture API.
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";
let transfers = 0,
  submitted = 0,
  reads = 0,
  retried = 0,
  signedIn = false;
const job = crypto.randomUUID();
const rows = Array.from({ length: 12 }, (_, i) => ({
  job: i ? crypto.randomUUID() : job,
  source: "manual",
  claim_id: "Synthetic-" + i,
  patient: "Example Patient",
  decision: "approve",
  payable: "987.65",
  billed: "987.65",
  seconds: 12,
  status: "ready",
  created_at: new Date().toISOString(),
}));
const server = createServer(async (req, res) => {
  const path = new URL(req.url, "http://localhost").pathname;
  function json(body) {
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify(body));
  }
  if (path === "/desk/session")
    return json({ user: signedIn ? "officer1" : null });
  if (path === "/desk/capabilities") return json({ samples: true });
  if (path === "/desk/queue")
    return json({
      rows,
      billed_total: "12345678.90",
      payable_total: "9876543.21",
      counts: [12, 12, 0, 0, 0],
      distribution: { approve: 12, partial: 0, query: 0, reject: 0 },
    });
  if (path === "/desk" && req.method === "POST") {
    let body = "";
    for await (const data of req) body += data;
    assert.equal(req.headers["x-claimiq"], "desk");
    assert.equal(JSON.parse(body).files.length, 2);
    submitted++;
    res.statusCode = 202;
    return json({ job });
  }
  if (path === "/desk/" + job + "/retry") {
    retried++;
    return json({ job });
  }
  if (path === "/desk/" + job + "/assignment") {
    let body = "";
    for await (const data of req) body += data;
    assert.deepEqual(JSON.parse(body), {
      action: "reassign",
      target: "officer1",
      reason: "Cover leave",
      ownership: 3,
      revision: 0,
    });
    transfers++;
    await sleep(100);
    if (transfers === 1) res.statusCode = 409;
    return json({});
  }
  if (path === "/desk/" + job + "/assist")
    return json({
      summary: "Synthetic finding",
      mode: "fallback",
      diagnostic: "saturated",
      evidence: [
        {
          source: "bill",
          text: "patient name: Example Patient",
          ordinal: 0,
          page: 1,
          line: 0,
        },
        {
          source: "bill · OCR",
          text: "Example Patient",
          ordinal: 0,
          page: 1,
          line: 0,
        },
      ],
    });
  if (path === "/desk/" + rows[1].job)
    return json({
      ...rows[1],
      audit: [],
      history: [],
      assessment: {
        result: {
          fields: { patient_name: "Second patient" },
          decision: "approve",
          payable_amount: 1,
          fraud_flags: [],
        },
        documents: { pages: [] },
        ledger: [],
        citations: [],
        reasons: [],
      },
    });
  if (path === "/desk/" + job) {
    const base = {
      ...rows[0],
      ...(signedIn
        ? {
            senior: true,
            assigned_to: transfers >= 2 ? "officer1" : "officer2",
            ownership: transfers >= 2 ? 4 : 3,
            roster: { officer1: "Officer One", officer2: "Officer Two" },
          }
        : {}),
      audit: [],
      history: [],
      can_submit: false,
    };
    if (submitted && ++reads === 1)
      return json({
        ...base,
        status: "processing",
        processing_stage: "queued",
        assessment: null,
      });
    if (submitted && !retried)
      return json({ ...base, status: "failed", assessment: null });
    return json({
      ...base,
      assessment: {
        result: {
          fields: { patient_name: "Example Patient", total_billed: 987.65 },
          decision: "approve",
          payable_amount: 987.65,
          fraud_flags: [],
        },
        ledger: [],
        citations: [],
        reasons: [],
        documents: {
          pages: [
            {
              ordinal: 0,
              page: 1,
              kind: "bill",
              fields: [
                { field: "patient_name", line: 0, value: "Example Patient" },
              ],
              lines: [
                {
                  text: "Example Patient",
                  confidence: 95,
                  box: [0, 0, 1, 0.2],
                },
              ],
            },
          ],
        },
      },
    });
  }
  if (path === "/desk/" + job + "/0/1") {
    res.setHeader("Content-Type", "image/svg+xml");
    return res.end(
      '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="600"/>',
    );
  }
  if (path === "/" || /^\/assets\/[\w.-]+$/.test(path)) {
    res.setHeader(
      "Content-Type",
      path === "/"
        ? "text/html"
        : path.endsWith("js")
          ? "text/javascript"
          : path.endsWith("css")
            ? "text/css"
            : "font/woff2",
    );
    return res.end(
      readFileSync("dist" + (path === "/" ? "/index.html" : path)),
    );
  }
  res.writeHead(404).end();
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = "http://127.0.0.1:" + server.address().port;
const profile = mkdtempSync(join(tmpdir(), "claimiq-test-"));
const proc = spawn(
  process.env.CHROME_PATH ||
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
  [
    "--headless=new",
    "--no-first-run",
    "--disable-background-networking",
    "--remote-debugging-port=0",
    "--user-data-dir=" + profile,
    "about:blank",
  ],
  { windowsHide: true, stdio: "ignore" },
);
let ws;
try {
  async function until(fn) {
    for (let i = 0; i < 80; i++) {
      if (await fn()) return;
      await sleep(100);
    }
    throw Error("Timeout: " + fn);
  }
  let port;
  await until(() => {
    try {
      port = Number(
        readFileSync(join(profile, "DevToolsActivePort"), "utf8").split(
          "\n",
        )[0],
      );
      return port;
    } catch {
      return false;
    }
  });
  const pages = await (
    await fetch("http://127.0.0.1:" + port + "/json/list")
  ).json();
  ws = new WebSocket(pages.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0;
  const waiting = new Map();
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    waiting.get(m.id)?.(m.result);
    waiting.delete(m.id);
  };
  function send(method, params = {}) {
    return new Promise((r) => {
      waiting.set(++id, r);
      ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async function run(expression) {
    const x = await send("Runtime.evaluate", {
      expression,
      returnByValue: true,
    });
    if (x.exceptionDetails) throw Error(expression);
    return x.result.value;
  }
  const see = (selector) =>
    until(() =>
      run("!!document.querySelector(" + JSON.stringify(selector) + ")"),
    );
  async function dimensions(selector) {
    await see(selector);
    for (const width of [1920, 1440, 1366, 1024, 390]) {
      await send("Emulation.setDeviceMetricsOverride", {
        width,
        height: 768,
        mobile: false,
        deviceScaleFactor: 1,
      });
      await sleep(100);
      const metrics = await run(
        `[document.documentElement.scrollWidth,Array.from(document.querySelectorAll('.queue tbody tr')).filter(r=>r.getBoundingClientRect().bottom<=Math.min(768,document.querySelector('.grid-scroll').getBoundingClientRect().bottom)).length]`,
      );
      console.log(selector, width, metrics);
      assert.ok(metrics[0] <= width);
      assert.ok(
        await run(
          "Array.from(document.querySelectorAll('.money-grid strong,.totals b')).every(el=>getComputedStyle(el).whiteSpace==='nowrap')",
        ),
      );
      if (width === 1366 && selector === ".queue") assert.ok(metrics[1] >= 6);
    }
  }
  await send("Page.navigate", { url: base + "/" });
  await dimensions(".landing");
  await run("document.querySelector('.hero a').click()");
  await dimensions(".overview");
  await run("document.querySelector('button[title=\"Claims queue\"]').click()");
  await dimensions(".queue");
  assert.equal(
    await run(
      "!!document.querySelector('.queue input')||document.body.innerText.includes('New claim')",
    ),
    false,
  );
  await run("document.querySelector('.queue button').click()");
  await dimensions(".extracted");
  assert.equal(
    await run(
      "document.querySelector('.detail-tabs').innerText.includes('Decision')",
    ),
    false,
  );
  await see(".viewer-tools");
  await run(
    "document.querySelector('.patient-header button').focus();document.querySelector('.patient-header button').click()",
  );
  await see(".claim-help textarea");
  assert.ok(await run("!document.querySelector('dialog[open]')"));
  await run("document.querySelector('.help-quick button').click()");
  await see(".exchange details");
  await run(
    "document.querySelector('.exchange summary').click();document.querySelector('.citation button').click()",
  );
  await see(".paper .mark");
  const tab = (label) =>
    run(
      "Array.from(document.querySelectorAll('.detail-tabs button')).find(b=>b.textContent===" +
        JSON.stringify(label) +
        ").click()",
    );
  await tab("History");
  await see("[hidden] .claim-help");
  await tab("Assistant");
  await until(() =>
    run(
      "document.querySelector('.chat-log').innerText.includes('Synthetic finding')",
    ),
  );
  await dimensions(".claim-help");
  await run("location.hash='/sample/" + rows[1].job + "'");
  await until(() =>
    run(
      "document.querySelector('.patient-header h1')?.innerText==='Second patient'",
    ),
  );
  await tab("Assistant");
  await see(".claim-help textarea");
  assert.equal(await run("!!document.querySelector('.exchange')"), false);
  signedIn = true;
  await run("location.hash='/desk/queue'");
  await see(".desk-title button:not(.ghost)");
  await run("document.querySelector('.desk-title button:last-child').click()");
  await see(".intake form");
  await run(
    `document.querySelectorAll('.intake input').forEach((x,i)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(x,'Test-'+i);x.dispatchEvent(new Event('input',{bubbles:true}))});let s=document.querySelector('.intake select');s.value='no';s.dispatchEvent(new Event('change',{bubbles:true}))`,
  );
  const next = () =>
    run("document.querySelector('.intake form').requestSubmit()");
  await next();
  await see(".drop input");
  await run(
    `let dt=new DataTransfer();for(let i=0;i<2;i++)dt.items.add(new File(['%PDF-1.4 '+i],'sample'+i+'.pdf',{type:'application/pdf'}));let f=document.querySelector('.drop input');f.files=dt.files;f.dispatchEvent(new Event('change',{bubbles:true}))`,
  );
  await see(".file-list li:nth-child(2)");
  await next();
  await see(".intake dl");
  await run(
    "document.querySelectorAll('.intake form').forEach(f=>{f.requestSubmit();f.requestSubmit()})",
  );
  await until(() =>
    run("document.body.innerText.includes('Queued for assessment')"),
  );
  await send("Page.reload");
  await until(() =>
    run("document.body.innerText.includes('Retry processing')"),
  );
  await run("document.querySelector('section[role=status] button').click()");
  await see(".extracted");
  assert.equal(retried, 1);
  assert.equal(submitted, 1);
  await see(".detail-tabs");
  assert.ok(
    await run(
      "document.querySelector('.detail-tabs').innerText.includes('Decision')",
    ),
  );
  await see(".manage-review form");
  const startTransfer = () =>
    run(`(()=>{const panel=document.querySelector('.manage-review');panel.open=true;
 const form=panel.querySelector('form');form.elements.target.value='officer1';form.elements.reason.value='Cover leave';
 form.querySelector('button').focus();form.requestSubmit()})();`);
  await startTransfer();
  await see(".action-dialog[open]");
  assert.ok(await run("document.activeElement.textContent==='Cancel'"));
  assert.ok(
    await run(
      "['Example Patient','Synthetic-0','Officer Two','Officer One','Cover leave'].every(x=>document.querySelector('.action-dialog').innerText.includes(x))",
    ),
  );
  const approve = () =>
    run(
      "document.querySelector('.action-dialog footer button:last-child').click()",
    );
  await run(
    "(()=>{const button=document.querySelector('.action-dialog footer button:last-child');button.click();button.click()})()",
  );
  await until(() =>
    run(
      "document.querySelector('.action-dialog').innerText.includes('Refresh claim')",
    ),
  );
  assert.equal(transfers, 1);
  await approve();
  await until(() => run("!document.querySelector('.action-dialog')"));
  await startTransfer();
  await see(".action-dialog[open]");
  await approve();
  await see(".saved-notice");
  assert.equal(transfers, 2);
  console.log(
    "Synthetic upload, refresh, viewer and officer smoke checks passed",
  );
} finally {
  ws?.close();
  proc.kill();
  server.closeAllConnections();
  server.close();
}
