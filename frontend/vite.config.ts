/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

// In dev, /api is proxied to the FastAPI backend (default 127.0.0.1:8000).
// Override with VITE_BACKEND_URL. The frontend never talks to Ollama directly.
const backend = process.env.VITE_BACKEND_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  server: { port: 5173, proxy: { "/api": { target: backend, changeOrigin: false } } },
  test: { environment: "jsdom", globals: true, setupFiles: ["src/test/setup.ts"] },
});
