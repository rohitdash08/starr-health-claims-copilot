import { useState, useEffect, useRef } from "react";
import { IconButton } from "../../components/ui";
import {
  RotateCw,
  Maximize,
  Minimize,
  MoveHorizontal,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import type { Api } from "../../services/api";
import { rupees, type Page } from "../claims/domain";
function Preview({
  api,
  path,
  p,
  line,
}: {
  api: Api;
  path: string;
  p: Page;
  line: number;
}) {
  const [src, set] = useState(""),
    [turn, rotate] = useState(0),
    [ratio, shape] = useState(1),
    [zoom, z] = useState(100),
    [attempt, retry] = useState(0);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let active = true,
      url = "";
    const controller = new AbortController();
    api<Blob>(path, undefined, true, { signal: controller.signal })
      .then((blob) => {
        if (active) {
          url = URL.createObjectURL(blob);
          set(url);
        }
      })
      .catch(() => {
        if (active) set("error");
      });
    return () => {
      active = false;
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, api, attempt]);
  const row = p.lines[line];
  const focus = () =>
    mark.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  useEffect(() => {
    focus();
  }, [line, zoom, turn]);
  const [full, expand] = useState(!!document.fullscreenElement),
    [failure, report] = useState("");
  const toolbar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const bar = toolbar.current!;
    function changed() {
      const enabled = document.fullscreenElement === bar.closest(".evidence");
      expand(enabled);
      if (!document.fullscreenElement)
        bar.querySelector<HTMLButtonElement>("[data-expand]")?.focus();
    }
    document.addEventListener("fullscreenchange", changed);
    return () => document.removeEventListener("fullscreenchange", changed);
  }, []);
  async function resize() {
    report("");
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await toolbar.current!.closest(".evidence")!.requestFullscreen();
    } catch {
      report(
        "Fullscreen unavailable. Try opening the claim in a supported browser.",
      );
    }
  }
  return (
    <>
      <div
        role="group"
        ref={toolbar}
        aria-label="Evidence viewer controls"
        className="viewer-tools"
      >
        <IconButton
          label="Rotate clockwise"
          onClick={() => rotate((x) => (x + 1) % 4)}
        >
          <RotateCw />
        </IconButton>
        <IconButton
          label="Zoom out"
          disabled={zoom <= 75}
          onClick={() => z(zoom - 25)}
        >
          <ZoomOut />
        </IconButton>
        <output aria-label="Zoom">{zoom}%</output>
        <IconButton
          label="Zoom in"
          disabled={zoom >= 300}
          onClick={() => z(zoom + 25)}
        >
          <ZoomIn />
        </IconButton>
        <IconButton label="Fit to width" onClick={() => z(100)}>
          <MoveHorizontal />
        </IconButton>
        <IconButton
          data-expand
          label={full ? "Exit fullscreen (Esc)" : "Fullscreen"}
          onClick={resize}
        >
          {full ? <Minimize /> : <Maximize />}
        </IconButton>
      </div>
      {failure && <p role="alert">{failure}</p>}
      <p>
        {row
          ? row.text + " · OCR confidence " + Math.round(row.confidence) + "%"
          : "Choose a field or charge to locate its source."}
      </p>
      <div className="paper">
        {src && src !== "error" ? (
          <div
            style={{
              width: zoom + "%",
              aspectRatio: String(turn % 2 ? 1 / ratio : ratio),
              position: "relative",
            }}
          >
            <div
              style={{
                width: (turn % 2 ? ratio * 100 : 100) + "%",
                position: "absolute",
                top: "50%",
                left: "50%",
                transform: "translate(-50%,-50%) rotate(" + turn * 90 + "deg)",
              }}
            >
              <img
                onLoad={(e) => {
                  shape(
                    e.currentTarget.naturalWidth /
                      e.currentTarget.naturalHeight,
                  );
                  focus();
                }}
                alt={"Document " + (p.ordinal + 1) + " page " + p.page}
                src={src}
              />
              {row && (
                <div
                  className="mark"
                  ref={mark}
                  style={{
                    left: row.box[0] * 100 + "%",
                    top: row.box[1] * 100 + "%",
                    width: (row.box[2] - row.box[0]) * 100 + "%",
                    height: (row.box[3] - row.box[1]) * 100 + "%",
                  }}
                />
              )}
            </div>
          </div>
        ) : src ? (
          <button
            className="ghost"
            onClick={() => {
              set("");
              retry((n) => n + 1);
            }}
          >
            Preview unavailable · Retry
          </button>
        ) : (
          "Loading page…"
        )}
      </div>
    </>
  );
}

function Thumbnail({
  api,
  path,
  page,
  select,
}: {
  api: Api;
  path: string;
  page: Page;
  select: () => void;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const [src, set] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let url = "";
    const observer = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      api<Blob>(path + "/" + page.ordinal + "/" + page.page, undefined, true, {
        signal: controller.signal,
      })
        .then((blob) => {
          if (!controller.signal.aborted) {
            url = URL.createObjectURL(blob);
            set(url);
          }
        })
        .catch(() => {
          /* The page button remains usable when a thumbnail fails. */
        });
    });
    if (ref.current) observer.observe(ref.current);
    return () => {
      observer.disconnect();
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [api, path, page.ordinal, page.page]);
  return (
    <button ref={ref} className="ghost" onClick={select}>
      {src && <img src={src} alt="" />}
      {page.ordinal + 1} / {page.page} {page.kind}
    </button>
  );
}
export default function Evidence({
  api,
  path,
  pages,
  idx,
  line,
  view,
}: {
  api: Api;
  path: string;
  pages: Page[];
  idx: number;
  line: number;
  view: (p: Page, line: number) => void;
}) {
  const [browse, show] = useState(false);
  const [needle, find] = useState("");
  const p = pages[idx],
    l = (n: number) => view(p, n),
    i = (n: number) => view(pages[n], -1);
  return (
    <section className="panel pad evidence">
      {p ? (
        <>
          <button
            className="link back-review"
            onClick={() =>
              document
                .querySelector<HTMLButtonElement>(
                  ".detail-tabs [aria-pressed=true]",
                )
                ?.focus()
            }
          >
            Back to review
          </button>
          <header className="sourcebar">
            <h2>Source evidence</h2>
            <aside>
              <button
                className="ghost"
                aria-label="Previous page"
                disabled={!idx}
                onClick={() => view(pages[idx - 1], -1)}
              >
                ‹
              </button>
              <span>
                {idx + 1} / {pages.length}
              </span>
              <button
                className="ghost"
                aria-label="Next page"
                disabled={idx >= pages.length - 1}
                onClick={() => view(pages[idx + 1], -1)}
              >
                ›
              </button>
            </aside>
          </header>
          <select
            aria-label="Source page"
            value={idx}
            onChange={(e) => {
              i(Number(e.target.value));
            }}
          >
            {pages.map((x, n) => (
              <option key={n} value={n}>
                File {x.ordinal + 1} · {x.kind} · page {x.page}
              </option>
            ))}
          </select>
          {pages.length > 1 && (
            <details onToggle={(e) => show(e.currentTarget.open)}>
              <summary>Browse {pages.length} pages</summary>
              {browse && (
                <div className="thumbnails">
                  {pages.map((page, n) => (
                    <Thumbnail
                      api={api}
                      path={path}
                      page={page}
                      key={n}
                      select={() => i(n)}
                    />
                  ))}
                </div>
              )}
            </details>
          )}
          {p.amount_review && (
            <div className="notice">
              <b>Conflicting OCR amounts</b>
              <p>
                Original {rupees(p.amount_review.original)} · Provisional{" "}
                {rupees(p.amount_review.candidate)}. Check the printed amount
                before recording a decision.
              </p>
              {p.amount_review.reads.map((read, n) => (
                <p key={n}>
                  {read.text} · {Math.round(read.confidence)}% OCR confidence
                </p>
              ))}
              <button onClick={() => l(p.amount_review!.line)}>
                Show original line
              </button>
            </div>
          )}
          <Preview
            key={idx}
            api={api}
            path={path + "/" + p.ordinal + "/" + p.page}
            p={p}
            line={line}
          />
          <details>
            <summary>OCR transcript</summary>
            <input
              type="search"
              aria-label="Search transcript"
              placeholder="Find text on this page"
              value={needle}
              onChange={(e) => find(e.target.value)}
            />
            {!p.lines.some((x) =>
              x.text.toLowerCase().includes(needle.trim().toLowerCase()),
            ) && <p>No matching text on this page.</p>}
            {p.lines.map(
              (x, n) =>
                x.text.toLowerCase().includes(needle.trim().toLowerCase()) && (
                  <button className="link" key={n} onClick={() => l(n)}>
                    {x.text}
                  </button>
                ),
            )}
          </details>
        </>
      ) : (
        <p>No preview available</p>
      )}
    </section>
  );
}
