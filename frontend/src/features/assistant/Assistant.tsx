import { useState } from "react";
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
  semantic?: boolean;
  evidence: Fact[];
  mode: "local" | "fallback" | "evidence";
};
type Turn = { question: string; answer: Answer };

export function Assistant({
  claim,
  api,
  job,
  pages,
  view,
}: {
  claim: string;
  api: Api;
  job: string;
  pages: Page[];
  view: (page: Page, line: number) => void;
}) {
  const [prompt, edit] = useState(""),
    [conversation, update] = useState<Turn[]>([]),
    [asking, pending] = useState(""),
    [error, fail] = useState(false);
  async function ask(question: string) {
    if (!question.trim() || asking) return;
    pending(question.trim());
    fail(false);
    try {
      const answer = await api<Answer>("/" + job + "/assist", {
        question: question.trim(),
      });
      update((prev) => [{ question, answer }, ...prev].slice(0, 5));
      edit("");
    } catch {
      fail(true);
    } finally {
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
        {error && (
          <p role="alert">
            Could not retrieve this claim’s evidence. Reopen the claim and try
            again.
          </p>
        )}
        {conversation.map(({ question, answer }, idx) => (
          <details
            key={idx + "-" + question}
            open={idx === 0}
            className="help-turn"
          >
            <summary>{question}</summary>
            <small>
              {answer.mode === "local"
                ? "Local AI explanation"
                : "Evidence summary"}
            </small>
            <p>{answer.summary}</p>
            {answer.evidence.map((fact, n) => {
              const page = pages.find(
                (p) => p.ordinal === fact.ordinal && p.page === fact.page,
              );
              return (
                <article key={n}>
                  <b>{fact.source}</b>
                  <p>{fact.text}</p>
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
