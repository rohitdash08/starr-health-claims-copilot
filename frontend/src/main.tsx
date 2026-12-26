import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/manrope";
import "./styles/tokens.css";
import "./styles/globals.css";
import "./styles/workbench.css";
import "./styles/compact.css";
import { App } from "./app/App";
import { Boundary } from "./components/ui";

createRoot(document.getElementById("root")!).render(
  <Boundary title="Opening ClaimIQ">
    <App />
  </Boundary>,
);
