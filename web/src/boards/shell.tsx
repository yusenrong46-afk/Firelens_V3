/** Every boards page: the map everywhere, and over it the same panel as the map page's. */

import { createContext, useCallback, useContext, useEffect, useRef, useState, type FocusEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { getMap, type MapData, type Place } from "../api";
import { FireMap, type Focus, type Site as MapSite } from "../Map";
import { Danger, Drill, EMERGENCY_INFO, Head, Panel, type Cover } from "../ui";
import { offView } from "./lib";
import { useNarrow } from "./pieces";

/** What the map shows. A new `view` is framed again, on the records `near` together with the spots `also`. */
export type Chart = { view: string; sites: MapSite[]; near: string[]; also?: [number, number][]; onSite?: (id: string) => void };

// On a phone the strip of map is short: room is kept under it for the chip, so that it lies over no building.
const CHIP = 44;

const NO_BUILDINGS: Chart = { view: "", sites: [], near: [] };
const NOBODY_SAVED: Place[] = [];

const FootSlot = createContext<HTMLElement | null>(null);

/** Puts its children at the foot of the panel, under what scrolls. */
export function Foot({ children }: { children: ReactNode }) {
  const at = useContext(FootSlot);
  return at && createPortal(children, at);
}

export function useMapData(): MapData | null {
  const [data, setData] = useState<MapData | null>(null);
  useEffect(() => { getMap().then(setData, () => {}); }, []);
  return data;
}

export function Shell({ name, data, source, chart = NO_BUILDINGS, paper, children }: {
  name: string; data: MapData | null; source: string | undefined; chart?: Chart;
  /** What is printed beside the map, hidden on screen. */
  paper?: ReactNode; children: ReactNode;
}) {
  const phone = useNarrow();
  const [big, setBig] = useState(false); // on a phone: the map made large enough to use
  const [cover, setCover] = useState<Cover>();
  const [focus, setFocus] = useState<Focus | null>(null);
  const [hidden, setHidden] = useState<string[]>([]);
  const [foot, setFoot] = useState<HTMLDivElement | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const framed = useRef("");
  const look = useCallback((to: Omit<Focus, "n">) => setFocus((old) => ({ ...to, n: (old?.n ?? 0) + 1 })), []);
  // A hidden panel reports no size. Printing hides it, and the map must stay as it was.
  const onCover = useCallback((next: Cover) => {
    if (!window.matchMedia?.("print").matches) setCover(phone ? { ...next, bottom: next.bottom + CHIP } : next);
  }, [phone]);

  // A view is framed once, on its urgent records: a refresh must not move a map someone is reading. With nothing
  // urgent it is framed on its buildings, again when they change; with no buildings it is B.C.
  const spread = chart.sites.map((s) => `${s.lon},${s.lat}`).join(";");
  useEffect(() => {
    const want = !spread ? "B.C." : !chart.near.length ? `${chart.view} ${spread}` : data ? chart.view : "";
    if (!want || framed.current === want) return;
    const first = !framed.current;
    framed.current = want;
    if (first && !spread) return; // where the map starts
    look(want === chart.view ? { refs: chart.near, also: chart.also } : { refs: [], province: !spread });
  }, [spread, chart.view, chart.near, chart.also, data, look]);

  // On paper there is no panel: the map is cut to the part that was in sight and scaled to the page. The map
  // itself keeps its size, which its markers need.
  const under = useRef(cover);
  under.current = cover;
  useEffect(() => {
    const fit = () => {
      const outer = box.current!, map = outer.firstElementChild as HTMLElement;
      const { offsetWidth: w, offsetHeight: h } = outer;
      const { top = 0, bottom = 0, left = 0 } = under.current ?? {};
      if (w <= left || h <= top + bottom) return;
      Object.assign(map.style, { position: "absolute", width: `${w}px`, height: `${h}px`, left: `${-left}px`, top: `${-top}px` });
      const width = w - left, height = h - top - bottom;
      Object.assign(outer.style, { width: `${width}px`, height: `${height}px`, zoom: String(Math.min(1, 700 / width, 440 / height)) });
    };
    const back = () => {
      Object.assign((box.current!.firstElementChild as HTMLElement).style, { position: "", width: "", height: "", left: "", top: "" });
      Object.assign(box.current!.style, { width: "", height: "", zoom: "" });
    };
    window.addEventListener("beforeprint", fit);
    window.addEventListener("afterprint", back);
    return () => { window.removeEventListener("beforeprint", fit); window.removeEventListener("afterprint", back); };
  }, []);

  const off = chart.sites.filter((s) => hidden.includes(s.id)).map((s) => s.n);
  const typing = (e: FocusEvent) => { if (e.target.matches("textarea, input[type=text]")) setBig(false); };

  const head = <Head on="boards" key="head" />;
  const panel = (
    <Panel key="panel" phone={phone} big={big} onBig={setBig} onCover={onCover} head={!phone && head}
      foot={<>
        <div ref={setFoot} />
        {phone && <p className="official">Orders and alerts: <a href={EMERGENCY_INFO} target="_blank" rel="noreferrer">EmergencyInfoBC</a></p>}
      </>}>
      {children}
    </Panel>
  );
  const map = (
    <div className="mapbox" key="map" ref={box}>
      <FireMap data={data} focus={focus} pin={null} saved={NOBODY_SAVED} sites={chart.sites} onView={setHidden} padding={cover}
        onSite={chart.onSite && ((id) => { setBig(false); chart.onSite!(id); })}
        onTap={phone && !big ? () => setBig(true) : undefined}>
        {off.length > 0 && (
          <button type="button" className="offview" onClick={(e) => {
            e.currentTarget.closest(".map")?.querySelector("canvas")?.focus({ preventScroll: true }); // this button is about to go
            look({ refs: [] });
          }}>
            {offView(off)} <span>Show all</span>
          </button>
        )}
      </FireMap>
    </div>
  );

  return (
    <FootSlot.Provider value={foot}>
      <div className={`app boards ${name}${big ? " big" : ""}`} onFocus={typing}>
        {phone && head}
        <Danger />
        <Drill source={source ?? data?.source} />
        {paper}
        {off.length > 0 && <p className="offwords" hidden>{offView(off)}</p>}
        {/* On a phone the map is above the panel, on a wide screen beside it: the reading order follows. */}
        {phone ? [map, panel] : [panel, map]}
      </div>
    </FootSlot.Provider>
  );
}
