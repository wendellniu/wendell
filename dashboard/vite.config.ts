import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig, loadEnv } from "vite";

const backendTarget =
  loadEnv(process.env.NODE_ENV ?? "development", process.cwd(), "").VITE_BACKEND_ORIGIN ?? "http://127.0.0.1:8000";
const paperBackendTarget =
  loadEnv(process.env.NODE_ENV ?? "development", process.cwd(), "").VITE_PAPER_BACKEND_ORIGIN ?? "http://127.0.0.1:41010";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      "/api/v1": {
        target: backendTarget,
        changeOrigin: true,
      },
      "/paper": {
        target: paperBackendTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/paper/, ""),
      },
      "/health": {
        target: backendTarget,
        changeOrigin: true,
      },
    },
  },
  preview: {
    proxy: {
      "/api/v1": {
        target: backendTarget,
        changeOrigin: true,
      },
      "/paper": {
        target: paperBackendTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/paper/, ""),
      },
      "/health": {
        target: backendTarget,
        changeOrigin: true,
      },
    },
  },
});
