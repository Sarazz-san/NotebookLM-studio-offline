import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({ registerType: "autoUpdate", includeAssets: ["favicon.svg"], manifest: {
      name: "NotebookLM Studio Offline", short_name: "Studio Offline", start_url: "/", display: "standalone",
      theme_color: "#0b1020", background_color: "#0b1020", icons: []
    } })
  ],
  server: { proxy: { "/api": "http://127.0.0.1:8765", "/library": "http://127.0.0.1:8765" } }
});
