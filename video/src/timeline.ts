/** Turns a script and the length of each spoken line into frames. */
import type { Who } from "./look";
export type Line = { text: string; say?: string; who?: Who };
/** `real`: nothing here comes from the invented drill. `cut`: the app is shown answering faster than it did. */
export type SceneText = { id: string; who: Who; chapter?: string; real?: boolean; cut?: boolean; lines: Line[] };
export type Script = { title: string; scenes: SceneText[] };
export type Times = Record<string, { file: string; seconds: number }>;
export type Beat = Line & { who: Who; at: number; frames: number; file?: string };
export type Placed = SceneText & { from: number; frames: number; beats: Beat[] };

export const FPS = 30;
const LEAD = 0.5, GAP = 0.35, TAIL = 0.8; // seconds of quiet: before a scene speaks, between lines, after the last
export function place(script: Script, times: Times): { scenes: Placed[]; frames: number } {
  let from = 0;
  const scenes = script.scenes.map((scene) => {
    let at = Math.round(LEAD * FPS);
    const beats = scene.lines.map((line, i) => {
      const spoken = times[`${scene.id}/${i}`];
      const frames = Math.ceil((spoken?.seconds ?? line.text.split(" ").length / 2.6) * FPS);
      const beat = { ...line, who: line.who ?? scene.who, at, frames, file: spoken?.file };
      at += frames + Math.round(GAP * FPS);
      return beat;
    });
    const placed = { ...scene, beats, from, frames: at + Math.round((TAIL - GAP) * FPS) };
    from += placed.frames;
    return placed;
  });
  return { scenes, frames: from };
}

const CLINGS = /^(the|a|an|of|to|and|or|in|on|for|that|with|is|are|your|its|it|every|one)$/i;
/** One caption at a time, each short enough for a single line, broken where a reader would pause. */
export function captions(text: string, most = 60): string[] {
  if (text.length <= most) return [text];
  const words = text.split(" "), aim = text.length / Math.ceil(text.length / most);
  const best: { cost: number; parts: string[] }[] = [{ cost: 0, parts: [] }];
  for (let end = 1; end <= words.length; end++) {
    const word = words[end - 1]!, next = words[end];
    const pause = !next || /[.?:]$/.test(word) ? 0 : /,$/.test(word) ? 60 : CLINGS.test(word) || (/^[A-Z]/.test(word) && /^[A-Z]/.test(next)) ? 900 : 300;
    for (let start = end - 1; start >= 0; start--) {
      const part = words.slice(start, end).join(" ");
      if (part.length > most) break;
      const cost = (best[start]?.cost ?? Infinity) + (part.length - aim) ** 2 / 2 + pause;
      if (cost < (best[end]?.cost ?? Infinity)) best[end] = { cost, parts: [...best[start]!.parts, part] };
    }
  }
  return best[words.length]!.parts;
}
