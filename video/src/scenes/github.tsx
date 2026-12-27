/** The GitHub film's pictures, one per scene in github.json. */
import type { ComponentType } from "react";
import { useCurrentFrame } from "remotion";
import { Screen } from "../App";
import { Blank } from "../Blank";
import { useBeats } from "../Film";
import { go, HAIR, INK, mix, MONO, PAPER, RED, SANS, SOFT } from "../look";
import { FIRE, Okanagan, PEACHLAND } from "../Okanagan";
import { Say } from "../Say";

function Ask() {
  const f = useCurrentFrame(), { b, end } = useBeats();
  const push = go(f, 0, end + 40);
  const t = go(f, b[1]! + 6, 22);
  return (
    <Okanagan camera={{ x: mix(760, 800, push), y: mix(520, 560, push), zoom: mix(1.18, 1.42, push) }} fire={go(f, b[0]! + 12, 70)} orderIn={0} alertIn={0}>
      <g transform={`translate(${PEACHLAND[0]} ${PEACHLAND[1]})`} opacity={t} fontFamily={SANS}>
        <circle r={15} fill={PAPER} stroke={RED} strokeWidth={8} />
        <g transform={`translate(${mix(20, 34, t)} -96)`}>
          <path d="M0 0h470v84H26L-12 96 0 62z" fill={INK} stroke={INK} strokeWidth={10} strokeLinejoin="round" />
          <text x={30} y={56} fontSize={42} fontWeight={650} fill={PAPER}>Should I be worried?</text>
        </g>
      </g>
      <text x={FIRE[0] + 4} y={FIRE[1] + 60} fontSize={26} fontWeight={700} textAnchor="middle" fill="#7a2400" stroke={PAPER} strokeWidth={6} paintOrder="stroke" fontFamily={SANS} opacity={go(f, b[0]! + 50)}>Drill Ridge</text>
    </Okanagan>
  );
}

function Answer() {
  const { b } = useBeats();
  const type = Array.from({ length: 19 }, (_, i) => ({ src: `order-type${String(i + 1).padStart(2, "0")}`, at: b[0]! + 20 + i * 4 }));
  const sent = b[1]! - 4;
  return (
    <Screen
        shots={[{ src: "order-0map", at: 0 }, ...type, { src: "order-2sent", at: sent }, { src: "order-3ev1", at: b[1]! + 34 }, { src: "order-4done", at: b[2]! - 6 }]}
        moves={[{ at: 0, x: 960, y: 465, zoom: 1 }, { at: b[0]! + 14, x: 700, y: 560, zoom: 1.36 }, { at: sent, x: 960, y: 465, zoom: 1, frames: 36 }, { at: b[2]! - 4, x: 640, y: 418, zoom: 1.5, frames: 54 }]}
      />
  );
}
function Act() {
  const { b } = useBeats();
  return (
    <Screen
      shots={[{ src: "plan-s5", at: 0 }, { src: "plan-s7", at: Math.round((b[0]! + b[1]!) / 2) + 14 }, { src: "sister-s3", at: b[1]! - 6 }, { src: "chg-0board", at: b[2]! - 6 }]}
      moves={[{ at: 0, x: 610, y: 440, zoom: 1.5 }, { at: b[2]! - 6, x: 640, y: 440, zoom: 1.5, frames: 1 }, { at: b[2]! + 40, x: 960, y: 465, zoom: 1, frames: 60 }]}
    />
  );
}

function Sentence() {
  const f = useCurrentFrame(), { b } = useBeats();
  return f < b[1]! - 4
    ? <Say top={250} lines={[{ text: "AI writes the words.", who: "ai", at: b[0]! + 10 }, { text: "Code supplies the facts.", who: "code", at: b[0]! + 70 }]} />
    : <Blank words={[b[1]! - 4, b[1]! + 24, b[1]! + 42]} look={b[2]!} />;
}

function Missing() {
  const { b, end } = useBeats();
  return <Screen shots={[{ src: "down-s0", at: 0 }]} moves={[{ at: 0, x: 960, y: 465, zoom: 1 }, { at: b[0]! + 16, x: 640, y: 440, zoom: 1.5, frames: end - 60 > 80 ? 80 : 40 }]} />;
}

function Try() {
  const f = useCurrentFrame(), { b } = useBeats(), at = b[1]! - 4;
  if (f < at) return <Screen shots={[{ src: "order-0map", at: 0 }]} moves={[{ at: 0, x: 960, y: 465, zoom: 1 }]} />;
  const step = (when: number, command: string, note: string) => (
    <div style={{ display: "flex", alignItems: "baseline", padding: "36px 0", borderTop: `3px solid ${HAIR}`, opacity: go(f, when) }}>
      <div style={{ width: 760, fontFamily: MONO, fontWeight: 600, fontSize: 84, letterSpacing: "-0.03em" }}>{command}</div>
      <div style={{ fontSize: 42, color: SOFT }}>{note}</div>
    </div>
  );
  return (
    <div style={{ padding: "92px 110px" }}>
      <div style={{ fontSize: 76, fontWeight: 760, letterSpacing: "-0.035em" }}>github.com/yusenrong46-afk/Firelens_V3</div>
      <div style={{ fontSize: 40, color: SOFT, margin: "20px 0 56px" }}>You need Python 3.12+, uv and Node 22.</div>
      {step(b[1]! + 34, "make setup", "Installs what it needs")}
      {step(b[1]! + 64, "make drill", "Then open 127.0.0.1:8000")}
      <div style={{ borderTop: `3px solid ${HAIR}`, paddingTop: 34, fontSize: 36, color: SOFT, opacity: go(f, b[1]! + 90) }}>AI stays off until you add your own paid key.</div>
    </div>
  );
}

function Limits() {
  const f = useCurrentFrame(), { b } = useBeats();
  return (
    <>
      <Say top={120} lines={[{ text: "Early and independent.", at: b[0]! }, { text: "Not an emergency service.", at: b[0]! + 66 }, { text: "In danger, call 911.", who: "person", at: b[1]!, size: 150 }]} />
      <div style={{ position: "absolute", left: 110, top: 720, fontSize: 42, color: SOFT, opacity: go(f, b[1]! + 16) }}>Orders and alerts: emergencyinfobc.gov.bc.ca and your local authority</div>
    </>
  );
}
export const GITHUB: Record<string, ComponentType> = { ask: Ask, answer: Answer, act: Act, blank: Sentence, missing: Missing, try: Try, limits: Limits };
