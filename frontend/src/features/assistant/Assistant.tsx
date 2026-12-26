import { useRef, useEffect, useState } from "react";
import {
  MessageSquareText,
  Expand,
  Shrink,
  Send,
  ScanLine,
} from "lucide-react";
import type { Api } from "../../services/api";
import type { Page } from "../claims/domain";
import "./assistant.css";

import { groupSources, type Fact } from "./sources";
type Answer = {
  summary: string;
  retry_after?: number;
  diagnostic?: string;
  semantic?: boolean;
  evidence: Fact[];
  mode: "local" | "fallback" | "evidence";
};
type Turn = { question: string; answer: Answer };

export function Assistant({
  open,
  expanded,
  toggle,
  suggestions,
  officer,
  revision,
  policy,
  claim,
  api,
  job,
  pages,
  view,
}: {
  open: boolean;
  expanded: boolean;
  toggle: () => void;
  suggestions: string[];
  officer: string;
  revision: number;
  policy: (clause: string) => void;
  claim: string;
  api: Api;
  job: string;
  pages: Page[];
  view: (page: Page, line: number) => void;
}) {
  const [prompt, edit] = useState(""),
    [conversation, update] = useState<Turn[]>([]),
    [asking, pending] = useState(""),
    [error, fail] = useState("");
  const controller = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null),
    log = useRef<HTMLDivElement>(null);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (open) input.current?.focus({ preventScroll: true });
  }, [open]);
  useEffect(() => {
    const el = log.current;
    if (el && open) el.scrollTop = el.scrollHeight;
  }, [conversation, asking, open]);
  async function ask(question: string) {
    if (!question.trim() || asking || controller.current) return;
    const c = new AbortController();
    controller.current = c;
    edit(question);
    pending(question.trim());
    fail("");
    try {
      const answer = await api<Answer>(
        "/" + job + "/assist",
        {
          question: question.trim(),
          officer,
          revision,
        },
        false,
        { signal: AbortSignal.any([c.signal, AbortSignal.timeout(110000)]) },
      );
      if (c.signal.aborted) return;
      update((prev) => [...prev, { question, answer }].slice(-5));
      edit("");
    } catch (e) {
      if (!c.signal.aborted) fail((e as Error).message);
    } finally {
      controller.current = null;
      pending("");
    }
  }

  function evidence(f: Fact) {
    const page = pages.find(
      (p) => p.ordinal === f.ordinal && p.page === f.page,
    );
    const clause = f.source.match(/§\s*([0-9.]+)/)?.[1];
    if (page)
      return (
        <button className="link" onClick={() => view(page, f.line ?? -1)}>
          <ScanLine />
          {f.source.replaceAll("_", " ")} ·{" "}
          {f.line != null ? "Line " + (f.line + 1) : "Open page"}
        </button>
      );
    if (clause)
      return (
        <button className="link" onClick={() => policy(clause)}>
          Inspect {f.source}
        </button>
      );
    return <b>{f.source}</b>;
  }
  function comparison(f: Fact) {
    const page = pages.find(
      (p) => p.ordinal === f.ordinal && p.page === f.page,
    );
    const field = page?.fields.find(
      (x) =>
        x.line === f.line &&
        f.text.startsWith(x.field.replaceAll("_", " ") + ": "),
    );
    if (!field) return;
    const values = pages.flatMap((p) =>
      p.fields
        .filter(
          (x) => x.field === field.field && x.value != null && x.value !== "",
        )
        .map((x) => String(x.value).trim()),
    );
    if (values.length > 1)
      return new Set(values).size > 1 ? "Values differ" : "Matching values";
  }
  return (
    <section className="claim-help" aria-label="Ask ClaimIQ">
      <div className="help-head">
        <MessageSquareText aria-hidden="true" />
        <div>
          <b>Ask ClaimIQ</b>
          <small>
            {claim} · v{revision} · Read only
          </small>
        </div>
        <button
          className="ghost"
          aria-label={
            expanded ? "Collapse conversation" : "Expand conversation"
          }
          aria-pressed={expanded}
          onClick={toggle}
        >
          {expanded ? <Shrink /> : <Expand />}
        </button>
      </div>
      <div
        className="chat-log"
        role="log"
        ref={log}
        tabIndex={0}
        aria-label="Conversation"
      >
        {!conversation.length && (
          <p>Ask about a charge, evidence or a policy clause.</p>
        )}
        {conversation.map(({ question, answer }, idx) => (
          <div className="exchange" key={idx + question}>
            <p className="question">{question}</p>
            <strong>ClaimIQ</strong> ·{" "}
            <small>
              {answer.mode === "local"
                ? "Evidence ranked by local AI"
                : answer.mode === "fallback"
                  ? "Deterministic fallback"
                  : "Evidence search"}
              {answer.semantic && " · Policy similarity search"}
            </small>
            <p>{answer.summary}</p>
            {answer.mode === "fallback" && (
              <div role="status">
                {[
                  "saturated",
                  "queue_timeout",
                  "capacity_unavailable",
                  "capacity",
                ].includes(answer.diagnostic ?? "")
                  ? "Assistant busy."
                  : "AI ranking unavailable."}{" "}
                {answer.evidence.length > 0
                  ? "Showing matching evidence."
                  : "No matching evidence returned."}{" "}
                Retry in {answer.retry_after ?? 5} seconds.{" "}
                <button
                  className="link"
                  disabled={!!asking}
                  onClick={() => void ask(question)}
                >
                  Retry question
                </button>
              </div>
            )}
            {groupSources(answer.evidence).map(([label, facts]) => {
              const differs = facts.some(
                (f) => comparison(f) === "Values differ",
              );
              return (
                <details key={label} open={differs || facts.length === 1}>
                  <summary>
                    {label} · {facts.length}{" "}
                    {facts.length === 1 ? "reference" : "references"}
                    {differs && " · Values differ"}
                  </summary>
                  {facts.map((fact, n) => (
                    <div key={n} className="citation">
                      {evidence(fact)}{" "}
                      {comparison(fact) && <strong>{comparison(fact)}</strong>}
                      <p>{fact.text}</p>
                    </div>
                  ))}
                </details>
              );
            })}
          </div>
        ))}
        {asking && <p className="question">{asking}</p>}
      </div>
      <div className="chat-compose">
        <div className="help-quick">
          {[
            ...suggestions
              .slice(0, 1)
              .map((x) => "What should I verify for " + x + "?"),
            "Why this payable amount?",
            "What needs review?",
            "Which policy clauses apply?",
          ].map((q) => (
            <button
              key={q}
              className="ghost"
              disabled={!!asking}
              onClick={() => void ask(q)}
            >
              {q}
            </button>
          ))}
        </div>
        <div role="status">
          {asking ? (
            <>
              Checking evidence · may wait in queue{" "}
              <button
                className="link"
                onClick={() => controller.current?.abort()}
              >
                Cancel
              </button>
            </>
          ) : (
            "Verify answers against original documents."
          )}
        </div>
        {error && (
          <div role="alert">
            {error}{" "}
            <button className="link" onClick={() => void ask(prompt)}>
              Retry
            </button>
          </div>
        )}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void ask(prompt);
          }}
        >
          <textarea
            ref={input}
            aria-label="Ask about this claim"
            rows={2}
            placeholder="Ask about this claim…"
            value={prompt}
            readOnly={!!asking}
            maxLength={300}
            onChange={(e) => edit(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <button
            type="submit"
            aria-label="Send question"
            disabled={!!asking || !prompt.trim()}
          >
            <Send />
          </button>
        </form>
      </div>
    </section>
  );
}
