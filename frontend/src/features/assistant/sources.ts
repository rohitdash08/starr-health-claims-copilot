export type Fact = {
  source: string;
  text: string;
  ordinal: number | null;
  page: number | null;
  line: number | null;
};

export function groupSources(facts: Fact[]) {
  const groups = new Map<string, Fact[]>();
  for (const f of facts) {
    const key =
      f.ordinal != null && f.page != null
        ? "File " + (f.ordinal + 1) + " · Page " + f.page
        : f.source;
    const group = groups.get(key) ?? [];
    group.push(f);
    groups.set(key, group);
  }
  return [...groups];
}
