import type { Revision, Correction } from "./Refresh";
export type Row = {
  revision?:number;
  eligible_in_full?: boolean;
  payable?: string | null;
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
  history?:Revision[];
  operator?:boolean;
  name_check?: boolean;
  can_submit: boolean;
  audit: {
    at: string;
    event: string;
    actor: string;
    detail: {
      before?: Pick<Action, "decision" | "payable_amount">;
      after?: Action;
    };
  }[];
  assessment: null | {
    confirmed?:Correction[];
    result: {
      fields: Record<string, string | number | null>;
      decision: string;
      payable_amount: number;
      fraud_flags: string[];
    };
    ledger: {
      clauses?: string[];
      label: string;
      billed: number;
      payable: number;
      reason: string;
      ordinal: number;
      page: number;
      line: number;
    }[];
    citations: {
      plan: string;
      clause: string;
      page: number;
      quote: string;
      explanation?: string;
    }[];
    documents: { pages: Page[]; revision?:string };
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
        minimumFractionDigits: 0,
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
  if (files.reduce((n, f) => n + 4 * Math.ceil(f.size / 3), 0) > 112000000)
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
