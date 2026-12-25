import { useState } from "react";
import type { Api } from "./api";
import type { Page } from "./domain";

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
      {pages
        .filter((p) => ["bill", "id", "discharge"].includes(p.kind))
        .flatMap((p) =>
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
                  {officer && (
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
