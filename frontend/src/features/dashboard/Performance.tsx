import { useEffect, useState } from "react";
import type { Api } from "../../services/api";
import { duration, type Queue } from "../claims/queue";
const groups = [
  [
    "Current workload",
    ["pending", "Assigned and open"],
    ["outstanding", "Open requests"],
    ["overdue", "Past SLA"],
  ],
  [
    "Decisions",
    ["completed", "Completed"],
    ["overrides", "Overrides"],
    ["rate", "Override rate"],
    ["late", "Completed late"],
  ],
  [
    "Time",
    ["mean_turnaround", "Mean turnaround"],
    ["median_turnaround", "Median turnaround"],
    ["human_seconds", "Mean review"],
    ["processing_seconds", "Mean processing"],
    ["waiting_seconds", "Evidence wait · total"],
  ],
  [
    "Activity",
    ["escalations", "Escalations"],
    ["requests", "Requested"],
    ["refreshes", "Reassessments"],
  ],
] as const;
type Stats = {
  rows: Record<string, number | string | null>[];
  roster: Record<string, { name: string }>;
  sla_hours: number | null;
};
export function Performance({ api, data }: { api: Api; data: Queue }) {
  const [team, toggle] = useState(false),
    [stats, set] = useState<Stats>(),
    [error, fail] = useState(""),
    [attempt, retry] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    fail("");
    set(undefined);
    api<Stats>("/operations?team=" + team, undefined, false, {
      signal: c.signal,
    })
      .then((result) => {
        if (!c.signal.aborted) set(result);
      })
      .catch((e) => {
        if (!c.signal.aborted) fail(e.message);
      });
    return () => c.abort();
  }, [api, team, attempt]);
  return (
    <section className="panel pad workload">
      <h2>Live workload</h2>
      {data.counts[0] === 0 && <p>No matching claims.</p>}
      <dl className="work-metrics">
        {(
          [
            ["Assigned", data.assigned],
            ["Unassigned", data.unassigned],
            ["Awaiting evidence", data.waiting],
            ["Pending senior review", data.escalated],
            ["Reassessing", data.refreshing],
            [
              "Mean processing",
              data.processing_seconds == null
                ? null
                : duration(Number(data.processing_seconds)),
            ],
          ] as const
        ).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value ?? "Unavailable"}</dd>
          </div>
        ))}
      </dl>
      <div aria-live="polite">
        {Object.entries(data.activity ?? {}).map(([label, n]) => (
          <span key={label} className="badge">
            {label} · {n}
          </span>
        ))}
      </div>
      <details>
        <summary>{team ? "Team performance" : "My performance"}</summary>
        {data.senior && (
          <button
            className="ghost"
            onClick={() => {
              set(undefined);
              toggle(!team);
            }}
          >
            {team ? "My performance" : "Team performance"}
          </button>
        )}
        {error ? (
          <p role="alert">
            {error} <button onClick={() => retry(attempt + 1)}>Retry</button>
          </p>
        ) : !stats ? (
          <p role="status">Loading performance…</p>
        ) : !stats.rows.length ? (
          <p>No performance records available.</p>
        ) : (
          <>
            <p>
              {stats.sla_hours
                ? "SLA · " +
                  stats.sla_hours +
                  " hours from assessment readiness"
                : "SLA threshold not configured"}{" "}
              · Durations exclude unavailable timestamps.
            </p>
            {groups.map(([name, ...fields]) => (
              <div
                key={name}
                className="performance-grid"
                role="region"
                tabIndex={0}
                aria-label={name}
              >
                <table>
                  <caption>{name}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Officer</th>
                      {fields.map(([key, label]) => (
                        <th key={key} scope="col">
                          {label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {stats.rows.map((row) => (
                      <tr key={row.officer}>
                        <th scope="row">
                          {stats.roster[String(row.officer)]?.name ??
                            row.officer}
                        </th>
                        {fields.map(([key]) => (
                          <td key={key}>
                            {row[key] == null
                              ? "—"
                              : name === "Time"
                                ? duration(Number(row[key]))
                                : key === "rate"
                                  ? row[key] + "%"
                                  : row[key]}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </>
        )}
      </details>
    </section>
  );
}
