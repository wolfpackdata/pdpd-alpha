import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { MobileApp } from "./mobile/MobileApp";
import { installMobileSurface, isMobileRoute } from "./mobile/surface";
import "./styles/tokens.css";
import "./styles/global.css";

const root = document.getElementById("root");
if (!root) {
  throw new Error("root element not found");
}

// The mobile route group (`/m`, ADR 0005) is its own surface — never a responsive collapse of the
// desktop app. When this document *is* the mobile route, install the surface interceptor (so every
// request is mobile-scoped server-side) and mount the mobile shell; the desktop app is not mounted.
const mobile = isMobileRoute();
if (mobile) {
  installMobileSurface();
}

createRoot(root).render(<StrictMode>{mobile ? <MobileApp /> : <App />}</StrictMode>);
