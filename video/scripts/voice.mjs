/** Speaks a script line by line with Kokoro, on this machine. Lines already spoken are kept.
 *  Usage: node scripts/voice.mjs <script.json> <out dir>    MODEL_DIR holds onnx-community/Kokoro-82M-v1.0-ONNX */
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { env } from "@huggingface/transformers"; // the copy kokoro-js uses
import { KokoroTTS } from "kokoro-js";

const [scriptPath, out] = process.argv.slice(2);
const dir = path.resolve(process.env.MODEL_DIR ?? "model");
env.allowRemoteModels = false;
env.localModelPath = path.dirname(dir) + "/";
const VOICE = process.env.VOICE ?? "af_heart", SPEED = Number(process.env.SPEED ?? 1);
const script = JSON.parse(readFileSync(scriptPath, "utf8"));
mkdirSync(out, { recursive: true });
let tts;
const times = {};
for (const scene of script.scenes)
  for (const [i, line] of scene.lines.entries()) {
    const said = line.say ?? line.text;
    const id = createHash("sha1").update(`${VOICE}|${SPEED}|${said}`).digest("hex").slice(0, 12);
    const file = path.join(out, `${id}.wav`);
    if (!existsSync(file)) {
      tts ??= await KokoroTTS.from_pretrained(path.basename(dir), { dtype: "fp32", device: "cpu" });
      await (await tts.generate(said, { voice: VOICE, speed: SPEED })).save(file);
    }
    const wav = readFileSync(file), at = wav.indexOf("data") + 4;
    times[`${scene.id}/${i}`] = { file: `${id}.wav`, seconds: wav.readUInt32LE(at) / wav.readUInt32LE(28) };
  }
writeFileSync(path.join(out, "times.json"), JSON.stringify(times, null, 1));
console.log(Object.keys(times).length, "lines,", Object.values(times).reduce((a, t) => a + t.seconds, 0).toFixed(1), "s of speech");
