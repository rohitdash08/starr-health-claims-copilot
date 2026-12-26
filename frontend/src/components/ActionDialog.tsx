import {
  useRef,
  useState,
  useLayoutEffect,
  useId,
  type ReactNode,
} from "react";
import { Alert } from "./ui";
import { RequestError } from "../services/api";

export function ActionDialog({
  title,
  action,
  children,
  close,
  submit,
  conflict,
}: {
  title: string;
  action: string;
  children: ReactNode;
  close: () => void;
  submit: () => Promise<unknown>;
  conflict?: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null),
    guard = useRef(false),
    id = useId();
  const [busy, wait] = useState(false),
    [error, report] = useState(""),
    [stale, lock] = useState(false);
  useLayoutEffect(() => {
    const node = ref.current!,
      before = document.activeElement;
    node.showModal();
    node.querySelector("button")?.focus();
    return () => {
      node.close();
      if (before instanceof HTMLElement && before.isConnected)
        before.focus({ preventScroll: true });
    };
  }, []);
  async function approve() {
    if (guard.current || stale) return;
    guard.current = true;
    wait(true);
    report("");
    try {
      await submit();
      close();
    } catch (e) {
      if (e instanceof RequestError && e.status === 409 && conflict) {
        lock(true);
        report(
          "This claim changed. Refresh to check its owner and revision before continuing.",
        );
      } else
        report(
          (e as Error).message ||
            "Unable to save. Check your connection and try again.",
        );
      guard.current = false;
      wait(false);
    }
  }
  return (
    <dialog
      className="action-dialog"
      ref={ref}
      aria-labelledby={id}
      aria-describedby={id + "-body"}
      onKeyDown={(e) => {
        if (e.key !== "Tab") return;
        const buttons =
          e.currentTarget.querySelectorAll<HTMLButtonElement>("button:enabled");
        const first = buttons[0],
          last = buttons[buttons.length - 1];
        if (!first) {
          e.preventDefault();
          return;
        }
        if (document.activeElement === (e.shiftKey ? first : last)) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
      }}
      onCancel={(e) => {
        e.preventDefault();
        if (!guard.current) close();
      }}
    >
      <h2 id={id}>{title}</h2>
      <div id={id + "-body"}>{children}</div>
      {error && <Alert>{error}</Alert>}
      <footer>
        <button type="button" className="ghost" disabled={busy} onClick={close}>
          Cancel
        </button>
        {stale ? (
          <button
            type="button"
            onClick={() => {
              close();
              conflict?.();
            }}
          >
            Refresh claim
          </button>
        ) : (
          <button
            type="button"
            aria-busy={busy}
            disabled={busy}
            onClick={() => void approve()}
          >
            {busy ? "Working…" : action}
          </button>
        )}
      </footer>
    </dialog>
  );
}
