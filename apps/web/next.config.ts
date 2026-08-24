import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Repository guidance is maintained in the root AGENTS.md.
  agentRules: false,
  experimental: {
    // The CLI implementation captures child-process stdout. Some hardened build
    // sandboxes suppress that pipe, so use the TypeScript compiler API instead.
    useTypeScriptCli: false,
  },
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  transpilePackages: ["@ai-travel/api-client"],
};

export default nextConfig;
