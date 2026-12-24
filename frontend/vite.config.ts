import { defineConfig } from "vite";
export default defineConfig({
  server: {
    host: "127.0.0.1",
    proxy: {
      "/desk": {
        target: "http://127.0.0.1:8002",
        configure(proxy) {
          proxy.on("proxyRes", (res) => {
            delete res.headers["www-authenticate"];
            res.headers["cache-control"] = "no-store";
          });
        },
      },
    },
  },
});
