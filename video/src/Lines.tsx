/** Code beside its meaning. The line being explained is dark; the others wait. */
import { useCurrentFrame } from "remotion";
import { HAIR, INK, MONO, SOFT } from "./look";
export type Row = { code: string; note: string };
export function Lines({ file, rows, now }: { file: string; rows: Row[]; now: number }) {
  useCurrentFrame();
  return (
    <div>
      <div style={{ fontSize: 32, color: SOFT, paddingBottom: 18, borderBottom: `4px solid ${INK}` }}>From <b style={{ color: INK }}>{file}</b></div>
      {rows.map((row, i) => (
        <div key={i} style={{ padding: "26px 0 28px", borderBottom: `2px solid ${HAIR}`, opacity: i === now ? 1 : 0.28 }}>
          <pre style={{ margin: 0, fontFamily: MONO, fontSize: 36, lineHeight: 1.42, fontWeight: i === now ? 600 : 400 }}>{row.code}</pre>
          <div style={{ fontSize: 36, marginTop: 12, color: INK, fontWeight: 500 }}>{row.note}</div>
        </div>
      ))}
    </div>
  );
}
