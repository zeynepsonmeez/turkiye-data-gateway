import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development the API runs behind nginx on :8080 (docker compose up); the dev server
// proxies to it so the app always talks to its own origin, exactly as in production.
const api = "http://localhost:8080";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/v1": api,
      "/docs": api,
      "/openapi.json": api,
      "/health": api,
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      output: {
        // MapLibre is large and changes rarely; keep it in its own long-cached chunk.
        manualChunks: { maplibre: ["maplibre-gl"] },
      },
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
