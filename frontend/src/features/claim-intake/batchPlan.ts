import { checkFiles } from "../claims/domain.ts";
export type BatchItem = {
  claim_id: string;
  policy_number: string;
  network: boolean;
  files: File[];
};
export function planBatch(
  raw: unknown,
  files: Map<string, File>,
  fallback: boolean | undefined,
): BatchItem[] {
  if (!Array.isArray(raw) || !raw.length || raw.length > 100)
    throw Error("Select an index of 1–100 claims.");
  const seen = new Set<string>();
  return raw.map((item, i) => {
    const id = item?.claim_id;
    if (
      typeof id !== "string" ||
      !/^[a-z0-9_-]{1,100}$/i.test(id) ||
      id.startsWith("sample-") ||
      seen.has(id)
    )
      throw Error("Invalid, reserved or duplicate claim ID at row " + (i + 1));
    seen.add(id);
    const network = item.network ?? fallback;
    if (typeof network !== "boolean")
      throw Error("Select network status for rows without one.");
    if (
      typeof item.policy_number !== "string" ||
      !item.policy_number.trim() ||
      item.policy_number.length > 128 ||
      !Array.isArray(item.files) ||
      item.files.length > 64
    )
      throw Error("Check policy and files for " + id);
    const docs = item.files.map((name: unknown) => {
      if (
        typeof name !== "string" ||
        !/^[-a-zA-Z0-9_ .]+\.(pdf|png|jpe?g)$/i.test(name)
      )
        throw Error("Invalid filename for " + id);
      const file = files.get("claims/" + id + "/" + name);
      if (!file) throw Error("Missing file for " + id + ": " + name);
      return file;
    });
    checkFiles(docs);
    return {
      claim_id: id,
      policy_number: item.policy_number.trim(),
      network,
      files: docs,
    };
  });
}
