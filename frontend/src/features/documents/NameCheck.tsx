import { useState } from "react";
import type { Api } from "../../services/api";
import type { Page } from "../claims/domain";

export function NameCheck({
  api,
  pages,
  job,
  view,
  officer,
  revision,
}: {
  api: Api;
  pages: Page[];
  job: string;
  view: (page: Page, line: number) => void;
  officer: boolean;
  revision?: string;
}) {
  const [member, setMember] = useState<{ name: string; age: string }>();
  const [unavailable, setUnavailable] = useState(false);
  async function compare() {
    wait("member");
    setUnavailable(false);
    try {
      setMember(
        await api<{ name: string; age: string }>("/" + job + "/member", {}),
      );
    } catch {
      setUnavailable(true);
    } finally {
      wait("");
    }
  }
  const [reads, set] = useState<Record<string, string>>({});
  const [busy, wait] = useState("");
  async function reread(key: string) {
    wait(key);
    try {
      const reply = await api<{ transcription: string }>(
        `/${job}/name-read/${key}` +
          (revision ? "?revision=" + encodeURIComponent(revision) : ""),
        {},
      );
      set((old) => ({ ...old, [key]: reply.transcription }));
    } catch {
      set((old) => ({ ...old, [key]: "Unavailable. Check the source image." }));
    } finally {
      wait("");
    }
  }
  return (
    <section>
      <h3>Compare patient names</h3>
      <p>
        Compare the originals with the member record. OCR confidence is the
        lowest word score on the line. It cannot establish identity.
      </p>
      {officer && !member && (
        <button className="ghost" disabled={!!busy} onClick={compare}>
          {busy === "member"
            ? "Checking policy record…"
            : "Compare with current policy member"}
        </button>
      )}
      {member && (
        <div className="interpretation" role="status">
          <b>Current policy member</b>
          <p>
            {member.name}
            {member.age && " · Age on record: " + member.age}
          </p>
          Check age at admission separately. This lookup does not change the
          recommendation.
        </div>
      )}
      {unavailable && (
        <p role="alert">
          Member record unavailable. Retry or verify against the original
          documents.
        </p>
      )}
      {pages.flatMap((p) =>
        p.fields
          .filter((f) => f.field === "patient_name")
          .map((f) => {
            const key = `${p.ordinal}/${p.page}/${f.line}`;
            const score = p.lines[f.line]?.confidence;
            return (
              <article key={key}>
                <button className="inspect" onClick={() => view(p, f.line)}>
                  {p.kind} · File {p.ordinal + 1}, page {p.page} ·{" "}
                  {String(f.value)} ·{" "}
                  {score >= 0 ? Math.round(score) + "% OCR" : "No score"}
                </button>
                {officer && ["bill", "id", "discharge"].includes(p.kind) && (
                  <button
                    className="ghost"
                    disabled={!!busy}
                    onClick={() => void reread(key)}
                  >
                    {busy === key ? "Reading…" : "Local vision reread"}
                  </button>
                )}
                {reads[key] && (
                  <p role="status">
                    Second reading · {reads[key]} · Verify visually
                  </p>
                )}
              </article>
            );
          }),
      )}
    </section>
  );
}
