import { useRef, useState, useEffect } from "react";
import type { Api } from "../../services/api";
type Location = {
  digest: string;
  page?: number;
  highlighted?: boolean;
  preview?: string;
  quote?: string;
};
export function Original({
  api,
  path,
  index,
  revision,
}: {
  api: Api;
  path: string;
  index: number;
  revision: number;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [zoom, scale] = useState(100),
    [preview, show] = useState("");
  const [info, set] = useState<Location>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false),
    [url, link] = useState("");
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  useEffect(() => {
    if (!info?.preview) return;
    const src = URL.createObjectURL(
      new Blob([Uint8Array.from(atob(info.preview), (x) => x.charCodeAt(0))], {
        type: "image/png",
      }),
    );
    show(src);
    return () => URL.revokeObjectURL(src);
  }, [info]);
  async function load() {
    const route = path + "/original?index=" + index + "&revision=" + revision;
    wait(true);
    fail("");
    try {
      const ref = await api<Location>(route);
      set(ref);
      const blob = await api<Blob>(
        route + "&file=true&digest=" + ref.digest,
        undefined,
        true,
      );
      link(URL.createObjectURL(blob));
    } catch {
      fail("Verified original unavailable. Check the private policy archive.");
    } finally {
      wait(false);
    }
  }
  return (
    <>
      {!url && (
        <button disabled={busy} onClick={() => void load()}>
          {busy ? "Checking source…" : "View original policy"}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {info && (
        <>
          {url && (
            <a
              href={url + (info.page ? "#page=" + info.page : "")}
              target="_blank"
              rel="noopener noreferrer"
            >
              Open original PDF {info.page && "· Page " + info.page}
            </a>
          )}
          {info.quote && <blockquote>Verified text · {info.quote}</blockquote>}
          <details>
            <summary>Source digest</summary>
            <code style={{ overflowWrap: "anywhere" }}>{info.digest}</code>
          </details>
          {preview && !info.highlighted && (
            <p>Clause heading located. Exact highlighting unavailable.</p>
          )}
          {preview ? (
            <>
              {" "}
              <button
                className="ghost"
                onClick={() => dialog.current?.showModal()}
              >
                Fullscreen page
              </button>
              <dialog
                ref={dialog}
                aria-label="Policy evidence"
                style={{
                  width: "96vw",
                  height: "94dvh",
                  maxWidth: "none",
                  maxHeight: "none",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    gap: 8,
                    position: "sticky",
                    top: 0,
                    background: "white",
                    flexWrap: "wrap",
                  }}
                >
                  <button onClick={() => scale(Math.max(50, zoom - 25))}>
                    Zoom out
                  </button>
                  <button onClick={() => scale(100)}>Fit width</button>
                  <button onClick={() => scale(Math.min(350, zoom + 25))}>
                    Zoom in
                  </button>
                  <button onClick={() => dialog.current?.close()}>
                    Close · Esc
                  </button>
                </div>
                <img
                  style={{ width: zoom + "%", maxWidth: "none" }}
                  alt="Verified policy text"
                  src={preview}
                />
              </dialog>
              <a
                href={url + "#page=" + info.page}
                target="_blank"
                rel="noopener noreferrer"
              >
                <img
                  style={{ width: "100%" }}
                  alt={
                    info.highlighted
                      ? "Original page with verified wording highlighted"
                      : "Original policy page"
                  }
                  src={preview}
                />
              </a>
            </>
          ) : (
            <p>
              {info.page
                ? "Exact highlighting unavailable. Verify on the original page."
                : "Clause location unverified. Search the original PDF."}
            </p>
          )}
        </>
      )}
    </>
  );
}
