import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // `next build` writes to its own folder so it can run while `next dev` is serving from .next
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
};

export default nextConfig;
