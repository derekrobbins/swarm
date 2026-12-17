import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  turbopack: {
    rules: {
      // Sonner would add its stylesheet as an inline <style>, which the content security
      // policy refuses; globals.css imports the same rules as a file instead.
      "**/node_modules/sonner/dist/index.{js,mjs}": {
        loaders: ["./scripts/no-inserted-css.cjs"],
      },
    },
  },
};

export default nextConfig;
