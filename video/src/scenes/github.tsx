/** The GitHub film's pictures, one per scene in github.json. */
import type { ComponentType } from "react";
import { useCurrentFrame } from "remotion";
import { Screen } from "../App";
import { useBeats } from "../Film";
import { go, INK, mix, PAPER, RED, SANS } from "../look";
import { FIRE, Okanagan, PEACHLAND } from "../Okanagan";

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
export const GITHUB: Record<string, ComponentType> = { ask: Ask, answer: Answer };
