import { useState } from "react";
import { ArrowLeft, ArrowRight, Eye, EyeOff, ShieldCheck } from "lucide-react";
import { brand } from "../../components/ui";
import { connect } from "../../services/api";
export default function Login({
  samples,
  explore,
  success,
}: {
  samples: boolean;
  explore: React.ReactNode;
  success: () => void;
}) {
  const [error, report] = useState("");

  const [busy, wait] = useState(false);
  const [shown, reveal] = useState(false);
  return (
    <main className="login">
      <section>
        {brand}
        <div>
          <small>STARR HEALTH • OPERATIONS</small>
          <h1>Officer workspace</h1>
          <p>
            Review documents, check deductions and record your decision with the
            complete claim in view.
          </p>
        </div>
        <aside>
          <ShieldCheck /> Authorized officers only
        </aside>
      </section>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          const data = new FormData(e.currentTarget);
          const user = String(data.get("user")).trim(),
            password = String(data.get("password"));
          if (
            !user ||
            user.includes(":") ||
            !/^[ -~]+$/.test(user + password)
          ) {
            report(
              "Enter a valid officer ID and password using standard keyboard characters.",
            );
            return;
          }
          wait(true);

          try {
            await connect(user, password, () => {})("/session", {});
            success();
          } catch (e) {
            report(
              e instanceof TypeError
                ? "Could not connect. Check your network and try again."
                : (e as Error).message,
            );
          } finally {
            wait(false);
          }
        }}
      >
        <a href="#/" className="back">
          <ArrowLeft /> Back to ClaimIQ
        </a>
        <h1>Officer sign in</h1>
        <p>Use your assigned officer credentials.</p>
        <label>
          Officer ID
          <input
            required
            name="user"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
          />
        </label>
        <label htmlFor="password">Password</label>
        <div className="password">
          <input
            required
            id="password"
            name="password"
            type={shown ? "text" : "password"}
            autoComplete="current-password"
          />
          <button
            type="button"
            className="ghost"
            aria-label={shown ? "Hide password" : "Show password"}
            aria-pressed={shown}
            onClick={() => reveal(!shown)}
          >
            {shown ? <EyeOff /> : <Eye />}
          </button>
        </div>
        {error && <p role="alert">{error}</p>}
        <button disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
          <ArrowRight />
        </button>
        {samples && (
          <div className="entry">
            <p>Looking for the read-only demonstration?</p>
            {explore}
          </div>
        )}
      </form>
    </main>
  );
}
