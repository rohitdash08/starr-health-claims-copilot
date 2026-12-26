import { paise, rupees, type Detail } from "../claims/domain";
type Ledger = NonNullable<Detail["assessment"]>["ledger"];
type Item = Ledger[number];
const key = (x: Item) => [x.ordinal, x.page, x.line, x.label].join("|");
export function LineChanges({
  before,
  after,
}: {
  before?: Ledger;
  after?: Ledger;
}) {
  if (!before || !after) return <p>Historical line evidence unavailable.</p>;
  const old = new Map(before.map((x) => [key(x), x])),
    current = new Map(after.map((x) => [key(x), x]));
  const changes = [...new Set([...old.keys(), ...current.keys()])].flatMap(
    (id) => {
      const a = old.get(id),
        b = current.get(id),
        row = (a ?? b)!;
      const delta = paise(b?.payable ?? 0) - paise(a?.payable ?? 0);
      if (
        a &&
        b &&
        !delta &&
        a.billed === b.billed &&
        a.reason === b.reason &&
        String(a.clauses) === String(b.clauses)
      )
        return [];
      return [
        <article key={id}>
          <strong>
            {row.label} · {a && b ? "Changed" : a ? "Removed" : "Added"} ·{" "}
            {rupees(delta / 100)}
          </strong>
          <small>
            File {row.ordinal + 1} · Page {row.page} · Line {row.line + 1}
          </small>
          {[a, b].map(
            (entry, i) =>
              entry && (
                <p key={i}>
                  {i ? "Updated" : "Previous"} · Billed {rupees(entry.billed)} ·
                  Payable {rupees(entry.payable)} ·{" "}
                  {entry.reason || "Reason unavailable"}{" "}
                  {entry.clauses?.map((x) => "§" + x).join(", ")}
                </p>
              ),
          )}
        </article>,
      ];
    },
  );
  return changes.length ? (
    <details>
      <summary>Financial line changes ({changes.length})</summary>
      {changes}
    </details>
  ) : (
    <p>No financial line changes.</p>
  );
}
