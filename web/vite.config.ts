import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vitest/config";

// The dev server proxies /api to a locally running API (uvicorn on 8000).
export default defineConfig({
  plugins: [svelte()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: { "/api": process.env.LECTERN_API ?? "http://127.0.0.1:8000" },
  },
  preview: { host: "127.0.0.1" },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
