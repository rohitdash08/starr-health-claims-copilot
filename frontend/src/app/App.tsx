import { ActionDialog } from "../components/ActionDialog";
import { lazy, useState, useEffect } from "react";
import { Loading, brand, Boundary } from "../components/ui";
import { jobFromHash } from "../features/claims/domain";
import { connect, type Api } from "../services/api";
const Workspace = lazy(() => import("./Workspace"));
const Landing = lazy(() => import("../features/landing/Landing"));
const Login = lazy(() => import("../features/authentication/Login"));
type Access = { api: Api; user: string };
function accessRoute(area: string) {
  const job = jobFromHash(location.hash);
  return (
    "#/" +
    area +
    (job ? "/" + job : location.hash.split("/")[2] === "queue" ? "/queue" : "")
  );
}
export function App() {
  const [route, navigate] = useState(location.hash.split("/")[1] || "");
  const [access, setAccess] = useState<Access>();
  const [pending, loading] = useState(true);
  const [samples, enable] = useState(false);
  const [retry, attempt] = useState(0);
  const [unavailable, failed] = useState(false);
  const [logoutError, showError] = useState(false);
  function leave() {
    loading(true);
    setAccess(undefined);
    location.replace(accessRoute("signin"));
  }
  async function signOut(retrying = false) {
    if (access?.user !== "sample-viewer") {
      try {
        await access?.api("/logout", {});
      } catch {
        if (retrying)
          throw Error(
            "Sign out failed. Check your connection and retry before leaving this device.",
          );
        showError(true);
        return;
      }
    }
    loading(true);
    setAccess(undefined);
    location.hash = "/";
  }
  useEffect(() => {
    const change = () => {
      const next = location.hash.split("/")[1] || "";
      if (next !== route) {
        loading(true);
        navigate(next);
      }
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, [route]);
  useEffect(() => {
    let active = true;
    loading(true);

    failed(false);

    const endSession = () => {
      if (active) leave();
    };
    const api = connect("", "", endSession);
    void (async () => {
      try {
        if (route !== "sample") {
          const response = await fetch("/desk/session", {
            signal: AbortSignal.timeout(12000),
            cache: "no-store",
            credentials: "same-origin",
          });
          if (!response.ok && response.status !== 401) throw Error();
          const user = response.ok ? (await response.json()).user : null;
          if (!active) return;
          if (user) {
            setAccess({ api, user });
            if (route !== "desk") location.replace(accessRoute("desk"));
            return;
          }
        }
        const caps = await api<{ samples: boolean }>("/capabilities");
        if (!active) return;
        if (!active) return;
        enable(caps.samples === true);
        if (route === "sample" && caps.samples === true) {
          setAccess({
            user: "sample-viewer",
            api: connect("sample-viewer", "", endSession),
          });
        } else {
          setAccess(undefined);
          if (route === "desk") location.replace(accessRoute("signin"));
          if (route === "sample") location.replace("#/");
        }
      } catch {
        if (active) {
          setAccess(undefined);
          failed(true);
        }
      } finally {
        if (active) loading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [route, retry]);
  if (pending) return <Loading title="Checking workspace access…" />;
  if (unavailable)
    return (
      <main className="offline">
        {brand}
        <h1>Workspace temporarily unavailable</h1>
        <p role="alert">
          Check your connection and try again. Your claims have not been
          changed.
        </p>
        <button onClick={() => attempt((v) => v + 1)}>Retry</button>
      </main>
    );
  if (access)
    return (
      <Boundary title="Opening workspace">
        <Workspace
          key={access.user}
          {...access}
          logout={() => void signOut()}
        />
        {logoutError && (
          <ActionDialog
            title="Sign out failed"
            action="Retry sign out"
            submit={() => signOut(true)}
            close={() => showError(false)}
          >
            Your session may still be active. Check your connection and retry
            before leaving this device.
          </ActionDialog>
        )}
      </Boundary>
    );
  const explore = samples && (
    <a className="cta" href="#/sample">
      Explore sample claims
    </a>
  );
  return route === "signin" ? (
    <Login
      samples={samples}
      explore={explore}
      success={() => location.replace(accessRoute("desk"))}
    />
  ) : (
    <Landing samples={samples} explore={explore} />
  );
}
