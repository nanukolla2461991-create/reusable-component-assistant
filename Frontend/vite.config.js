import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const api = { "/api": "http://127.0.0.1:8000" };

export default defineConfig({
  plugins: [react()],
  // Development: npm run dev -> http://localhost:5173
  server: {
    port: 5173,
    proxy: api,
  },
  // Sharing: npm run build, then npm run preview -> http://localhost:4173 (point the tunnel here).
  // Serves the built app only (no source files); accepts Cloudflare quick-tunnel addresses.
  preview: {
    port: 4173,
    strictPort: true,
    proxy: api,
    allowedHosts: [".trycloudflare.com"],
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.js"],
  },
});
