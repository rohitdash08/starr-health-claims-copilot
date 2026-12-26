import type { Row } from "./domain.ts";
export type Queue = {
  activity?: Record<string, number>;
  senior?: boolean;
  waiting?: number;
  escalated?: number;
  processing_seconds?: number;
  assigned?: number;
  unassigned?: number;
  refreshing?: number;
  profile?: [string, string];
  operator?: boolean;
  counts: number[];
  average: string | number | null;
  rows: Row[];
  flagged: number;
  queries: number;
  pending_checks: number;
  pending_queries: number;
  pending_flags: number;
  distribution: Record<string, number>;
  billed_total: string | null;
  payable_total: string | null;
};
export const stages = [
  "All claims",
  "Awaiting review",
  "In progress",
  "Reviewed",
  "Failed",
];
export function duration(seconds: number) {
  const n = Math.round(seconds);
  return n < 60
    ? n + "s"
    : n < 3600
      ? Math.floor(n / 60) + "m " + (n % 60) + "s"
      : Math.floor(n / 3600) + "h " + Math.floor((n % 3600) / 60) + "m";
}
export type Filters = {
  owner?: string;
  stage: number;
  decision: string;
  scope: string;
  order: string;
  source: string;
  q: string;
  page: number;
};
export const defaults = (demo: boolean): Filters => ({
  owner: "all",
  stage: 0,
  decision: "all",
  scope: "all",
  order: "newest",
  source: demo ? "sample" : "all",
  q: "",
  page: 1,
});
export function query(filters: Filters) {
  const { stage, decision, scope, order, source, q, page } = filters;
  return (
    "/queue?" +
    new URLSearchParams({
      ...(filters.owner && filters.owner !== "all"
        ? { owner: filters.owner }
        : {}),
      stage: String(stage),
      decision,
      flagged: String(scope === "flags"),
      checks: String(scope === "checks"),
      order,
      source,
      q: q.trim(),
      page: String(page),
    })
  );
}
