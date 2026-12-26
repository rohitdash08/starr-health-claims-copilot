export type Options = {
  signal?: AbortSignal;
  progress?: (sent: number, total: number) => void;
};
export class RequestError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}
function failure(status: number, upload: boolean) {
  const messages: Record<number, string> = {
    401: "Your session expired. Sign in again.",
    429: "Assistant or desk busy. Wait five seconds before retrying.",
    503: "Service unavailable. Retry in five seconds.",
    403: "You do not have permission to perform this action.",
    409: upload
      ? "Claim ID already exists. Search the queue before trying a different ID."
      : "Review conflict. Refresh the claim and check its status.",
    413: "Document limit exceeded. Use up to 20 MiB per file and 80 MiB in total.",
    422: upload
      ? "Check the claim and policy numbers. Use readable JPEG, PNG or unencrypted PDF files, up to 100 pages and 32 megapixels per image."
      : "Check identifiers, files and amounts.",
    502: upload
      ? "Document receipt could not be confirmed. Check the queue before retrying."
      : "The service is temporarily unavailable.",
  };
  return new RequestError(
    status,
    messages[status] ||
      "Service unavailable. Check the latest status before retrying.",
  );
}
function sendUpload(body: string, progress: NonNullable<Options["progress"]>) {
  return new Promise<Response>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/desk");
    xhr.timeout = 180000;
    xhr.setRequestHeader("X-ClaimIQ", "desk");
    xhr.setRequestHeader("Content-Type", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) progress(e.loaded, e.total);
    };
    xhr.onload = () =>
      resolve(new Response(xhr.responseText, { status: xhr.status }));
    xhr.onerror = xhr.ontimeout = xhr.onabort = () => reject(failure(0, true));
    xhr.send(body);
  });
}
export function connect(user: string, password: string, logout: () => void) {
  const authorization = user ? "Basic " + btoa(user + ":" + password) : null;
  return async function request<T>(
    path = "",
    body?: unknown,
    image = false,
    options: Options = {},
  ): Promise<T> {
    const upload = path === "" && !!body;
    const encoded = JSON.stringify(body);
    let response: Response;
    try {
      response =
        upload && options.progress && !authorization
          ? await sendUpload(encoded, options.progress)
          : await fetch("/desk" + path, {
              method: body ? "POST" : "GET",
              credentials: user === "sample-viewer" ? "omit" : "same-origin",
              redirect: "error",
              cache: "no-store",
              signal: body
                ? options.signal
                : AbortSignal.any([
                    AbortSignal.timeout(image ? 90000 : 30000),
                    ...(options.signal ? [options.signal] : []),
                  ]),
              headers: {
                ...(authorization ? { Authorization: authorization } : {}),
                ...(body
                  ? { "Content-Type": "application/json", "X-ClaimIQ": "desk" }
                  : {}),
              },
              body: encoded,
            });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw failure(0, upload);
    }
    if (response.status === 401) {
      if (path === "/session" && body)
        throw new RequestError(401, "Check your officer ID and password.");
      logout();
    }
    if (!response.ok && path === "/reassess" && response.status === 409) {
      const reason = (await response.json().catch(() => null))?.detail;
      if (
        typeof reason === "string" &&
        /duplicate|evidence|assignment/i.test(reason)
      )
        throw new RequestError(
          409,
          reason + ". Refresh the claim before retrying.",
        );
    }
    if (!response.ok) throw failure(response.status, upload);
    return image ? ((await response.blob()) as T) : await response.json();
  };
}
export type Api = ReturnType<typeof connect>;
export const encode = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () =>
      reject(Error("Cannot read the file. Reselect it and retry."));
    reader.readAsDataURL(file);
  });
