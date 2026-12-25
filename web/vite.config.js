import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // The page asks for /api/markets, and Vite passes it to FastAPI as /markets.
      // The browser only ever talks to one address, so it has no reason to block the request.
      "/api": {
        target: "http://127.0.0.1:8001",
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
