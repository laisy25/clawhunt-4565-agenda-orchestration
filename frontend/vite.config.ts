import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 构建产物挂在后端 /ui 下，资源路径按 /ui/ 解析
export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  build: { outDir: "dist", emptyOutDir: true },
  server: {
    port: 5273,
    proxy: { "/api": "http://127.0.0.1:8456" },
  },
});
