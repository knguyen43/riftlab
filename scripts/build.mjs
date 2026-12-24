import fs from "node:fs/promises";
await fs.mkdir("dist", { recursive: true });
for (const file of ["index.html", "favicon.svg"])
  await fs.copyFile(file, "dist/" + file);
for (const dir of ["src", "docs"])
  await fs.cp(dir, "dist/" + dir, { recursive: true });
console.log("Built dependency-free static site in dist/");
