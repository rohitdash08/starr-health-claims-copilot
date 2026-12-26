import { useRef, useState } from "react";
import { planBatch, type BatchItem } from "./batchPlan.ts";
import { type Api, encode } from "../../services/api";
export function Batch({ api, close }: { api: Api; close: () => void }) {
  const [files, pick] = useState<File[]>([]),
    [network, choose] = useState(""),
    [items, plan] = useState<BatchItem[]>([]),
    [count, done] = useState(0),
    [busy, wait] = useState(false),
    [message, notify] = useState(""),
    [errors, report] = useState<string[]>([]);
  const stop = useRef(false);
  function reset() {
    plan([]);
    done(0);
    notify("");
    report([]);
  }
  async function inspect() {
    wait(true);
    reset();
    try {
      const paths = new Map(
        files.map((f) => [
          f.webkitRelativePath.split("/").slice(1).join("/"),
          f,
        ]),
      );
      const index = paths.get("claims_index.json");
      if (!index || index.size > 1048576)
        throw Error(
          "Select the root containing claims_index.json (up to 1 MiB).",
        );
      plan(
        planBatch(
          JSON.parse(await index.text()),
          paths,
          network === "" ? undefined : network === "yes",
        ),
      );
    } catch (e) {
      notify(
        e instanceof SyntaxError
          ? "Invalid JSON in claims_index.json."
          : (e as Error).message,
      );
    } finally {
      wait(false);
    }
  }
  async function run() {
    wait(true);
    stop.current = false;
    try {
      for (let i = count; i < items.length && !stop.current; i++) {
        const item = items[i];
        notify("Submitting " + item.claim_id);
        try {
          await api("", {
            ...item,
            files: await Promise.all(item.files.map(encode)),
          });
        } catch (e) {
          report((prev) => [
            ...prev,
            item.claim_id + " · " + (e as Error).message,
          ]);
        }
        done(i + 1);
      }
      notify(
        stop.current
          ? "Paused after the current claim."
          : "Finished. Check the queue for analysis results.",
      );
    } finally {
      wait(false);
    }
  }
  return (
    <dialog
      aria-label="Import private dataset"
      className="batch"
      ref={(d) => {
        if (d && !d.open) d.showModal();
      }}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <header>
        <h2>Import a dataset</h2>
        <button className="ghost" disabled={busy} onClick={close}>
          Close
        </button>
      </header>
      <p>
        Officer access only. Use approved synthetic documents. Only indexed
        files are sent. Existing IDs are never overwritten.
      </p>
      <label>
        Folder containing claims_index.json and claims/
        <input
          type="file"
          multiple
          ref={(x) => x?.setAttribute("webkitdirectory", "")}
          disabled={busy || count > 0}
          onChange={(e) => {
            pick(Array.from(e.target.files ?? []));
            reset();
          }}
        />
      </label>
      <label>
        Hospital status when omitted
        <select
          value={network}
          disabled={busy || count > 0}
          onChange={(e) => {
            choose(e.target.value);
            reset();
          }}
        >
          <option value="">Require status per claim</option>
          <option value="yes">Network</option>
          <option value="no">Non-network</option>
        </select>
      </label>
      {!items.length ? (
        <button disabled={busy || !files.length} onClick={inspect}>
          Validate folder
        </button>
      ) : (
        <>
          <p>
            {items.length} claims ·{" "}
            {items.reduce((s, x) => s + x.files.length, 0)} documents ·{" "}
            {items.filter((x) => !x.network).length} non-network
          </p>
          <progress value={count} max={items.length} />
          <p>
            {count - errors.length} accepted · {errors.length} unsuccessful ·{" "}
            {items.length - count} remaining
          </p>
          {busy ? (
            <button onClick={() => (stop.current = true)}>
              Pause after this claim
            </button>
          ) : (
            count < items.length && (
              <button onClick={run}>
                {count ? "Resume" : "Import private claims"}
              </button>
            )
          )}
        </>
      )}
      <p role="status">{message}</p>
      {errors.map((x) => (
        <p key={x}>{x}</p>
      ))}
    </dialog>
  );
}
