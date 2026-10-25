import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// The lab is served by the engine at /lab/ in production. In development, Vite proxies API
// calls to a locally running engine (uv run out-engine serve; override with ENGINE_URL).
// Set VITE_API_URL at build time to point a separately deployed dashboard at a remote engine.
export default defineConfig(({ mode }) => {
  const target = loadEnv(mode, ".", "").ENGINE_URL || "http://127.0.0.1:8000";
  return {
    base: "/lab/",
    plugins: [react()],
    server: { port: 5173, proxy: { "/v1": target, "/health": target } },
  };
});
