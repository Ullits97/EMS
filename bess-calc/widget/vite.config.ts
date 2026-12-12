import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import cssInjectedByJsPlugin from "vite-plugin-css-injected-by-js";

// Single embeddable IIFE bundle: dist/widget.js (CSS injected by JS).
export default defineConfig({
  plugins: [react(), cssInjectedByJsPlugin()],
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
  // Escape non-ASCII in the bundle (e.g. U+FFFD used by the Eloverblik
  // parser) so the file survives tools that reject a literal U+FFFD.
  esbuild: { charset: "ascii" },
  build: {
    lib: {
      entry: "src/main.tsx",
      name: "BessCalcWidget",
      formats: ["iife"],
      fileName: () => "widget.js",
    },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
      },
    },
  },
});
