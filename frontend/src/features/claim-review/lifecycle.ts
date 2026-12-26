import type { Detail } from "../claims/domain.ts";
export type Phase =
  | "completed"
  | "active"
  | "pending"
  | "failed"
  | "unavailable"
  | "reassessing"
  | "attention";
export function lifecycle(d: Detail, settlement?: string) {
  const last = d.history?.[0],
    state = last?.state ?? d.status,
    running = ["processing", "queued"].includes(state),
    failed = state === "failed";
  const events = (d.events ?? []).filter(
    (e) =>
      e.revision === (last?.revision ?? 0) &&
      e.attempt === (last?.attempts ?? d.attempts),
  );
  const latest = events.at(-1),
    active = last ? "reassessing" : "active";
  const step = (stage: string): Phase => {
    const i = events.findIndex((e) => e.stage === stage);
    if (i < 0) return running ? "pending" : "unavailable";
    if (i < events.length - 1 || state === "ready") return "completed";
    // A stage-start event alone cannot attribute a failed attempt to that check.
    return running ? active : "unavailable";
  };
  const checks = step("Financial assessment and fraud verification");
  const failure = failed
    ? d.audit?.find(
        (x) =>
          x.event === "refresh_failed" && x.detail.revision === last?.revision,
      )?.detail.failure
    : undefined;
  const rejected =
    failure === "Assessment input rejected" ||
    failure === "Assessment request conflict";
  const extraction =
    last?.scope === "adjudication" ? "verified evidence" : "OCR and extraction";
  const stages: [string, Phase][] = [
    ["Received", d.created_at ? "completed" : "unavailable"],
    [
      last?.scope === "adjudication" ? "Evidence reuse" : "Extraction",
      step(extraction),
    ],
    ["Policy lookup", step("Policy lookup")],
    ["Fraud checks", checks],
    [
      "Assessment",
      events.some((e) => e.stage === "Validate recommendation")
        ? step("Validate recommendation")
        : state === "ready" && d.assessment
          ? "completed"
          : rejected
            ? "failed"
            : checks,
    ],
    [
      "Officer review",
      d.reviewed_at
        ? "completed"
        : d.assigned_to
          ? "active"
          : d.source === "eval"
            ? "unavailable"
            : "pending",
    ],
    [
      "Settlement",
      settlement === "matched"
        ? "completed"
        : settlement === "pending"
          ? "active"
          : settlement === "attention" || settlement === "unconfirmed"
            ? "attention"
            : settlement === "not_sent"
              ? "pending"
              : d.source === "manual" && !d.reviewed_at
                ? "pending"
                : "unavailable",
    ],
  ];
  const status = failed
    ? last
      ? "Reassessment failed · previous result retained"
      : "Processing failed"
    : running
      ? (last ? "Reassessing" : "Processing") +
        " · " +
        (latest?.stage ??
          (last
            ? "Queued"
            : d.received_at
              ? "Awaiting extraction"
              : "Document ingestion"))
      : d.reviewed_at
        ? "Reviewed"
        : (d.review_state ?? "Awaiting officer review");
  return { stages, status, latest };
}
