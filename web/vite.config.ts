import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";

// `npm run build` emits a single self-contained index.html. That's what an MCP
// App resource wants (one bundled HTML file), and it also just works as a static
// page. Audio stays external and is fetched at runtime.
export default defineConfig({
  plugins: [react(), viteSingleFile()],
  build: {
    outDir: "dist",
    assetsInlineLimit: 100_000_000,
  },
});
