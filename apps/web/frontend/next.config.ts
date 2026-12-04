import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // next/image is not used; this turns off the public /_next/image optimizer endpoint.
  images: { unoptimized: true },
  // No "X-Powered-By: Next.js" header: it tells nobody anything useful but the framework to aim at.
  poweredByHeader: false,
  // Keep `next dev` from writing an AGENTS.md into this package.
  agentRules: false,
};

export default nextConfig;
