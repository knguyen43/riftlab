import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
const root = path.resolve(process.env.SERVE_DIST === "1" ? "dist" : ".");
const types = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".md": "text/markdown; charset=utf-8",
  ".png": "image/png",
};
const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, "http://localhost");
    const file = path.resolve(
      root,
      "." +
        decodeURIComponent(url.pathname === "/" ? "/index.html" : url.pathname),
    );
    if (
      !file.startsWith(root + path.sep) ||
      /(?:^|[\\/])\./.test(path.relative(root, file))
    ) {
      res.writeHead(403);
      return res.end("Forbidden");
    }
    const data = await fs.readFile(file);
    res.writeHead(200, {
      "content-type": types[path.extname(file)] || "application/octet-stream",
      "cache-control": "no-cache",
      "x-content-type-options": "nosniff",
    });
    res.end(data);
  } catch {
    res.writeHead(404);
    res.end("Not found");
  }
});
server.listen(Number(process.env.PORT || 5173), "127.0.0.1", () =>
  console.log("Rift Lab at http://127.0.0.1:" + server.address().port),
);
