import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// Dev server chuyển tiếp /api và /ws sang API (docker compose).
// Đổi địa chỉ API: tạo file web/.env.local với dòng  RWAV_API=http://localhost:8001
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const API = env.RWAV_API || "http://localhost:8000";
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      proxy: {
        "/api": API,
        "/ws": { target: API.replace(/^http/, "ws"), ws: true },
      },
    },
  };
});
