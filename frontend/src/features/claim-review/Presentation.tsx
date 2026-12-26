import { ScanLine, ArrowRight } from "lucide-react";
import {
  type Detail,
  type Page,
  amounts,
  principal,
  paise,
  rupees,
  readable,
  outstanding,
} from "../claims/domain";

type Assessment = NonNullable<Detail["assessment"]>;
import { Recommendation } from "../../components/ui";
export function ClaimSummary({
  detail,
  a,
  open,
}: {
  detail: Detail;
  a: Assessment;
  open: (tab: string) => void;
}) {
  const f = a.result.fields;
  const checks = outstanding(a.result.fraud_flags, a.reasons);
  const { sum, gap, excluded, other } = amounts(a);
  const plan = a.citations[0]?.plan;
  return (
    <section
      className="case-overview panel"
      aria-label="Recommendation summary"
    >
      <div className="facts">
        {[
          ["Patient", f.patient_name],
          ["Plan", plan],
          ["Policy", detail.policy_number],
          ["Hospital", f.hospital_name ?? f.hospital],
          ["Admitted", f.admission_date],
          ["Discharged", f.discharge_date],
        ].map(
          ([key, value]) =>
            value != null && (
              <div key={key}>
                <span>{key}</span>
                <b>{value}</b>
              </div>
            ),
        )}
      </div>
      <div className="money-grid">
        {[
          ["Total billed", f.total_billed],
          ["Contractual non-payables", excluded],
          ["Other deductions", other],
          [
            "Recommended payable",
            a.reasons.includes("policy_unavailable")
              ? null
              : a.result.payable_amount,
          ],
        ].map(([title, value]) => (
          <div key={title}>
            <span>{title}</span>
            <strong>{value == null ? "—" : rupees(value)}</strong>
          </div>
        ))}
      </div>
      <DeductionDetails a={a} />
      <div className="rationale">
        <Recommendation value={a.result.decision} />
        <div>{principal(a)}</div>
        <button
          className="link"
          onClick={() => open(checks.length ? "Checks" : "Policy")}
        >
          {checks.length
            ? checks.length + " open check" + (checks.length === 1 ? "" : "s")
            : "Policy evidence"}{" "}
          <ArrowRight />
        </button>
      </div>
      {gap != null && gap !== 0 && (
        <button className="gap" onClick={() => open("Bill lines")}>
          Billing discrepancy · {rupees(gap)} · Bill lines total {rupees(sum)}.
          Inspect charges <ArrowRight />
        </button>
      )}
    </section>
  );
}

function DeductionDetails({ a }: { a: Assessment }) {
  if (
    !a.ledger.length ||
    a.reasons.includes("policy_unavailable") ||
    a.ledger.some((x) => x.pre_cap == null)
  )
    return null;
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
  if (room <= 0 && (!labels.length || shared <= 0)) return null;
  return (
    <div className="deductions">
      {room > 0 && (
        <p>
          Room and proportional deductions <b>{rupees(room / 100)}</b>
        </p>
      )}
      {shared > 0 && labels.length > 0 && (
        <p>
          Shared deductions ({labels.join(", ")}) <b>{rupees(shared / 100)}</b>
        </p>
      )}
      <small>
        Included in other deductions. Based on displayed line amounts.
      </small>
    </div>
  );
}

export function Ledger({
  a,
  view,
  policy,
}: {
  a: Assessment;
  view: (p: Page, n: number) => void;
  policy: (clause: string) => void;
}) {
  if (!a.ledger.length)
    return <p>No itemised charges available. Check the original bill.</p>;
  return (
    <>
      <p>
        Eligible shows the amount before shared limits and co-pay. Deductions
        are measured from the original charge.
      </p>
      <div className="scroll" tabIndex={0} aria-label="Itemised charges">
        <table className="ledger">
          <thead>
            <tr>
              {["Original", "Eligible", "Deduction", "Payable"].map((x) => (
                <th key={x} scope="col">
                  {x}
                </th>
              ))}
            </tr>
          </thead>
          {a.ledger.map((x, n) => {
            const p = a.documents.pages.find(
              (page) => page.ordinal === x.ordinal && page.page === x.page,
            );
            return (
              <tbody key={n}>
                <tr>
                  <th colSpan={4} scope="rowgroup">
                    <button
                      className="link"
                      disabled={!p}
                      onClick={() => p && view(p, x.line)}
                    >
                      <ScanLine />
                      {x.label}
                      {p && " · p. " + p.page}
                    </button>
                  </th>
                </tr>
                <tr>
                  <td>{rupees(x.billed)}</td>
                  <td>{x.pre_cap == null ? "—" : rupees(x.pre_cap)}</td>
                  <td>{rupees((paise(x.billed) - paise(x.payable)) / 100)}</td>
                  <td>
                    <b>{rupees(x.payable)}</b>
                  </td>
                </tr>
                <tr>
                  <td colSpan={4}>
                    <div className="clauses">
                      {x.clauses?.map((c) => (
                        <button
                          className="link"
                          key={c}
                          onClick={() => policy(c)}
                        >
                          §{c}
                        </button>
                      ))}
                      {x.clauses?.includes("5.1") && (
                        <b>Contractual exclusion</b>
                      )}
                    </div>
                    <details>
                      <summary>Charge explanation</summary>
                      {x.reason || "No explanation available"}
                    </details>
                  </td>
                </tr>
              </tbody>
            );
          })}
        </table>
      </div>
      <div className="ledger-total">
        Total of charges <b>{rupees(amounts(a).sum)}</b>
      </div>
    </>
  );
}
