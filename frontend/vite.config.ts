import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development /api is proxied to the local gateway; in Azure the same path is served by API Management.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": process.env.GATEWAY_URL ?? "http://localhost:8000" } },
});
