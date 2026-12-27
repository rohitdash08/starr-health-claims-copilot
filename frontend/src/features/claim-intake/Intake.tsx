import { useEffect, useState, useRef } from "react";
import { UploadCloud, Trash2, FileText } from "lucide-react";
import { Modal, IconButton, Alert } from "../../components/ui";
import type { Api } from "../../services/api";
import {
  validate,
  addFiles,
  submission,
  type DocumentFile,
  type Information,
} from "./submission";

function Preview({ file }: { file: File }) {
  const [url, set] = useState("");
  useEffect(() => {
    const src = URL.createObjectURL(file);
    set(src);
    return () => URL.revokeObjectURL(src);
  }, [file]);
  return (
    <a
      href={url || undefined}
      target="_blank"
      rel="noreferrer"
      title="Preview document in new tab"
    >
      {file.type === "application/pdf" ? (
        <FileText />
      ) : (
        <img alt="" src={url || undefined} />
      )}
      <span>
        {file.name}
        <small>
          {(file.size / 1024).toLocaleString("en-IN", {
            maximumFractionDigits: 1,
          })}{" "}
          KiB · Preview
        </small>
      </span>
    </a>
  );
}
export default function Intake({
  api,
  close,
  accepted,
}: {
  api: Api;
  close: () => void;
  accepted: (id: string) => void;
}) {
  const [step, setStep] = useState(0),
    [info, set] = useState<Information>({ claim: "", policy: "", network: "" }),
    [docs, select] = useState<DocumentFile[]>([]),
    [error, report] = useState(""),
    [busy, wait] = useState(false),
    [sent, progress] = useState<number>();
  const lock = useRef(false);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    title.current?.focus();
  }, [step]);
  async function perform(task: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    wait(true);
    report("");
    try {
      await task();
    } catch (e) {
      report(
        e instanceof Error
          ? e.message
          : "Unable to submit. Check your connection.",
      );
    } finally {
      wait(false);
      lock.current = false;
      progress(undefined);
    }
  }
  function add(items: FileList | null) {
    const files = Array.from(items ?? []);
    void perform(async () => select(await addFiles(docs, files)));
  }
  const names = [
    "Claim information",
    "Supporting documents",
    "Review and submit",
    "Processing",
  ];
  function next() {
    void perform(async () => {
      validate(info);
      if (step === 0) {
        setStep(1);
        return;
      }
      if (!docs.length) throw Error("Select at least one supporting document.");
      if (step === 1) {
        setStep(2);
        return;
      }
      progress(0);
      const body = await submission(info, docs);
      const { job } = await api<{ job: string }>("", body, false, {
        progress: (n, total) => progress(Math.floor((100 * n) / total)),
      });
      accepted(job);
    });
  }
  return (
    <Modal title="New claim" close={close} busy={busy}>
      <ol className="steps">
        {names.map((name, n) => (
          <li key={name} aria-current={step === n ? "step" : undefined}>
            {n + 1}. {name}
          </li>
        ))}
      </ol>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          next();
        }}
      >
        <h2 ref={title} tabIndex={-1}>
          {names[step]}
        </h2>
        {step === 0 ? (
          <>
            <label>
              Claim ID
              <input
                required
                maxLength={128}
                autoComplete="off"
                value={info.claim}
                onChange={(e) => set({ ...info, claim: e.target.value })}
              />
            </label>
            <label>
              Policy number
              <input
                required
                maxLength={128}
                autoComplete="off"
                value={info.policy}
                onChange={(e) => set({ ...info, policy: e.target.value })}
              />
            </label>
            <label>
              Hospital network status
              <select
                required
                value={info.network}
                onChange={(e) =>
                  set({
                    ...info,
                    network: e.target.value as Information["network"],
                  })
                }
              >
                <option value="">Select status</option>
                <option value="yes">Network hospital</option>
                <option value="no">Non-network hospital</option>
                <option value="unknown">Unknown (verify during review)</option>
              </select>
            </label>
          </>
        ) : null}
        {step === 1 && (
          <>
            <label
              className="drop"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                add(e.dataTransfer.files);
              }}
            >
              <UploadCloud /> Drop documents here or choose files
              <input
                type="file"
                multiple
                accept=".pdf,.jpg,.jpeg,.png"
                disabled={busy}
                onChange={(e) => {
                  add(e.target.files);
                  e.target.value = "";
                }}
              />
            </label>
            <p>
              PDF, PNG or JPEG scans and photographs. Up to 64 files, 20 MiB
              each, 80 MiB and 100 pages in total. Pages are classified
              automatically.
            </p>
          </>
        )}
        {step === 2 && (
          <>
            <dl className="info">
              <dt>Claim ID</dt>
              <dd>{info.claim}</dd>
              <dt>Policy</dt>
              <dd>{info.policy}</dd>
              <dt>Hospital</dt>
              <dd>{info.network === "yes" ? "Network" : "Non-network"}</dd>
            </dl>
            <p>
              Check the policy number and include the itemised bill and
              discharge summary where applicable. Submitting starts assessment
              only.
            </p>
          </>
        )}
        {step > 0 && (
          <>
            <b>
              {docs.length} documents ·{" "}
              {(docs.reduce((n, d) => n + d.file.size, 0) / 1048576).toFixed(2)}{" "}
              MiB
            </b>
            <ul className="file-list">
              {docs.map(({ file, digest }) => (
                <li key={digest}>
                  <Preview file={file} />
                  {step === 1 && (
                    <IconButton
                      label={"Remove " + file.name}
                      disabled={busy}
                      onClick={() =>
                        select(docs.filter((d) => d.digest !== digest))
                      }
                    >
                      <Trash2 />
                    </IconButton>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
        {error && <Alert>{error}</Alert>}
        {sent != null && (
          <div role="status">
            <progress max={100} value={sent} />{" "}
            {sent === 100
              ? "Confirming document receipt…"
              : "Uploading " + sent + "%"}
          </div>
        )}
        <div className="actions">
          {step > 0 && (
            <button
              type="button"
              className="ghost"
              disabled={busy}
              onClick={() => {
                report("");
                setStep(step - 1);
              }}
            >
              Back
            </button>
          )}
          <button disabled={busy}>
            {busy ? "Working…" : step === 2 ? "Submit claim" : "Continue"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
