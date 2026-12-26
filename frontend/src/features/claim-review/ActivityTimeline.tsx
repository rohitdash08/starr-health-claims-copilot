import { CircleCheck, Clock3, CircleAlert, History } from "lucide-react";
import type { Detail } from "../claims/domain";
import { activity } from "./activity";
export function ActivityTimeline({ d }: { d: Detail }) {
  if (!d.audit.length) return <p>No activity recorded.</p>;
  return (
    <ol className="activity-log" aria-label="Claim activity">
      {activity(d).map(({ title, person, role, at, status, rows }, i) => {
        const Icon =
          status === "Failed"
            ? CircleAlert
            : status === "Pending"
              ? Clock3
              : status === "Success"
                ? CircleCheck
                : History;
        return (
          <li key={i} data-state={status}>
            <Icon size={17} aria-hidden="true" />
            <strong>{title}</strong> · {status}
            <div>
              {person}
              {role && " · Current role: " + role}
            </div>
            <time dateTime={at}>
              {new Date(at).toLocaleString("en-IN", {
                timeZone: "Asia/Kolkata",
              })}{" "}
              IST
            </time>
            {rows.length > 0 && (
              <dl>
                {rows.map(([label, text]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{text}</dd>
                  </div>
                ))}
              </dl>
            )}
          </li>
        );
      })}
    </ol>
  );
}
