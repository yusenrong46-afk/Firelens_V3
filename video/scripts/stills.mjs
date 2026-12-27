/** Saves single frames to look at. Usage: node scripts/stills.mjs <entry> <composition> <out dir> <every n seconds | s1,s2,...> [scale] */
import { bundle } from "@remotion/bundler";
import { openBrowser, renderStill, selectComposition } from "@remotion/renderer";
import path from "node:path";
const [entry, id, out, when, scale = "0.5"] = process.argv.slice(2);
const serveUrl = await bundle({ entryPoint: path.resolve(entry), publicDir: path.resolve("public") });
const browser = await openBrowser("chrome", { browserExecutable: process.env.CHROME ?? null });
const composition = await selectComposition({ serveUrl, id, puppeteerInstance: browser });
const { fps, durationInFrames } = composition;
const seconds = when.includes(",") ? when.split(",").map(Number) : Array.from({ length: Math.ceil(durationInFrames / fps / Number(when)) }, (_, i) => i * Number(when) + 0.5);
const queue = seconds.map((s) => [s, Math.min(durationInFrames - 1, Math.round(s * fps))]);
console.log(id, (durationInFrames / fps).toFixed(1), "s,", queue.length, "stills");
await Promise.all([0, 1, 2].map(async () => {
  for (let job; (job = queue.shift()); )
    await renderStill({ composition, serveUrl, puppeteerInstance: browser, frame: job[1], scale: Number(scale), imageFormat: "jpeg", jpegQuality: 88, output: path.join(out, `${id}-${job[0].toFixed(1).padStart(5, "0")}.jpg`) });
}));
await browser.close({ silent: true });
