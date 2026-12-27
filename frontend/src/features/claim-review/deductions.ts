import { paise, amounts, type Detail } from "../claims/domain.ts";
export function deductions(a: NonNullable<Detail["assessment"]>) {
  const room = a.ledger
    .filter((x) => x.clauses?.some((c) => c === "4.1" || c === "4.2"))
    .reduce((total, x) => total + paise(x.billed) - paise(x.pre_cap!), 0);
  const shared = a.ledger.reduce(
    (total, x) => total + paise(x.pre_cap!) - paise(x.payable),
    0,
  );
  const labels = Object.entries({
    "4.3": "Sub-limit",
    "6.1": "Co-pay",
    "1.3": "Sum insured limit",
  })
    .filter(([code]) => a.ledger.some((x) => x.clauses?.includes(code)))
    .map(([, label]) => label);

  if (a.policy_rules?.network_rate && !labels.includes("Co-pay"))
    labels.push("Co-pay");
  const other = amounts(a).other;
  const delta = other == null ? 0 : paise(other) - room;
  // Without shared limits, a small residual can arise when eligible lines
  // round independently but payable is allocated cumulatively.
  const adjustment =
    !labels.length &&
    !a.reasons.includes("check_bill_ceiling") &&
    room > 0 &&
    delta === shared &&
    Math.abs(delta) <= Math.ceil(a.ledger.length / 2)
      ? delta
      : 0;
  return { room, shared, labels, adjustment };
}
