import { Layers } from "lucide-react";
export const brand = (
  <div className="brand">
    <Layers aria-hidden="true" />
    ClaimIQ
  </div>
);
export function Loading({ title }: { title: string }) {
  return (
    <section className="loading" role="status" aria-live="polite">
      <div>
        {brand}
        <p>{title}</p>
        <progress aria-label={title} />
      </div>
      <div className="skeleton" aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
      </div>
    </section>
  );
}
export function Recommendation({ value }: { value: string | null }) {
  return value ? (
    <span className={"recommend " + value}>{readable(value)}</span>
  ) : (
    <>—</>
  );
}

import {
  Component,
  Suspense,
  type ReactNode,
  type ButtonHTMLAttributes,
} from "react";
import { readable, rupees } from "../features/claims/domain";
import { X } from "lucide-react";
export function Amount({ value }: { value: Parameters<typeof rupees>[0] }) {
  return <span className="amount">{rupees(value)}</span>;
}
export function Status({
  code,
  children,
}: {
  code: number;
  children: ReactNode;
}) {
  return <span className={"badge state-" + code}>{children}</span>;
}
export function Alert({ children }: { children: ReactNode }) {
  return <div role="alert">{children}</div>;
}
export function IconButton({
  label,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      className="ghost"
      title={label}
      aria-label={label}
      {...props}
    />
  );
}
export function Modal({
  title,
  busy,
  close,
  children,
}: {
  title: string;
  busy: boolean;
  close: () => void;
  children: ReactNode;
}) {
  return (
    <dialog
      aria-label={title}
      className="intake"
      ref={(node) => {
        if (node && !node.open) node.showModal();
      }}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <header>
        <h2>{title}</h2>
        <IconButton disabled={busy} label="Close" onClick={close}>
          <X />
        </IconButton>
      </header>
      {children}
    </dialog>
  );
}
export class Boundary extends Component<{
  title: string;
  children: ReactNode;
}> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <Alert>
        Unable to open this section. Check your connection or reload for the
        latest version. Unsaved edits will be lost.{" "}
        <button onClick={() => location.reload()}>Reload</button>
      </Alert>
    ) : (
      <Suspense fallback={<Loading title={this.props.title} />}>
        {this.props.children}
      </Suspense>
    );
  }
}
