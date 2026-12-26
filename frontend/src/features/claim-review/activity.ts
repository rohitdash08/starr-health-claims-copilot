import { rupees, type Detail } from "../claims/domain.ts";
const actions = new Map(
  Object.entries({
    start: "Review started",
    release: "Claim released",
    handover: "Review handed over",
    reassign: "Claim reassigned",
    escalate: "Escalated for senior review",
    accept: "Senior review accepted",
    request: "Evidence requested",
    resolve: "Evidence request resolved",
    review: "Decision recorded",
    core: "Submission recorded",
    individual: "Reassessment requested",
    bulk: "Bulk reassessment requested",
    correction: "Field correction requested",
    evidence: "Supporting evidence received",
    processing: "Assessment retry scheduled",
    ready: "Assessment completed",
    failed: "Assessment failed",
    refresh_processing: "Reassessment retry scheduled",
    refresh_ready: "Reassessment completed",
    refresh_failed: "Reassessment failed",
    retry: "Processing retry requested",
    upload: "Documents received",
  }),
);
const failures = new Map(
  Object.entries({
    "Historical policy unavailable":
      "The original policy could not be verified. Ask a senior officer to check the saved terms, version and citations before retrying.",
    "Invalid historical snapshot":
      "Saved policy terms are incomplete. Ask support to recover the original terms before retrying.",
    "Historical plan mismatch":
      "The linked plan does not match the saved terms. Verify the original policy and plan.",
    "Policy version changed":
      "The original version is required. Ask support to restore the matching policy terms.",
    "Historical citation mismatch":
      "The original citation could not be verified. Check the plan, source and quoted clause with a senior officer.",
    "Assessment input rejected":
      "The assessment service rejected the input. Ask support to check service compatibility.",
    "Assessment request conflict":
      "The assessment service reported a conflict. Refresh the claim and check the revision.",
    "Replacement invoice not recognized":
      "Verify the replacement invoice and its classification before retrying.",
    "Evidence manifest mismatch":
      "Check the active documents against the evidence receipt.",
    "Previous extraction changed. Re-extract all documents.":
      "The extraction changed. Review the source documents and re-extract.",
    "Source changed": "Review the changed source and reapply the correction.",
    "Evidence changed": "Check the latest documents before retrying.",
    "Service request failed. Verify availability and retry.":
      "Check service availability before retrying.",
  }),
);
export function failureMessage(code?: string) {
  return (
    failures.get(code ?? "") ??
    "Check the original evidence and service availability before retrying."
  );
}
function value(v: unknown) {
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number" && Number.isFinite(v)) return String(v);
  if (typeof v !== "string" || !v.trim()) return;
  if (
    /(?:password|credential|secret|bearer|token|api[_ -]?key|traceback|exception|https?:\/\/|[{}]|[a-f\d]{8}-[a-f\d]{4}-)/i.test(
      v,
    )
  )
    return "Sensitive details withheld";
  return v.trim();
}
const fields = new Map(
  Object.entries({
    patient_name: "Patient name",
    age: "Age",
    diagnosis: "Diagnosis",
    admission_date: "Admission date",
    discharge_date: "Discharge date",
    total_billed: "Total billed",
  }),
);
export function activity(d: Detail) {
  const name = (id?: string) =>
    id && Object.hasOwn(d.roster ?? {}, id) && d.roster?.[id] !== id
      ? d.roster?.[id]
      : undefined;
  return [...d.audit]
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
    .map(({ actor, event, at, detail: x }) => {
      const rows: [string, string][] = [];
      function add(label: string, v: unknown) {
        const text = value(v);
        if (text != null) rows.push([label, text]);
      }
      const status = ["failed", "refresh_failed"].includes(event)
        ? "Failed"
        : ["processing", "refresh_processing"].includes(event)
          ? "Pending"
          : actions.has(event)
            ? "Success"
            : "Recorded";
      const role = d.officer_roles?.[actor];
      const person =
        actor === "assessment-worker"
          ? "Automated assessment"
          : (name(actor) ??
            (actor.endsWith("-worker") ? "Automated processing" : "Officer"));
      if (
        [
          "start",
          "release",
          "handover",
          "reassign",
          "escalate",
          "accept",
        ].includes(event)
      ) {
        add(
          "Previous assignment",
          x.from ? (name(x.from) ?? "Officer") : undefined,
        );
        add(
          "New assignment",
          event === "release"
            ? "Unassigned"
            : x.target
              ? (name(x.target) ?? "Officer")
              : undefined,
        );
      }
      const revision =
        x.revision ?? (event === "review" ? x.after?.revision : undefined);
      if (Number.isInteger(revision)) add("Revision", "v" + revision);
      if (["ready", "failed", "processing"].includes(event) && revision == null)
        add("Revision", "v0");
      if (
        event === "ready" &&
        x.decision &&
        ["approve", "partial", "reject", "query"].includes(x.decision)
      )
        add("Recommendation", x.decision);
      if (Number.isInteger(x.attempt)) add("Attempt", x.attempt);
      if (x.change && fields.has(x.change.field)) {
        add("Field", fields.get(x.change.field));
        add("Previous value", x.prior_value);
        add("Requested value", x.change.value);
      }
      if (event === "review") {
        for (const [label, item] of [
          ["Recommendation", x.before],
          ["Recorded decision", x.after],
        ] as const) {
          if (
            item &&
            ["approve", "partial", "reject", "query"].includes(item.decision)
          )
            add(
              label,
              item.decision +
                (item.payable_amount != null
                  ? " · " + rupees(item.payable_amount)
                  : ""),
            );
        }
      }
      if (
        [
          "review",
          "individual",
          "bulk",
          "correction",
          "evidence",
          "request",
          "resolve",
          "release",
          "handover",
          "reassign",
          "escalate",
        ].includes(event)
      )
        add(
          "Reason",
          event === "review" ? (x.after?.reason ?? x.reason) : x.reason,
        );
      if (event === "refresh_failed")
        add("Next step", failureMessage(x.failure));
      return {
        title: actions.get(event) ?? "Activity recorded",
        person,
        role:
          role === "senior"
            ? "Senior officer"
            : role === "officer"
              ? "Claims officer"
              : undefined,
        at,
        status,
        rows,
      };
    });
}
