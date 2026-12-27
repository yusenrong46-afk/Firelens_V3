/** Checks what a film claims against the repository. Usage: node scripts/facts.mjs <facts.json> <script.json> */
import { readFileSync } from "node:fs";
import path from "node:path";
const root = path.resolve(import.meta.dirname, "../..");
const [factsPath, scriptPath] = process.argv.slice(2);
const { facts } = JSON.parse(readFileSync(factsPath, "utf8"));
const read = (file) => readFileSync(path.join(root, file), "utf8");
const bare = (text) => text.replace(/\s+/g, "");
const wrong = [];
for (const f of facts) {
  if (f.text && !bare(read(f.file)).includes(bare(f.text))) wrong.push(`${f.says}: not in ${f.file}`);
  if (f.pattern) {
    const n = (read(f.file).match(new RegExp(f.pattern, "gm")) ?? []).length;
    if (n !== f.count) wrong.push(`${f.says}: ${f.file} has ${n}, not ${f.count}`);
  }
  if (f.run) {
    const { summary } = JSON.parse(read("evals/results.json")).find((r) => r.run === f.run);
    for (const [k, v] of Object.entries(f.score)) if (JSON.stringify(summary[k]) !== JSON.stringify(v)) wrong.push(`${f.says}: ${k} is ${summary[k]}`);
  }
}
// Every number a line says must be in a fact.
const numbers = (text) => text.match(/\d+(\.\d+)?/g) ?? [];
const known = new Set(facts.flatMap((f) => numbers(f.says)));
for (const s of JSON.parse(readFileSync(scriptPath, "utf8")).scenes)
  for (const l of s.lines) for (const n of numbers(l.text)) if (!known.has(n)) wrong.push(`${s.id}: ${n} has no source`);
console.log(wrong.length ? wrong.join("\n") : `${facts.length} facts hold`);
process.exit(wrong.length ? 1 : 0);
