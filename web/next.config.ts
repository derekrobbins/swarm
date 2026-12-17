import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  turbopack: {
    rules: {
      // Sonner and Radix's scroll lock (through react-style-singleton) would each add an
      // inline <style>, which the content security policy refuses; globals.css has the same
      // rules as a file instead. The loader fails the build if either changes how it injects.
      "**/node_modules/sonner/dist/index.{js,mjs}": {
        loaders: ["./scripts/no-inserted-css.cjs"],
      },
      "**/node_modules/react-style-singleton/dist/*/singleton.js": {
        loaders: ["./scripts/no-inserted-css.cjs"],
      },
    },
  },
};

export default nextConfig;
