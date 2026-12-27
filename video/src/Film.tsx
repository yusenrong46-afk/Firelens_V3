/** The frame every film shares: a picture, the route line under it, and captions. */
import { createContext, useContext, type ComponentType } from "react";
import { AbsoluteFill, Audio, Sequence, staticFile, useCurrentFrame } from "remotion";
import { go, HAIR, INK, PAPER, PICTURE, SANS, SOFT, WHO } from "./look";
import { captions, type Placed } from "./timeline";

const Now = createContext<Placed | null>(null);
/** Frames, counted from the scene's start, at which each line begins. `end` is the scene's last frame. */
export function useBeats() {
  const scene = useContext(Now)!;
  return { b: scene.beats.map((x) => x.at), end: scene.frames, scene };
}
const FADE = 12;

function Picture({ scene, first, Body }: { scene: Placed; first: boolean; Body: ComponentType }) {
  const frame = useCurrentFrame();
  return (
    <div style={{ position: "absolute", inset: 0, height: PICTURE, overflow: "hidden", background: PAPER, opacity: first ? 1 : go(frame, 0, FADE) }}>
      <Now.Provider value={scene}><Body /></Now.Provider>
    </div>
  );
}

function Rail({ scenes, frames }: { scenes: Placed[]; frames: number }) {
  const frame = useCurrentFrame();
  const x = (f: number) => (f / frames) * 1920;
  const beats = scenes.flatMap((s) => s.beats.map((beat, i) => ({ ...beat, from: s.from + (i ? beat.at : 0) })));
  const now = beats.findLast((beat) => beat.from <= frame) ?? beats[0]!;
  const scene = scenes.findLast((s) => s.from <= frame) ?? scenes[0]!;
  const { colour, name } = WHO[now.who];
  const spoken = scene.beats.find((beat) => frame >= scene.from + beat.at && frame < scene.from + beat.at + beat.frames + 8);
  let caption = "";
  if (spoken) {
    const parts = captions(spoken.text), t = (frame - scene.from - spoken.at) / spoken.frames;
    let read = 0;
    const total = parts.join("").length;
    caption = parts.find((part) => (read += part.length) / total > t) ?? parts[parts.length - 1]!;
  }
  return (
    <div style={{ position: "absolute", left: 0, right: 0, top: PICTURE, bottom: 0, background: PAPER, fontFamily: SANS }}>
      <svg width={1920} height={40} style={{ position: "absolute", top: -20, overflow: "visible" }}>
        <path d="M0 20H1920" stroke={HAIR} strokeWidth={9} />
        {beats.filter((beat) => beat.from <= frame).map((beat, i, all) => (
          <path key={i} d={`M${x(beat.from)} 20H${x(all[i + 1]?.from ?? frame)}`} stroke={WHO[beat.who].colour} strokeWidth={9} />
        ))}
        <circle cx={x(frame)} cy={20} r={13} fill={PAPER} stroke={colour} strokeWidth={8} />
      </svg>
      <div style={{ position: "absolute", left: 64, height: 150, display: "flex", flexDirection: "column", justifyContent: "center" }}>
        <div style={{ color: colour, fontSize: 36, fontWeight: 780 }}>{name}</div>
        {scene.chapter && <div style={{ color: SOFT, fontSize: 24, marginTop: 2 }}>{scene.chapter}</div>}
      </div>
      <div style={{ position: "absolute", left: 250, right: 250, height: 150, display: "flex", alignItems: "center", justifyContent: "center", color: INK, fontSize: 46, fontWeight: 600, letterSpacing: "-0.01em", whiteSpace: "nowrap" }}>{caption}</div>
      {!scene.real && (
        <div style={{ position: "absolute", right: 64, height: 150, display: "flex", flexDirection: "column", justifyContent: "center", textAlign: "right", fontSize: 24, color: SOFT }}>
          <b style={{ color: INK }}>Invented drill</b>not a real fire{scene.cut && <><br />waits shortened</>}
        </div>
      )}
    </div>
  );
}

export function Film({ scenes, frames, bodies, voice }: { scenes: Placed[]; frames: number; bodies: Record<string, ComponentType>; voice: string }) {
  return (
    <AbsoluteFill style={{ background: PAPER, fontFamily: SANS, color: INK }}>
      {scenes.map((scene, i) => (
        <Sequence key={scene.id} from={scene.from} durationInFrames={scene.frames + (i < scenes.length - 1 ? FADE : 0)} name={scene.id}>
          <Picture scene={scene} first={i === 0} Body={bodies[scene.id]!} />
          {scene.beats.map((beat, n) => beat.file && (
            <Sequence key={n} from={beat.at} durationInFrames={beat.frames + 6} layout="none"><Audio src={staticFile(`${voice}/${beat.file}`)} /></Sequence>
          ))}
        </Sequence>
      ))}
      <Rail scenes={scenes} frames={frames} />
    </AbsoluteFill>
  );
}
