import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In production the SPA is served by Django: whitenoise exposes collected
// static files under STATIC_URL (/static/), so the built bundle must reference
// its assets with that prefix. In dev, the Vite server keeps the default base.
export default defineConfig({
  base: process.env.NODE_ENV === "production" ? "/static/" : "/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/admin": "http://localhost:8000",
    },
  },
  build: {
    outDir: "dist",
    sourcemap: true,
  },
});
