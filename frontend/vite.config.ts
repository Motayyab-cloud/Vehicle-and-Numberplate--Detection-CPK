import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev: the browser talks only to Vite (:5173); /api (REST, MJPEG and WebSocket) is proxied
// to the FastAPI backend, so there is no CORS. Prod: FastAPI serves dist/ on :8080.
const backend = process.env.KST_BACKEND ?? "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  server: {
    port: 5173,
    proxy: { "/api": { target: backend, ws: true, changeOrigin: true } },
  },
  build: { chunkSizeWarningLimit: 900 },
});
