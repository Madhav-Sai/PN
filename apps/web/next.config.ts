import type { NextConfig } from "next";

// The browser only ever talks to this origin; API calls are proxied to the private service.
const api = process.env.API_INTERNAL_URL ?? "http://api:8000";

const config: NextConfig = {
  output: "standalone",
  async rewrites() {
    return [{ source: "/v1/:path*", destination: `${api}/v1/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};

export default config;
