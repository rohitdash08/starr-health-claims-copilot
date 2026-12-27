import { deductions } from "./deductions";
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
function PolicyYear({ a }: { a: Assessment }) {
  const p = a.policy_rules;
  if (!p)
    return "historical_network" in a ? (
      <p>
        Historical assessment · Claim type and ruleset unrecorded ·{" "}
        {a.historical_network == null
          ? "Network unknown"
          : a.historical_network
            ? "Network"
            : "Non-network"}{" "}
        at intake
      </p>
    ) : null;
  return (
    <details open>
      <summary>
        <strong>
          {p.version === "M7"
            ? "Starr Health M7 amendment"
            : readable(p.version) + " rules"}
          {p.effective && " effective " + p.effective}
        </strong>{" "}
        ·{" "}
        {p.network == null
          ? "Network unknown"
          : p.network
            ? "Network hospital"
            : "Non-network hospital"}{" "}
        ({p.network_source})
      </summary>
      {p.indicators.length > 0 && (
        <p>{[...p.indicators, ...p.procedures].join(" · ")}</p>
      )}
      {p.room_waived && (
        <p>
          Covered day-care procedure. The 24-hour minimum, room limit and
          proportional deductions are waived.
        </p>
      )}
      {p.deduction != null && (
        <p>
          Plan or age {p.plan_rate}% + non-network {p.network_rate}% ={" "}
          {p.combined_rate}% combined.
          {p.combined_rate > p.applied_rate &&
            " The amendment caps the combined rate at 30%."}{" "}
          Applied {p.applied_rate}% on {rupees(p.base!)} · Co-payment{" "}
          {rupees(p.deduction)}
          {p.network == null &&
            p.effective &&
            " (provisional pending hospital verification)"}
        </p>
      )}
    </details>
  );
}
export function ClaimSummary({
  a,
  open,
}: {
  a: Assessment;
  open: (tab: string) => void;
}) {
  const f = a.result.fields;
  const checks = outstanding(a.result.fraud_flags, a.reasons);
  const { sum, gap, excluded, other } = amounts(a);
  return (
    <section
      className="case-overview panel"
      aria-label="Recommendation summary"
    >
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
      <PolicyYear a={a} />
      <DeductionDetails a={a} />
      <div className="rationale">
        <Recommendation value={a.result.decision} />
        <div>
          {a.result.claim_type && (
            <strong>
              {a.result.claim_type === "daycare" ? "Day-care" : "Inpatient"}{" "}
              ·{" "}
            </strong>
          )}
          {principal(a)}
        </div>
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
  const { room, shared, labels, adjustment } = deductions(a);
  if (room <= 0 && (!labels.length || shared <= 0)) return null;
  return (
    <details className="deductions">
      <summary>Deduction breakdown</summary>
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
      {adjustment !== 0 && (
        <p>
          Line rounding adjustment <b>{rupees(adjustment / 100)}</b>
        </p>
      )}
      <small>
        Included in other deductions. Based on displayed line amounts.
      </small>
    </details>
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
