import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Repository guidance is maintained in the root AGENTS.md.
  agentRules: false,
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
};

export default nextConfig;
