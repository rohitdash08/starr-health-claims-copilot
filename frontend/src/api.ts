export function connect(user: string, password: string, logout: () => void) {
  const authorization = user ? "Basic " + btoa(user + ":" + password) : null;
  return async function request<T>(
    path = "",
    body?: unknown,
    image = false,
  ): Promise<T> {
    const response = await fetch("/desk" + path, {
      method: body ? "POST" : "GET",
      credentials: user === "sample-viewer" ? "omit" : "same-origin",
      redirect: "error",
      cache: "no-store",
      headers: {
        ...(authorization ? { Authorization: authorization } : {}),
        ...(body
          ? { "Content-Type": "application/json", "X-ClaimIQ": "desk" }
          : {}),
      },
      body: JSON.stringify(body),
    });
    if (response.status === 401) {
      logout();
      throw Error("Check your officer ID and password.");
    }
    if (!response.ok)
      throw Error(
        (
          {
            409: "Duplicate claim or review conflict. Refresh the queue.",
            422: "Check identifiers, files and amounts.",
            413: "Upload too large.",
            403: "Access denied.",
          } as Record<number, string>
        )[response.status] ||
          "Service error " + response.status + ". Refresh before retrying.",
      );
    return image ? ((await response.blob()) as T) : await response.json();
  };
}
export type Api = ReturnType<typeof connect>;
export const encode = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1]);
    r.onerror = () => reject(Error("Cannot read file"));
    r.readAsDataURL(file);
  });
