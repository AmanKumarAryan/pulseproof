import { defineConfig } from "vite";
import { resolve } from "node:path";

export default defineConfig({
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
  },
  build: {
    rollupOptions: {
      input: { main: resolve(__dirname, "index.html"), app: resolve(__dirname, "app.html"), extensionTest: resolve(__dirname, "extension-test.html") },
    },
  },
});
