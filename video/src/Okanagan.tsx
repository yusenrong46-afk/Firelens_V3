/** The Okanagan, with the drill's own shapes drawn where the app draws them. */
import type { ReactNode } from "react";
import { Img, staticFile } from "remotion";
import drill from "../../server/firelens/data/drill.json";
import { INK, PAPER, RED, SANS } from "./look";

// Must match the view the background was captured at.
const VIEW = { lon: -119.66, lat: 49.8, zoom: 10.15, scale: 1.5 };
const world = 512 * 2 ** VIEW.zoom * VIEW.scale;
const mx = (lon: number) => (lon + 180) / 360;
const my = (lat: number) => 0.5 - Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) / (2 * Math.PI);
export const at = (lon: number, lat: number): [number, number] =>
  [(mx(lon) - mx(VIEW.lon)) * world + 960, (my(lat) - my(VIEW.lat)) * world + 540];

type Feature = { geometry: { coordinates: unknown }; properties?: unknown };
const ring = (f: Feature): [number, number][] => {
  let c = f.geometry.coordinates as unknown[];
  while (Array.isArray((c[0] as unknown[])[0])) c = c[0] as unknown[];
  return (c as [number, number][]).map(([lon, lat]) => at(lon, lat));
};
const path = (points: [number, number][]) => `M${points.map((p) => p.map((n) => n.toFixed(1)).join(" ")).join("L")}Z`;
const layers = drill.layers as unknown as Record<string, Feature[]>;
const edge = ring(layers.perimeters![0]!), order = path(ring(layers.evacuations![0]!)), alert = path(ring(layers.evacuations![1]!));
export const PEACHLAND = at(-119.737, 49.774), KELOWNA_WEST = at(-119.583, 49.863), FIRE = at(-119.865, 49.835);
/** The point on the fire's mapped edge closest to Peachland. */
export const NEAREST = (() => {
  let best = { d: Infinity, p: edge[0]! };
  for (let i = 1; i < edge.length; i++) {
    const [ax, ay] = edge[i - 1]!, [bx, by] = edge[i]!, [px, py] = PEACHLAND, l = (bx - ax) ** 2 + (by - ay) ** 2;
    const t = Math.max(0, Math.min(1, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / l));
    const p: [number, number] = [ax + t * (bx - ax), ay + t * (by - ay)], d = Math.hypot(px - p[0], py - p[1]);
    if (d < best.d) best = { d, p };
  }
  return best.p;
})();

export type Camera = { x: number; y: number; zoom: number };
type Props = {
  width?: number; height?: number; camera: Camera; fire?: number; orderIn?: number; alertIn?: number; distance?: number; dim?: number;
  children?: ReactNode; credit?: boolean;
};
export const Credit = () => <div style={{ position: "absolute", right: 0, bottom: 5, background: "#ffffffd9", padding: "5px 14px", fontSize: 18, color: INK }}>Terrain Tiles, OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors</div>;
export function Okanagan({ width = 1920, height = 930, camera, fire = 1, orderIn = 1, alertIn = 1, distance = 0, dim = 0, credit = true, children }: Props) {
  const { zoom } = camera, s = 1 / zoom;
  const within = (n: number, view: number, size: number) => Math.max(view / 2 / zoom, Math.min(size - view / 2 / zoom, n)); // never past the map's edge
  const x = within(camera.x, width, 1920), y = within(camera.y, height, 1080);
  const line = Math.hypot(PEACHLAND[0] - NEAREST[0], PEACHLAND[1] - NEAREST[1]);
  const mid = [(PEACHLAND[0] + NEAREST[0]) / 2, (PEACHLAND[1] + NEAREST[1]) / 2] as const;
  return (
    <div style={{ position: "relative", width, height, overflow: "hidden", fontFamily: SANS }}>
      <div style={{ position: "absolute", width: 1920, height: 1080, transformOrigin: "0 0", transform: `translate(${width / 2 - x * zoom}px, ${height / 2 - y * zoom}px) scale(${zoom})` }}>
        <Img src={staticFile("map/okanagan.webp")} style={{ position: "absolute", width: 1920, height: 1080 }} />
        <svg width={1920} height={1080} style={{ position: "absolute", overflow: "visible" }}>
          <defs>
            <pattern id="dots" width={11} height={11} patternUnits="userSpaceOnUse"><circle cx={3} cy={3} r={1.5} fill="#7a2400" /><circle cx={8.5} cy={8.5} r={1.5} fill="#7a2400" /></pattern>
            <pattern id="hatch" width={11} height={11} patternUnits="userSpaceOnUse"><path d="M-2 4 4-2M-2 15 15-2M7 13 13 7" stroke="#7a4b00" strokeWidth={2} opacity={0.55} /></pattern>
          </defs>
          <g opacity={fire} transform={`translate(${FIRE[0]} ${FIRE[1]}) scale(${0.35 + 0.65 * fire}) translate(${-FIRE[0]} ${-FIRE[1]})`}>
            <path d={path(edge)} fill="#b9764a88" /><path d={path(edge)} fill="url(#dots)" stroke="#7a2400" strokeWidth={3} strokeDasharray="4 4" />
          </g>
          <g opacity={alertIn}><path d={alert} fill="#ffc53d66" /><path d={alert} fill="url(#hatch)" stroke={PAPER} strokeWidth={9} strokeLinejoin="round" /><path d={alert} fill="none" stroke="#7a4b00" strokeWidth={6} strokeDasharray="17 11" /></g>
          <g opacity={orderIn}><path d={order} fill="#ae123073" stroke={PAPER} strokeWidth={11} strokeLinejoin="round" /><path d={order} fill="none" stroke={RED} strokeWidth={6.5} strokeLinejoin="round" pathLength={1} strokeDasharray={`${orderIn} 1`} /></g>
        </svg>
        <Img src={staticFile("map/okanagan-labels.webp")} style={{ position: "absolute", width: 1920, height: 1080 }} />
        <svg width={1920} height={1080} style={{ position: "absolute", overflow: "visible" }}>
          {distance > 0 && (
            <g>
              <path d={`M${PEACHLAND}L${NEAREST}`} stroke={PAPER} strokeWidth={9 * s} strokeDasharray={`${line * distance} ${line}`} />
              <path d={`M${PEACHLAND}L${NEAREST}`} stroke={INK} strokeWidth={5 * s} strokeDasharray={`${line * distance} ${line}`} />
              <text x={mid[0] + 14 * s} y={mid[1] - 14 * s} fontSize={46 * s} fontWeight={800} fill={INK} stroke={PAPER} strokeWidth={10 * s} paintOrder="stroke" strokeLinejoin="round" opacity={distance}>6.6 km</text>
            </g>
          )}
          <g transform={`translate(${FIRE[0]} ${FIRE[1]}) scale(${1.5 * fire * Math.max(s, 0.6)}) translate(-20 -20)`}>
            <circle cx={20} cy={20} r={18} fill="#c62d00" stroke="#fff" strokeWidth={3} />
            <path d="M20 5c1 6 9 9 9 18a9 9 0 0 1-18 0c0-4 2-6 4-9 0 3 1 5 3 5 3 0 3-7 2-14z" fill="#fff" transform="translate(3.4 2.6) scale(.83)" />
          </g>
          {children}
        </svg>
      </div>
      {dim > 0 && <div style={{ position: "absolute", inset: 0, background: PAPER, opacity: dim }} />}
      {credit && <Credit />}
    </div>
  );
}
