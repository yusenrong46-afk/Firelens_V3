/** Colours, type and the one way things move. */
import "@fontsource-variable/libre-franklin";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/600.css";
import { Easing, interpolate } from "remotion";

export const INK = "#15181c", SOFT = "#565f69", HAIR = "#d9dedb", PAPER = "#ffffff", LAND = "#eff2ea";
export const RED = "#ae1230", BLUE = "#0a5bc4", MARK = "#ffe27a";
export const SANS = "'Libre Franklin Variable', sans-serif", MONO = "'IBM Plex Mono', monospace";
/** Who is in charge at a moment. The line under the picture takes this colour. */
export type Who = "person" | "ai" | "code";
export const WHO: Record<Who, { colour: string; name: string }> = {
  person: { colour: RED, name: "You" }, ai: { colour: BLUE, name: "AI" }, code: { colour: INK, name: "Code" },
};
export const PICTURE = 930; // height of the picture; the captions have the rest

const curve = Easing.bezier(0.35, 0, 0.15, 1);
/** 0 to 1, starting at `at` and taking `frames`. */
export const go = (frame: number, at: number, frames = 24) =>
  interpolate(frame, [at, at + frames], [0, 1], { easing: curve, extrapolateLeft: "clamp", extrapolateRight: "clamp" });
export const mix = (a: number, b: number, t: number) => a + (b - a) * t;
