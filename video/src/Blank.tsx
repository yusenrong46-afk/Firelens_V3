/** The model's sentence with a blank, and the official record code fills it from. The draft is an example; the real checks accept it. */
import { useCurrentFrame } from "remotion";
import { BLUE, go, HAIR, INK, LAND, MARK, mix, MONO, PAPER, SOFT } from "./look";

const ISSUER = "Drill Regional District";
/** `words`: when each of the sentence's three lines appears. `look`: when code turns to the record. */
export function Blank({ words, look }: { words: [number, number, number]; look: number }) {
  const f = useCurrentFrame(), fly = go(f, look + 46, 34), full = f > look + 80;
  return (
    <div style={{ height: "100%", position: "relative" }}>
      <div style={{ position: "absolute", left: 110, top: 96, width: 1700, fontSize: 78, fontWeight: 720, letterSpacing: "-0.025em", lineHeight: 1.32, color: BLUE }}>
        <div style={{ opacity: go(f, words[0]) }}>An evacuation order from</div>
        <div style={{ height: 118, opacity: go(f, words[1]) }}>
          <div style={{ width: 900, height: 104, boxSizing: "content-box", background: full ? PAPER : MARK, borderBottom: `7px solid ${full ? INK : "#b98a00"}`, color: INK, lineHeight: "100px", paddingLeft: full ? 0 : 14 }}>
            {full ? ISSUER : <span style={{ fontFamily: MONO, fontSize: 52, letterSpacing: 0, fontWeight: 600, opacity: 1 - fly }}>{"{{evac:901.issuer}}"}</span>}
          </div>
        </div>
        <div style={{ opacity: go(f, words[2]) }}>covers central Peachland. Please follow it now.</div>
      </div>
      <div style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 330, background: LAND, opacity: go(f, look + 2), padding: "44px 110px", boxSizing: "border-box" }}>
        <div style={{ fontSize: 34, fontWeight: 750 }}>Official record 901 <span style={{ fontWeight: 450, color: SOFT }}>(invented drill)</span></div>
        <div style={{ display: "flex", marginTop: 26 }}>
          {[["status", "Order", 300], ["issuer", ISSUER, 580], ["name", "Drill Ridge Wildfire", 520]].map(([k, v, w]) => (
            <div key={k} style={{ width: w, borderTop: `3px solid ${k === "issuer" ? INK : HAIR}`, marginRight: 40, paddingTop: 16 }}>
              <div style={{ fontFamily: MONO, color: SOFT, fontSize: 28 }}>{k}</div><div style={{ fontSize: 42, fontWeight: 700, marginTop: 6 }}>{v}</div>
            </div>
          ))}
        </div>
      </div>
      {fly > 0 && !full && <div style={{ position: "absolute", left: mix(450, 110, fly), top: mix(748, 199, fly), fontSize: mix(42, 78, fly), fontWeight: 720, letterSpacing: "-0.025em", lineHeight: "100px" }}>{ISSUER}</div>}
    </div>
  );
}
