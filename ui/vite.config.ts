import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the UI on :5173 and forwards API + WebSocket calls to the hub on :8123.
// `npm run build` writes ui/dist, which the hub serves itself at http://<pc>:8123.
const hub = process.env.HUB_URL ?? "http://localhost:8123";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    proxy: { "/api": { target: hub, ws: true, changeOrigin: true } },
  },
});
