import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    // Allow Cloudflare quick-tunnel hostnames (docker compose --profile tunnel up).
    allowedHosts: [".trycloudflare.com"],
  },
});
