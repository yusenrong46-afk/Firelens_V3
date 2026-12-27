/** Real screens of the app, and a camera to move over them. */
import { Img, staticFile, useCurrentFrame } from "remotion";
import { go, mix, PICTURE } from "./look";
import { Credit } from "./Okanagan";

export type Shot = { src: string; at: number };
export type Move = { at: number; x: number; y: number; zoom: number; frames?: number };
export function Screen({ shots, moves }: { shots: Shot[]; moves: Move[] }) {
  const frame = useCurrentFrame();
  let cam = { ...moves[0]! };
  for (const m of moves.slice(1)) {
    const t = go(frame, m.at, m.frames ?? 42);
    cam = { ...cam, x: mix(cam.x, m.x, t), y: mix(cam.y, m.y, t), zoom: mix(cam.zoom, m.zoom, t) };
  }
  const now = shots.findLastIndex((s) => s.at <= frame);
  return (
    <>
    <div style={{ position: "absolute", width: 1920, height: PICTURE, transformOrigin: "0 0", transform: `translate(${960 - cam.x * cam.zoom}px, ${PICTURE / 2 - cam.y * cam.zoom}px) scale(${cam.zoom})` }}>
      {shots.slice(Math.max(0, now - 1), now + 1).map((s, i, all) => (
        <Img key={s.src} src={staticFile(`${s.src.includes("/") ? s.src : `app/${s.src}`}.webp`)} style={{ position: "absolute", width: 1920, height: PICTURE, opacity: i === all.length - 1 && all.length > 1 ? go(frame, s.at, s.src.includes("type") ? 1 : 6) : 1 }} />
      ))}
    </div>
    {/* The app's own credit slides out of view when the camera moves in. */}
    {cam.zoom > 1.12 && <Credit />}
    </>
  );
}
