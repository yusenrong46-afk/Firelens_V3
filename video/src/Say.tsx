/** A few large sentences, each in the colour of who it is about. */
import { useCurrentFrame } from "remotion";
import { go, INK, WHO, type Who } from "./look";
export type Said = { text: string; at: number; who?: Who; size?: number };
export function Say({ lines, top = 200 }: { lines: Said[]; top?: number }) {
  const f = useCurrentFrame();
  return (
    <div style={{ position: "absolute", left: 110, top, width: 1700 }}>
      {lines.map((l) => (
        <div key={l.text} style={{ fontSize: l.size ?? 104, fontWeight: 760, letterSpacing: "-0.035em", lineHeight: 1.36, color: l.who ? WHO[l.who].colour : INK, opacity: go(f, l.at, 16), transform: `translateX(${(1 - go(f, l.at, 22)) * -26}px)` }}>{l.text}</div>
      ))}
    </div>
  );
}
