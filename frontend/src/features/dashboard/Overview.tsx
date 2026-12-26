import type { Filters, Queue } from "../claims/queue";
import { duration, stages } from "../claims/queue";
import { rupees, readable } from "../claims/domain";
import { ArrowRight } from "lucide-react";
export default function Overview({
  data,
  go,
}: {
  data: Queue;
  go: (filter: Partial<Filters>) => void;
}) {
  const { counts, distribution } = data;
  return (
    <div className="overview">
      <div className="stats">
        {stages.map((label, i) => (
          <button key={label} onClick={() => go({ stage: i })}>
            {label}
            <b>{counts[i]}</b>
          </button>
        ))}
        <div>
          Avg. turnaround
          <b>{data.average == null ? "—" : duration(Number(data.average))}</b>
        </div>
      </div>
      <section className="panel">
        <h2>Attention required</h2>
        <p>
          Awaiting officer review. A claim can appear in more than one group.
        </p>
        {[
          {
            label: "Fraud signals",
            count: data.pending_flags,
            target: { stage: 1, scope: "flags" },
          },
          {
            label: "Outstanding checks",
            count: data.pending_checks,
            target: { stage: 1, scope: "checks" },
          },
          {
            label: "Clarification queries",
            count: data.pending_queries,
            target: { stage: 1, decision: "query" },
          },
          {
            label: "Processing failures",
            count: counts[4],
            target: { stage: 4 },
          },
        ].map(({ label, count, target }) => (
          <button className="stat-row" key={label} onClick={() => go(target)}>
            {label}
            <b>{count ?? "—"}</b>
            <ArrowRight />
          </button>
        ))}
      </section>
      <section className="panel">
        <h2>Recommendations</h2>
        <p>Automated assessments, including claims since reviewed.</p>
        {distribution &&
          ["approve", "partial", "query", "reject"].map((k) => (
            <button
              key={k}
              className="stat-row"
              onClick={() => go({ decision: k })}
            >
              {readable(k)}
              <meter
                min={0}
                max={Math.max(1, counts[0])}
                value={distribution[k]}
              />
              <b>{distribution[k]}</b>
              <ArrowRight />
            </button>
          ))}
      </section>
      <section className="panel totals">
        <h2>Assessment totals</h2>
        <div>
          Total billed<b>{rupees(data.billed_total)}</b>
        </div>
        <div>
          Recommended payable<b>{rupees(data.payable_total)}</b>
        </div>
        <p>
          Available amounts across all matching claims. Includes provisional
          queries. Officer decisions and settlements are separate.
        </p>
      </section>
    </div>
  );
}
