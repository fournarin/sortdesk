// Copies the workflow files whose meta.sortdeskVersion differs from what n8n has to a
// folder for `n8n import:workflow`, and prints their ids.
// usage: node changed-workflows.mjs <workflows dir> <n8n export --all file> <out dir> [always]
import { copyFileSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const [dir, currentFile, out, mode] = process.argv.slice(2);
let current = [];
try {
  current = JSON.parse(readFileSync(currentFile, "utf8"));
} catch {
  // nothing exported yet: a new database
}
const have = new Map(current.map((w) => [w.id, w.meta?.sortdeskVersion]));

mkdirSync(out, { recursive: true });
const ids = [];
for (const name of readdirSync(dir).filter((f) => f.endsWith(".json"))) {
  const wf = JSON.parse(readFileSync(join(dir, name), "utf8"));
  if (mode === "always" || have.get(wf.id) !== wf.meta?.sortdeskVersion) {
    copyFileSync(join(dir, name), join(out, name));
    ids.push(wf.id);
  }
}
console.log(ids.join(" "));
