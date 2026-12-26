import {
  ArrowRight,
  BookOpenCheck,
  FileScan,
  ShieldCheck,
  MessagesSquare,
  ClipboardCheck,
} from "lucide-react";
import { brand } from "../../components/ui";
import { useState } from "react";
const workflow = [
  {
    icon: FileScan,
    title: "Extract document evidence",
    copy: "Locate patient details, dates and itemised charges on the original pages.",
  },
  {
    icon: BookOpenCheck,
    title: "Apply policy terms",
    copy: "Trace each deduction to the policy wording and check the recommended amount.",
  },
  {
    icon: ShieldCheck,
    title: "Investigate discrepancies",
    copy: "Compare identities, detect duplicate bills and reconcile totals.",
  },
  {
    icon: MessagesSquare,
    title: "Ask about the evidence",
    copy: "Explore AI explanations and follow the sources for this claim.",
  },
  {
    icon: ClipboardCheck,
    title: "Record an officer decision",
    copy: "Approve or override the recommendation with a reason and an audit record.",
  },
];
export default function Landing({
  samples,
  explore,
}: {
  samples: boolean;
  explore: React.ReactNode;
}) {
  const [active, change] = useState(0);
  return (
    <main className="landing">
      <header>
        {brand}
        <a href="#/signin">
          Officer sign in <ArrowRight />
        </a>
      </header>
      <div className="hero">
        <section>
          <small>HEALTH INSURANCE • CLAIMS REVIEW</small>
          <h1>
            Review health claims <em>with confidence.</em>
          </h1>
          <p>
            From hospital documents to an evidence-backed recommendation,
            ClaimIQ helps claims officers verify every amount, investigate
            discrepancies and make informed decisions.
          </p>
          <div className="actions">
            {explore}
            <a className={samples ? "cta secondary" : "cta"} href="#/signin">
              Officer sign in <ArrowRight />
            </a>
          </div>
          {samples && (
            <p className="caption">
              No account required to explore synthetic claims.
            </p>
          )}
        </section>
        <section className="workflow panel">
          <small>THE CLAIM REVIEW WORKFLOW</small>
          <div className="example">
            <small>ILLUSTRATIVE BILL &middot; SYNTHETIC</small>
            <div>
              Hospital services <b>INR 9,500.00</b>
            </div>
            <div>
              Personal purchases <b>INR 500.00</b>
            </div>
            <p aria-live="polite">
              {
                [
                  "Extracted bill total from page 1: INR 10,000.00",
                  "Example exclusion: INR 500.00 for personal purchases.",
                  "Check that both charges add up to the printed total.",
                  "Which item was excluded? Inspect the second charge on page 1.",
                  "Review the remaining INR 9,500.00 against the policy before deciding.",
                ][active]
              }
            </p>
          </div>
          {workflow.map(({ title, copy, icon: Icon }, i) => (
            <button
              key={title}
              className="tour"
              aria-pressed={i === active}
              onClick={() => change(i)}
            >
              <Icon />
              <span>
                {title}
                {i === active && <p>{copy}</p>}
              </span>
            </button>
          ))}
        </section>
      </div>
      <footer>
        <b>ClaimIQ</b>
        <span>
          Demonstration claims use synthetic documents. Only authorized officers
          can record decisions.
        </span>
      </footer>
    </main>
  );
}
