import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";

// Builds the MCP App view: mcp-app.html -> dist-mcp/mcp-app.html, a single
// self-contained file the Python MCP server serves as its UI resource. Audio
// arrives inline as data URIs from the server, so nothing is fetched at runtime
// and no CSP domains are needed.
export default defineConfig({
  plugins: [react(), viteSingleFile()],
  build: {
    outDir: "dist-mcp",
    emptyOutDir: true,
    assetsInlineLimit: 100_000_000,
    rollupOptions: {
      input: "mcp-app.html",
    },
  },
});
