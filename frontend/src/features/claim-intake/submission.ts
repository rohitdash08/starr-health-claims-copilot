import { checkFiles } from "../claims/domain.ts";
import { encode } from "../../services/api.ts";
export type Information = {
  claim: string;
  policy: string;
  network: "" | "yes" | "no" | "unknown";
};
export function validate(info: Information) {
  for (const [name, value] of [
    ["claim ID", info.claim],
    ["policy number", info.policy],
  ]) {
    if (
      !value.trim() ||
      value.trim().length > 128 ||
      /[\u0000-\u001f]/.test(value.trim())
    )
      throw Error("Enter a valid " + name + " (1–128 characters).");
  }
  if (!info.network) throw Error("Select the hospital network status.");
}
export type DocumentFile = { file: File; digest: string };
export async function addFiles(current: DocumentFile[], added: File[]) {
  if (!added.length) return current;
  const files = [...current];
  checkFiles([...current.map((x) => x.file), ...added]);
  for (const file of added) {
    const data = await file.arrayBuffer();
    const bytes = new Uint8Array(data);
    const magic: Record<string, number[]> = {
      "application/pdf": [37, 80, 68, 70, 45],
      "image/jpeg": [255, 216, 255],
      "image/png": [137, 80, 78, 71, 13, 10, 26, 10],
    };
    if (!magic[file.type]?.every((x, i) => bytes[i] === x))
      throw Error(
        "The contents of " + file.name + " do not match its file type.",
      );
    const digest = Array.from(
      new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
      (n) => n.toString(16).padStart(2, "0"),
    ).join("");
    if (files.some((x) => x.digest === digest))
      throw Error(
        "Duplicate document: " +
          file.name +
          ". Select each document only once.",
      );
    files.push({ file, digest });
  }
  return files;
}
export async function submission(
  info: Information,
  files: DocumentFile[],
  read = encode,
) {
  validate(info);
  checkFiles(files.map((f) => f.file));
  return {
    claim_id: info.claim.trim(),
    policy_number: info.policy.trim(),
    network: info.network === "unknown" ? null : info.network === "yes",
    files: await Promise.all(files.map((x) => read(x.file))),
  };
}
export function processingLabel(status: string, stage?: string) {
  if (status === "ready") return "Ready for officer review";
  if (status === "failed") return "Processing failed";
  return status === "queued" || stage === "queued"
    ? "Queued for assessment"
    : "Processing documents and policy evidence";
}
