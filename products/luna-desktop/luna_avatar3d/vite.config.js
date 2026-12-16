import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  root: ".",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
    target: "es2022",
    assetsInlineLimit: 10485760,
    rollupOptions: {
      output: {
        // The app is served from a local file URL with local-file access disabled.
        // One JS entry keeps the runtime self-contained; the post-build step inlines it.
        inlineDynamicImports: true
      }
    }
  },
  server: {
    host: "127.0.0.1",
    port: 5179,
    strictPort: true
  }
});
