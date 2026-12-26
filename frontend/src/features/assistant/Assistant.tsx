import { useRef, useEffect, useState } from "react";
import { MessageSquareText, ArrowRight, ScanLine } from "lucide-react";
import type { Api } from "../../services/api";
import type { Page } from "../claims/domain";
import "./assistant.css";

type Fact = {
  source: string;
  text: string;
  ordinal: number | null;
  page: number | null;
  line: number | null;
};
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
  useEffect(() => () => controller.current?.abort(), []);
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
      update((prev) => [{ question, answer }, ...prev].slice(0, 5));
      edit("");
    } catch (e) {
      if (!c.signal.aborted) fail((e as Error).message);
    } finally {
      controller.current = null;
      pending("");
    }
  }
  return (
    <details open className="claim-help panel">
      <summary>
        <MessageSquareText />
        <b>Ask ClaimIQ</b>
        <span>{claim} · This claim only</span>
      </summary>
      <div className="help-body">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void ask(prompt);
          }}
        >
          <input
            aria-label="Ask about this claim"
            placeholder="Ask about a charge, field or policy clause…"
            value={prompt}
            onChange={(e) => edit(e.target.value)}
            maxLength={300}
            disabled={!!asking}
          />
          <button type="submit" disabled={!!asking || !prompt.trim()}>
            Ask <ArrowRight />
          </button>
        </form>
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
              type="button"
              className="ghost"
              disabled={!!asking}
              key={q}
              onClick={() => void ask(q)}
            >
              {q}
            </button>
          ))}
        </div>
        <p role="status">
          {asking
            ? "Checking evidence…"
            : "Read-only · Verify every answer against the original documents."}
        </p>
        {asking && (
          <button onClick={() => controller.current?.abort()}>Cancel</button>
        )}
        {error && <p role="alert">{error}</p>}
        {error && <button onClick={() => void ask(prompt)}>Retry</button>}
        {conversation.map(({ question, answer }, idx) => (
          <details
            key={idx + "-" + question}
            open={idx === 0}
            className="help-turn"
          >
            <summary>{question}</summary>
            <small>
              {answer.mode === "local"
                ? "Evidence ranked by local AI"
                : "Evidence summary"}
            </small>
            <p>{answer.summary}</p>
            {answer.mode === "fallback" && (
              <div role="status" className="notice">
                {[
                  "saturated",
                  "queue_timeout",
                  "capacity_unavailable",
                  "capacity",
                ].includes(answer.diagnostic ?? "")
                  ? "Assistant busy."
                  : "Ranking unavailable."}{" "}
                Showing matching evidence. Try again in{" "}
                {answer.retry_after ?? 5} seconds.
                <button
                  className="ghost"
                  disabled={!!asking}
                  onClick={() => void ask(question)}
                >
                  Retry question
                </button>
              </div>
            )}
            {answer.evidence.map((fact, n) => {
              const page = pages.find(
                (p) => p.ordinal === fact.ordinal && p.page === fact.page,
              );
              return (
                <article key={n}>
                  <b>{fact.source}</b>
                  <p>{fact.text}</p>
                  {fact.source.match(/§\s*([0-9.]+)/)?.[1] && (
                    <button
                      className="link"
                      onClick={() =>
                        policy(fact.source.match(/§\s*([0-9.]+)/)![1])
                      }
                    >
                      Inspect policy
                    </button>
                  )}
                  {page && (
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        view(page, fact.line ?? -1);
                        requestAnimationFrame(() =>
                          document
                            .querySelector(".evidence")
                            ?.scrollIntoView({ block: "nearest" }),
                        );
                      }}
                    >
                      <ScanLine />
                      File {page.ordinal + 1} · Page {page.page}
                    </button>
                  )}
                </article>
              );
            })}
            <p>
              {answer.semantic && "Policy similarity search · "}
              {
                {
                  local: "Sources ranked by local AI",
                  fallback: "Local AI unavailable · Evidence search",
                  evidence: "Evidence search",
                }[answer.mode]
              }
            </p>
          </details>
        ))}
      </div>
    </details>
  );
}
