/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The backend serves the built SPA from FastAPI (one process per instance serves app + API).
// In dev, Vite serves the SPA with hot reload and proxies the API surface to the running
// pdpd instance so the two behave identically to production. The default target is the
// production launcher's app port (spec 07 §2: prod 8776); override with PDPD_DEV_PROXY.
const proxyTarget = process.env.PDPD_DEV_PROXY ?? "http://127.0.0.1:8776";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/health": proxyTarget,
      "/auth": proxyTarget,
    },
  },
  build: {
    // Emitted into frontend/dist; app/spa.py mounts this directory when present.
    outDir: "dist",
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
