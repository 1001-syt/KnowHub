const documents = process.env.KH_DOCUMENT_TEST === "1";
const alternate = documents && process.env.KH_ALT_WEB_TEST === "1";
export default {
  experimental: { proxyClientMaxBodySize: "55mb" },
  distDir: alternate
    ? ".next-multilingual"
    : documents
      ? ".next-documents"
      : ".next",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: alternate
          ? "http://127.0.0.1:18023/api/:path*"
          : documents
            ? "http://127.0.0.1:18004/api/:path*"
            : "http://127.0.0.1:8000/api/:path*",
      },
    ];
  },
};
