import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` proxies the API to a running `python -m formatnt --no-browser`.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": { target: "http://127.0.0.1:8765", changeOrigin: true } } },
  build: { outDir: "../formatnt/web", emptyOutDir: true, chunkSizeWarningLimit: 900 },
});
