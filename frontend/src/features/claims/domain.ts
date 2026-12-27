import type { Revision, Correction } from "../reassessment/Refresh";
export type Row = {
  assigned_to?: string;
  ownership?: number;
  review_state?: string;
  refresh_state?: string;
  live_stage?: string;
  received_at?: string;
  patient?: string | null;
  hospital?: string | null;
  policy_number?: string | null;
  billed?: string | null;
  officer_decision?: string | null;
  revision?: number;
  eligible_in_full?: boolean;
  payable?: string | null;
  reasons?: string[] | null;
  flags?: string[] | null;
  job: string;
  claim_id: string;
  status: string;
  source: string;
  reviewed_at: string | null;
  decision: string | null;
  created_at: string;
  seconds: number | string;
};
export type Page = {
  invoices?: { number: string; line: number }[];
  amount_review?: {
    line: number;
    original: string;
    candidate: string;
    reads: { text: string; confidence: number }[];
  };
  ordinal: number;
  page: number;
  kind: string;
  fields: { field: string; value: unknown; line: number }[];
  lines: { box: number[]; confidence: number; text: string }[];
};
export type Action = {
  decision: string;
  payable_amount: number;
  reason: string;
};
export type Detail = Pick<
  Row,
  "job" | "claim_id" | "source" | "status" | "reviewed_at" | "eligible_in_full"
> & {
  policy_number?: string;
  assigned_to?: string;
  assigned_at?: string;
  ownership?: number;
  review_state?: string;
  roster?: Record<string, string>;
  officer_roles?: Record<string, "senior" | "officer">;
  senior?: boolean;
  processing_started?: string;
  ready_at?: string;
  created_at?: string;
  processing_stage?: string;
  attempts?: number;
  successful_revision?: number;
  history?: Revision[];
  inactive?: boolean;
  inactive_hours?: number;
  received_at?: string;
  events?: { stage: string; at: string; revision: number; attempt: number }[];
  operator?: boolean;
  name_check?: boolean;
  can_submit: boolean;
  audit: {
    id?: number;
    at: string;
    event: string;
    actor: string;
    detail: {
      target?: string;
      from?: string;
      failure?: string;
      attempt?: number;
      change?: { field: string; value: unknown };
      prior_value?: unknown;
      revision?: number;
      request_id?: number;
      reason?: string;
      before?: Pick<Action, "decision" | "payable_amount">;
      decision?: string;
      after?: Action & { revision?: number };
    };
  }[];
  assessment: null | {
    historical_network?: boolean | null;
    policy_rules?: {
      version: string;
      effective: string | null;
      indicators: string[];
      procedures: string[];
      room_waived: boolean;
      network: boolean | null;
      network_source: string;
      plan_rate: number;
      network_rate: number;
      combined_rate: number;
      applied_rate: number;
      base?: number;
      deduction: number | null;
    };
    lookup_issue?: "not_found" | "unavailable";
    confirmed?: Correction[];
    result: {
      claim_type?: "daycare" | "inpatient";
      fields: Record<string, string | number | null>;
      decision: string;
      payable_amount: number;
      fraud_flags: string[];
    };
    ledger: {
      clauses?: string[];
      label: string;
      billed: number;
      pre_cap?: number;
      payable: number;
      reason: string;
      ordinal: number;
      page: number;
      line: number;
    }[];
    citations: {
      plan: string;
      version?: string;
      clause: string;
      page: number;
      quote: string;
      explanation?: string;
    }[];
    documents: { pages: Page[]; revision?: string };
    reasons: string[];
    evidence_notes?: string[];
    workflow?: {
      version: string;
      steps: { step: string; elapsed_ms: number }[];
      corrections: number;
      outcome: "review" | "checked";
    };
    reasoning?: { state: string; clause?: string };
  };
};
export const stage = (r: Pick<Row, "reviewed_at" | "status">) =>
  r.reviewed_at
    ? "Reviewed"
    : r.status === "ready"
      ? "Awaiting review"
      : r.status === "failed"
        ? "Failed"
        : "In progress";
export const rupees = (n: unknown) =>
  n == null
    ? "Unavailable"
    : new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(Number(n));
export const paise = (n: number) => Math.round(n * 100);
export function valid(a: Action, b: number | null, ceiling = b) {
  const n = a.payable_amount;
  return (
    !!a.reason.trim() &&
    Number.isFinite(n) &&
    n >= 0 &&
    paise(n) / 100 === n &&
    n <= (ceiling ?? 0) &&
    ({
      approve: n === ceiling && n > 0,
      partial: n > 0 && n < (b ?? 0),
      reject: n === 0,
      query: true,
    }[a.decision] ??
      false)
  );
}
export function sources(pages: Page[], field: string, value: unknown) {
  return pages
    .flatMap((p) =>
      p.fields
        .filter((f) => f.field === field)
        .map((f) => ({
          p,
          f,
          match:
            value != null &&
            f.value != null &&
            (field === "total_billed"
              ? Number(f.value) === Number(value)
              : String(f.value) === String(value)),
        })),
    )
    .sort((a, b) => Number(b.match) - Number(a.match));
}
export function checkFiles(files: File[]) {
  if (!files.length || files.length > 64) throw Error("Choose 1–64 documents.");
  if (
    files.some(
      (f) =>
        !["application/pdf", "image/jpeg", "image/png"].includes(f.type) ||
        !f.size ||
        f.size > 20 * 1024 ** 2,
    )
  )
    throw Error("Use nonempty PDF, JPEG or PNG files up to 20 MiB each.");
  if (files.reduce((n, f) => n + f.size, 0) > 80 * 1024 ** 2)
    throw Error("Reduce the upload to under 80 MiB.");
}

export function reviewTasks(pages: Page[]) {
  return pages.flatMap((page) => {
    const check = page.amount_review;
    if (!check) return [];
    return [
      {
        page,
        line: check.line,
        label: "File " + (page.ordinal + 1) + " · p. " + page.page,
        original: rupees(check.original),
        candidate: rupees(check.candidate),
      },
    ];
  });
}

export function reviewSummary(a: NonNullable<Detail["assessment"]>) {
  if (!a.workflow) return [];
  const messages = [
    a.workflow.outcome === "review"
      ? "Resolve flagged evidence before deciding."
      : "Automated checks passed. Officer decision required.",
  ];
  if (a.workflow.corrections)
    messages.push(
      "A numbered name matched another document and the policy member. Original evidence retained.",
    );
  if (a.reasoning?.state === "explained")
    messages.push(
      "See Policy for the explanation of clause " + a.reasoning.clause + ".",
    );
  else if (a.reasoning?.state === "citation_mismatch")
    messages.push(
      "The model citation did not match the policy. The explanation was withheld.",
    );
  else if (a.reasoning?.state === "unavailable")
    messages.push(
      "Model explanation unavailable. Check the cited policy text.",
    );
  else if (a.reasoning?.state === "disabled")
    messages.push("Model explanations disabled.");
  return messages;
}

export function invoiceChecks(pages: Page[], reasons: string[]) {
  if (
    !reasons.some((code) =>
      [
        "verify_invoice_collision",
        "duplicate_bill",
        "verify_bill_similarity",
      ].includes(code),
    )
  )
    return [];
  return pages
    .filter((p) => p.kind === "bill")
    .flatMap((page) =>
      (page.invoices ?? [])
        .filter(
          (i) =>
            Number.isInteger(i.line) &&
            i.line >= 0 &&
            i.line < page.lines.length,
        )
        .map((i) => ({
          page,
          line: i.line,
          label:
            "Check invoice · File " +
            (page.ordinal + 1) +
            " · p. " +
            page.page +
            " · line " +
            (i.line + 1),
        })),
    );
}

export function coreAction(state: string, owner: boolean) {
  if (!owner) return null;
  switch (state) {
    case "not_sent":
      return "Send to core";
    case "unconfirmed":
      return "Recover with same request ID";
    case "attention":
      return "Recheck reference";
    default:
      return null;
  }
}

export function outstanding(flags: string[], reasons: string[]) {
  return [...new Set([...flags, ...reasons])].map((code) => {
    const field = code.replace(/^(missing|conflicting)_/, "");
    const checks: Record<string, [string, string[]]> = {
      verify_hospital_network: [
        "Verify hospital participation and select the status in reassessment. Record the evidence in your reason.",
        [],
      ],
      verify_day_care: [
        "Confirm the procedure and duration against the discharge summary before applying a day-care waiver.",
        ["diagnosis", "admission_date", "discharge_date"],
      ],
      verify_replacement: [
        "A revised bill was supplied. Compare invoice references and charges. Escalate before treating a bill as superseded.",
        ["total_billed"],
      ],
      verify_ocr_amount: [
        "The printed amount has competing readings. Compare each reading with the original total and itemised charges.",
        ["total_billed"],
      ],
      duplicate_bill: [
        "Check the original invoice number, issuer and charges against the matching evidence. Escalate suspected reuse. Replacing a file does not clear a duplicate flag.",
        ["total_billed", "patient_name"],
      ],
      verify_bill_count: [
        "Check whether each invoice is a duplicate, a replacement or a separate charge. Request a consolidated itemised bill before relying on the provisional amount.",
        ["total_billed"],
      ],
      impossible_dates: [
        "Check chronology against admission and discharge originals. Correct only the misread date, then reassess.",
        ["admission_date", "discharge_date"],
      ],
      verify_bill_total: [
        "Bill lines do not add up to the billed total. Compare the amounts and inspect missing or repeated charges.",
        ["total_billed"],
      ],
      incomplete_bill: [
        "The extracted bill cannot be fully reconciled. Inspect the bill pages and request any missing itemisation.",
        ["total_billed"],
      ],
      verify_room_days: [
        "The billed room duration needs verification. Compare room charges with the admission and discharge dates.",
        ["admission_date", "discharge_date"],
      ],
      verify_spelling: [
        "Compare each spelling with the member record. Confirm against the original image before correcting OCR.",
        ["patient_name"],
      ],
      name_age_mismatch: [
        "Compare identity and age at admission with the member record. Escalate unexplained differences even if a second reading agrees.",
        ["patient_name", "age"],
      ],
      verify_copay_age: [
        "Check date of birth and age at admission against the co-pay clause.",
        ["age", "admission_date"],
      ],
      total_mismatch: [
        "Reconcile every charge with the printed total. Request an itemised bill if the difference remains.",
        ["total_billed"],
      ],
      unclassified_item: [
        "Inspect charge descriptions in Bill lines and verify coverage against the policy. Request a breakdown for ambiguous charges.",
        ["total_billed"],
      ],
      policy_unavailable: [
        "Obtain the policy record before reassessing coverage.",
        [],
      ],
      missing_discharge_summary: [
        "Request a discharge summary from the hospital.",
        [],
      ],
    };
    const [action, fields] =
      checks[code] ??
      (/date|day_care|room_days/.test(code)
        ? [
            "Compare admission and discharge dates across the bill and discharge summary.",
            ["admission_date", "discharge_date"],
          ]
        : /bill|amount|room|total|invoice/.test(code)
          ? [
              "Inspect the original bill and itemised charges. Request clarification for unsupported amounts.",
              ["total_billed"],
            ]
          : [
              "Verify the source for " +
                field.replaceAll("_", " ") +
                ". Request supporting evidence if missing or inconsistent.",
              [field],
            ]);
    return { code, action, fields };
  });
}

const labels: Record<string, string> = {
  verify_ocr_amount: "Verify extracted amount",
  verify_spelling: "Check patient spelling",
  name_age_mismatch: "Name or age discrepancy",
  unclassified_item: "Review unclassified charge",
  verify_bill_total: "Reconcile bill total",
  total_mismatch: "Billing discrepancy",
  verify_room_days: "Verify room occupancy dates",
  verify_eligibility: "Check policy eligibility",
  impossible_dates: "Conflicting admission dates",
  policy_unavailable: "Policy record unavailable",
  duplicate_bill: "Possible duplicate bill",
  incomplete_bill: "Bill evidence incomplete",
  verify_copay_age: "Verify age for co-pay",
  check_line_amount: "Verify line amount",
  verify_bill_similarity: "Similar bill detected",
  verify_invoice_collision: "Repeated invoice number",
};
export function readable(code: string) {
  return (
    labels[code] ??
    code.charAt(0).toUpperCase() +
      code
        .slice(1)
        .replaceAll("_", " ")
        .replace(/\bocr\b/gi, "OCR")
  );
}
type Assessment = NonNullable<Detail["assessment"]>;
export function amounts(a: Assessment) {
  const sum = a.ledger.reduce((n, x) => n + paise(x.billed), 0);
  const excluded = a.ledger.reduce(
    (n, x) =>
      n + (x.clauses?.includes("5.1") ? paise(x.billed) - paise(x.payable) : 0),
    0,
  );
  const paid = a.ledger.reduce((n, x) => n + paise(x.payable), 0);
  const known =
    a.ledger.length > 0 &&
    !a.reasons.includes("policy_unavailable") &&
    a.ledger.every((x) => x.clauses?.length);
  const billed = a.result.fields.total_billed;
  return {
    sum: a.ledger.length ? sum / 100 : null,
    excluded: known ? excluded / 100 : null,
    other: known ? (sum - paid - excluded) / 100 : null,
    gap:
      billed != null && a.ledger.length
        ? (sum - paise(Number(billed))) / 100
        : null,
  };
}
export function principal(a: Assessment) {
  const { decision, fraud_flags } = a.result;
  const issue = outstanding(fraud_flags, a.reasons)[0];
  if (decision === "query")
    return issue
      ? readable(issue.code) + ". " + issue.action
      : "Officer clarification required. Check the supporting evidence.";
  if (
    a.policy_rules?.network_rate &&
    a.policy_rules.deduction &&
    decision === "partial"
  )
    return (
      "Non-network hospital. The M7 amendment adds " +
      a.policy_rules.network_rate +
      "% to the plan rate. The combined rate applied is " +
      a.policy_rules.applied_rate +
      "%."
    );
  const affected = a.ledger.filter((x) => paise(x.payable) < paise(x.billed));
  const clause = affected
    .flatMap((x) => x.clauses ?? [])
    .find((c) => ["3.1", "3.2", "5.2", "4.3", "6.1"].includes(c));
  const quote = a.citations.find((c) => c.clause === clause)?.quote;
  if (quote) return "§" + clause + " · " + quote;
  if (affected.length && affected.every((x) => x.clauses?.includes("5.1")))
    return "Contractual non-payables are excluded under §5.1.";
  if (affected.length)
    return (
      affected.find((x) => x.reason)?.reason ||
      "Review the deductions on each bill line."
    );
  return decision === "approve"
    ? "The recommendation covers all eligible charges."
    : "Review the itemised bill and policy evidence.";
}
export function mayReassess(d: Detail, viewer: boolean) {
  return (
    !viewer &&
    d.source !== "eval" &&
    ((d.source === "manual" && !d.reviewed_at) || d.operator === true)
  );
}

export function jobFromHash(hash: string) {
  const part = hash.split("/")[2] ?? "";
  return /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(part)
    ? part
    : "";
}

export function maySelect(row: Row, viewer: boolean, operator = false) {
  return (
    !viewer &&
    row.status === "ready" &&
    !row.reviewed_at &&
    (row.source === "manual" || (operator && row.source === "sample"))
  );
}
