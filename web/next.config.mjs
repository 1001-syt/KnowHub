const documents = process.env.KH_DOCUMENT_TEST === "1";
export default {
  distDir: documents ? ".next-documents" : ".next",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: documents
          ? "http://127.0.0.1:18004/api/:path*"
          : "http://127.0.0.1:8000/api/:path*",
      },
    ];
  },
};
