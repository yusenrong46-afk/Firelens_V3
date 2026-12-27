/**
 * The map. Records are drawn first, from what the page already holds; the terrain background joins
 * them if its hosts answer. Where no map can be drawn, the same records are listed instead.
 */
import type * as MapLibre from "maplibre-gl";
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import "./map.css";
import type { FeatureProps, MapData, Place } from "./api";
import { addBackground, CLICKABLE, firstStyle, fonts, ICONS, rasterise, recordData, spots, TERRAIN } from "./mapStyle";
import { Icon } from "./icons";
import type { Cover } from "./ui";

export type Focus = { refs: string[]; at?: Place; km?: number; n: number; province?: boolean; also?: [number, number][] };
export type Site = { id: string; n: number; name: string; lat: number; lon: number; level: string };
type Props = {
  data: MapData | null; focus: Focus | null; pin: Place | null; saved: Place[];
  onPin?: (place: Place) => void; onAsk?: (question: string) => void;
  sites?: Site[]; onSite?: (id: string) => void;
  /** The ids of the sites that are off the map, after each move and when the sites change. */
  onView?: (hidden: string[]) => void;
  /** How much of each edge the page lays something over: what the map is asked to show goes in the rest. */
  padding?: Cover;
  /** Pin mode, and the note saying so: the next tap is a place, whatever is drawn under it. */
  picking?: string;
  /** While set, a tap does this and nothing else: for a map too small to tap a place on. */
  onTap?: () => void;
  /** Whether the map could not be drawn. */
  onBroken?: (broken: boolean) => void;
  /** A control of the page's own, at the foot of the map with the credit. */
  children?: ReactNode;
};
type Gl = { ml: typeof MapLibre; map: MapLibre.Map };
type Official = MapData["features"][number];
type Box = [[number, number], [number, number]];
type Background = "" | "map" | "terrain";
const BARE: Cover = { top: 0, right: 0, bottom: 0, left: 0 };

const PROVINCE: Box = [[-130, 48.6], [-116, 58.5]];
const inBC = (lat: number, lon: number) => lat >= 48.2 && lat <= 60 && lon >= -139.1 && lon <= -114;
const SITE_STATUS: Record<string, string> = {
  inside_order: ", inside an evacuation order", inside_alert: ", inside an evacuation alert",
  unknown: ", records could not be checked",
};

// What is said about a record, the same in a popup and in the list.
const rank = (p: FeatureProps) => (p.layer === "evacuations" ? (p.status === "Order" ? 0 : 1) : p.layer === "fires" ? 2 : 3);
const title = (p: FeatureProps) => (p.layer === "evacuations" ? `Evacuation ${p.status}: ${p.name}` : p.name);
const facts = (p: FeatureProps) =>
  [p.layer === "evacuations" ? p.issuer : p.status, p.size, p.updated && `updated ${p.updated}`].filter(Boolean).join(" · ");
const question = (p: FeatureProps) => `Tell me about the ${p.name} fire.`;
const isHttps = (url: string) => /^https:\/\//.test(url);

const LAYERS = [
  { layer: "evacuations", heading: "Evacuation orders and alerts", kind: "Evacuation", short: "evacuation orders and alerts",
    groups: [["Evacuation orders", (p: FeatureProps) => p.status === "Order"], ["Evacuation alerts", (p: FeatureProps) => p.status !== "Order"]] },
  { layer: "fires", heading: "Fires", kind: "Wildfire", short: "fires", groups: [["Fires", () => true]] },
  { layer: "perimeters", heading: "Mapped perimeters", kind: "Fire perimeter", short: "fire perimeters", groups: [["Mapped perimeters", () => true]] },
] as const;

function positions(shape: GeoJSON.Geometry): number[][] {
  if (shape.type === "GeometryCollection") return shape.geometries.flatMap(positions);
  const out: number[][] = [];
  const walk = (at: unknown) => {
    const list = at as unknown[];
    if (typeof list[0] === "number") out.push(list as number[]);
    else list.forEach(walk);
  };
  walk(shape.coordinates);
  return out;
}

/** A box around some positions, with room around it, and never of no size. */
function extent(at: number[][]): Box | null {
  if (!at.length) return null;
  let [w, s, e, n] = [180, 90, -180, -90];
  for (const [lon, lat] of at as [number, number][]) [w, s, e, n] = [Math.min(w, lon), Math.min(s, lat), Math.max(e, lon), Math.max(n, lat)];
  const dx = Math.max((e - w) * 0.15, 0.01), dy = Math.max((n - s) * 0.15, 0.01);
  return [[w - dx, s - dy], [e + dx, n + dy]];
}

function focusBox(focus: Focus, data: MapData | null): Box | null {
  let at: number[][] = focus.also ?? [];
  if (focus.at) {
    const dy = (focus.km ?? 25) / 111.32, dx = dy / Math.cos((focus.at.lat * Math.PI) / 180);
    at = at.concat([[focus.at.lon - dx, focus.at.lat - dy], [focus.at.lon + dx, focus.at.lat + dy]]);
  }
  for (const f of data?.features ?? []) if (focus.refs.includes(f.properties.ref)) at = at.concat(positions(f.geometry));
  return extent(at);
}

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
function show(map: MapLibre.Map, box: Box, cover: Cover, duration = 800) {
  // Room for the buttons, but never more than the part in sight has. The same on opposite sides, so that what was
  // asked for is in the middle and stays there when someone zooms in with the buttons.
  const { clientWidth, clientHeight } = map.getContainer();
  const w = clientWidth - cover.left - cover.right, h = clientHeight - cover.top - cover.bottom;
  const x = Math.max(0, Math.min(60, w / 7)), y = Math.max(0, Math.min(48, h / 10)), padding = { top: y, bottom: y, left: x, right: x };
  map.fitBounds(box, { padding, maxZoom: 10, bearing: map.getBearing(), pitch: map.getPitch(), duration: reducedMotion() ? 0 : duration });
}

/** Flat keeps north up; 3D may be turned and tipped. */
function turning(map: MapLibre.Map, on: boolean) {
  const set = on ? "enable" : "disable";
  map.dragRotate[set]();
  map.touchPitch[set]();
  if (on) { map.touchZoomRotate.enableRotation(); map.keyboard.enableRotation(); }
  else { map.touchZoomRotate.disableRotation(); map.keyboard.disableRotation(); }
}

/** Run `then` after this many seconds of the page being visible: a hidden tab draws nothing, so it is not late. */
function afterVisible(seconds: number, then: () => void): () => void {
  let seen = 0;
  const timer = setInterval(() => {
    if (document.hidden || ++seen < seconds) return;
    clearInterval(timer);
    then();
  }, 1000);
  return () => clearInterval(timer);
}

/** Watches for what goes wrong: records that cannot be drawn, a lost context, a background that does not come. */
function watch(map: MapLibre.Map, setBroken: (broken: boolean) => void, setBackground: (lost: Background) => void) {
  const got = new Set<string>(), failed = new Set<string>();
  const report = () => setBackground(failed.has("osm") && !got.has("osm") ? "map"
    : ["dem", "terrain"].some((id) => failed.has(id) && !got.has(id)) ? "terrain" : "");
  let slow = () => {}, lost = () => {};
  // Records are inline, so a map that has not drawn them by now is not going to.
  const stuck = afterVisible(20, () => setBroken(true));
  // Listening also keeps MapLibre from printing tile addresses, which say where someone is looking.
  map.on("error", (e) => {
    const id = (e as { sourceId?: string }).sourceId;
    if (id === "ev" || id === "ev-at" || id === "fi" || id === "pe") setBroken(true);
    else if (id) { failed.add(id); report(); }
  });
  map.on("sourcedata", (e) => { if (e.tile && e.tile.state !== "errored") { got.add(e.sourceId); report(); } });
  map.once("load", () => {
    stuck();
    setBroken(false);
    try { addBackground(map); } catch { failed.add("osm"); report(); }
    slow = afterVisible(12, () => { failed.add("osm").add("dem"); report(); });
  });
  map.on("webglcontextlost", () => { lost(); lost = afterVisible(3, () => setBroken(true)); });
  map.on("webglcontextrestored", () => { lost(); setBroken(false); });
  return () => { stuck(); slow(); lost(); };
}

/** Popup text is set as text, never as HTML: names and issuers come from outside. */
function popupBox(p: FeatureProps, others: Official[], onAsk: Props["onAsk"], onOther: (other: Official) => void): HTMLElement {
  const box = document.createElement("div");
  const add = (tag: "strong" | "p" | "button" | "a", text: string) => {
    const element = document.createElement(tag);
    element.textContent = text;
    box.append(element);
    return element;
  };
  add("strong", title(p));
  add("p", facts(p));
  if (p.layer === "fires" && onAsk) add("button", "Ask about this fire").onclick = () => onAsk(question(p));
  if (isHttps(p.url)) Object.assign(add("a", "Official source"), { href: p.url, target: "_blank", rel: "noreferrer" });
  if (others.length) add("p", "Also here:");
  for (const other of others) add("button", title(other.properties)).onclick = () => onOther(other);
  return box;
}

/** Every record by kind. With `onPick` each is a button that shows it on the map; without, its facts are written out. */
function Records({ data, onPick, onAsk }: { data: MapData | null; onPick?: (record: Official) => void; onAsk?: Props["onAsk"] }) {
  if (!data) return <p>Official records are not loaded yet.</p>;
  return LAYERS.map(({ layer, heading, kind, groups }) => {
    const state = data.layers[layer].state;
    if (state === "unavailable") return (
      <section key={layer}>
        <h3>{heading}</h3>
        <p>{kind} records could not be loaded. Missing records do not mean there are none.</p>
      </section>
    );
    return groups.map(([name, belongs]) => {
      const records = data.features.filter((f) => f.properties.layer === layer && belongs(f.properties));
      return (
        <section key={name}>
          <h3>{name}</h3>
          {state === "stale" && <p>{kind} records could not be refreshed. Showing an older copy.</p>}
          {!records.length && <p>None listed.</p>}
          <ul>
            {records.map((f) => {
              const p = f.properties;
              return (
                <li key={p.ref}>
                  {onPick ? <button onClick={() => onPick(f)}><strong>{title(p)}</strong><span>{facts(p)}</span></button> : <>
                    <strong>{title(p)}</strong>
                    <p>{facts(p)}</p>
                    {p.layer === "fires" && onAsk && <button onClick={() => onAsk(question(p))}>Ask about this fire</button>}
                    {isHttps(p.url) && <a href={p.url} target="_blank" rel="noreferrer">Official source</a>}
                  </>}
                </li>
              );
            })}
          </ul>
        </section>
      );
    });
  });
}

const LINK = { target: "_blank", rel: "noreferrer" };

export function FireMap(props: Props) {
  const { data, focus, pin, saved, onAsk, sites, padding, picking } = props;
  const box = useRef<HTMLDivElement>(null);
  const more = useRef<HTMLDetailsElement>(null);
  const aimed = useRef<Box | null>(null); // what the map was last asked to show, until someone moves it themselves
  const gl = useRef<Gl | null>(null);
  const popup = useRef<MapLibre.Popup | null>(null);
  const flown = useRef(0);
  const latest = useRef(props);
  latest.current = props;
  const [made, setMade] = useState(false);
  const [styles, setStyles] = useState(0); // counts style loads: the first, and one after a lost context returns
  const [drawn, setDrawn] = useState(false); // until then an empty map must not be read as "no records"
  const [broken, setBroken] = useState(false);
  const [background, setBackground] = useState<Background>("");
  const [three, setThree] = useState(false);
  const [picked, setPicked] = useState("");
  const [credit, setCredit] = useState(false); // on a phone: the whole credit rather than the short one

  function aim(map: MapLibre.Map, around: Box, duration?: number) {
    aimed.current = around;
    show(map, around, latest.current.padding ?? BARE, duration);
  }

  /** A popup for the first record, with the others at the same spot listed under it. */
  function open(records: Official[], at: [number, number], takeFocus = false) {
    const view = gl.current, [first, ...others] = records;
    if (!view || !first) return;
    popup.current?.remove();
    const ask = latest.current.onAsk && ((q: string) => latest.current.onAsk?.(q));
    const content = popupBox(first.properties, others, ask,
      (other) => open([other, ...records.filter((r) => r !== other)], at, true));
    const next = new view.ml.Popup({ closeOnClick: false, focusAfterOpen: false, maxWidth: "280px", offset: 16, padding: latest.current.padding })
      .setLngLat(at).setDOMContent(content).addTo(view.map);
    next.on("close", () => { if (popup.current === next) { popup.current = null; setPicked(""); } });
    next.getElement()?.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      next.remove();
      more.current?.querySelector("summary")?.focus();
    });
    popup.current = next;
    setPicked(first.properties.ref);
    if (takeFocus) content.querySelector<HTMLElement>("button, a")?.focus({ preventScroll: true });
  }

  function clicked(map: MapLibre.Map, e: MapLibre.MapMouseEvent) {
    const { data, onPin, picking, onTap } = latest.current;
    if (onTap && !picking) return onTap();
    popup.current?.remove();
    const { lng, lat } = e.lngLat;
    const spot = () => {
      if (inBC(lat, lng)) onPin?.({ label: "your pin", lat: +lat.toFixed(5), lon: +lng.toFixed(5), exact: true });
    };
    if (picking) return spot();
    const found = map.queryRenderedFeatures(e.point, { layers: CLICKABLE });
    const refs = new Set(found.map((f) => f.properties.ref));
    const hits = (data?.features ?? []).filter((f) => refs.has(f.properties.ref)).sort((a, b) => rank(a.properties) - rank(b.properties));
    const top = hits[0];
    if (top) open(hits, top.geometry.type === "Point" ? (top.geometry.coordinates as [number, number]) : [lng, lat]);
    // A tap on a fire asks about the fire, and one on an area's sign about the area: the sign is not where
    // the person is. A tap anywhere else, inside an area included, checks that spot.
    if (!hits.some((f) => f.properties.layer === "fires") && !found.some((f) => f.layer.id === "ev-at")) spot();
  }

  function pick(record: Official) {
    const view = gl.current, around = extent(positions(record.geometry));
    if (!view || !around) return;
    if (more.current) more.current.open = false;
    aim(view.map, around);
    const [[w, s], [e, n]] = around;
    open([record], [(w + e) / 2, (s + n) / 2], true);
  }

  function tilt() {
    const map = gl.current?.map;
    if (!map) return;
    const on = !three;
    try {
      if (on && !map.getSource("terrain")) map.addSource("terrain", TERRAIN);
      map.setTerrain(on ? { source: "terrain", exaggeration: 1.35 } : null);
      turning(map, on);
      map.easeTo({ pitch: on ? 58 : 0, bearing: on ? map.getBearing() : 0, duration: reducedMotion() ? 0 : 800 });
      setThree(on);
    } catch { setBackground("terrain"); }
  }

  useEffect(() => {
    let gone = false, unwatch = () => {};
    void (async () => {
      try {
        const [ml, worker] = await Promise.all([
          import("maplibre-gl"), // large: the page's words and status render without it
          import("maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url"),
          import("maplibre-gl/dist/maplibre-gl.css"),
        ]);
        if (gone) return;
        ml.setWorkerUrl(worker.default);
        ml.addProtocol("fonts", fonts);
        const { data, sites, padding } = latest.current;
        const start = extent((sites ?? []).map((s) => [s.lon, s.lat])) ?? PROVINCE;
        const map = new ml.Map({
          container: box.current!,
          style: firstStyle(recordData(data?.features ?? [], new Set())),
          bounds: start,
          fitBoundsOptions: { padding: Math.min(24, box.current!.clientHeight / 10), maxZoom: 10 },
          minZoom: 2, maxZoom: 16, maxPitch: 75, dragRotate: false, touchPitch: false,
          attributionControl: false, // the credit is ours, and shows whether or not the background arrives
          canvasContextAttributes: { antialias: true },
          locale: { "Map.Title": "Interactive map: arrow keys move it, plus and minus zoom" },
          transformRequest: (url) => ({ url, referrerPolicy: "no-referrer" }),
        });
        gl.current = { ml, map };
        aimed.current = start;
        if (padding) { map.setPadding(padding); show(map, start, padding, 0); }
        map.on("movestart", (e) => { if (e.originalEvent) aimed.current = null; });
        unwatch = watch(map, setBroken, setBackground);
        turning(map, false);
        map.addControl(new ml.ScaleControl({ unit: "metric" }), "bottom-right");
        map.setMissingStyleImageResolver(async (id) => {
          const image = await rasterise(id);
          if (image && !map.hasImage(id)) map.addImage(id, image, { pixelRatio: 2 });
        });
        map.on("style.load", () => setStyles((n) => n + 1));
        map.once("load", () => setDrawn(true));
        map.on("click", (e) => clicked(map, e));
        for (const layer of CLICKABLE) {
          map.on("mouseenter", layer, (e) => {
            const p = e.features?.[0]?.properties;
            map.getCanvas().style.cursor = "pointer";
            map.getCanvas().title = !p ? "" : layer === "ev-at" ? `Evacuation ${p.status}: ${p.name}`
              : layer.startsWith("fi") ? `${p.name}, ${p.status}` : "";
          });
          map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; map.getCanvas().title = ""; });
        }
        setMade(true);
      } catch {
        if (!gone) setBroken(true);
      }
    })();
    return () => { gone = true; unwatch(); gl.current?.map.remove(); gl.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const map = gl.current?.map;
    if (!map) return;
    const records = recordData(data?.features ?? [], new Set([...(focus?.refs ?? []), picked]));
    for (const [id, shapes] of Object.entries(records)) map.getSource<MapLibre.GeoJSONSource>(id)?.setData(shapes);
  }, [made, styles, data, focus, picked]);

  useEffect(() => { popup.current?.remove(); }, [data]); // its facts may be out of date
  useEffect(() => { latest.current.onBroken?.(broken); }, [broken]);

  // Pin mode by keyboard: the arrows move the map under a cross, Enter checks what is under it, and the focus goes back.
  useEffect(() => {
    const from = document.activeElement as HTMLElement | null, canvas = gl.current?.map.getCanvas();
    if (!picking || !canvas || !from?.matches(":focus-visible")) return;
    canvas.tabIndex = 0;
    canvas.focus();
    return () => { if (document.activeElement === canvas) from.focus(); };
  }, [made, !!picking]); // eslint-disable-line react-hooks/exhaustive-deps

  // What lies over the map changed: what was asked for stays in the middle of what is left.
  useEffect(() => {
    const map = gl.current?.map;
    if (!map || !padding) return;
    if (!aimed.current) return void map.easeTo({ padding, duration: reducedMotion() ? 0 : 200 });
    map.setPadding(padding);
    show(map, aimed.current, padding, 300);
  }, [made, padding?.top, padding?.right, padding?.bottom, padding?.left]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const view = gl.current;
    if (!view) return;
    const mark = (p: Place, kind: string, label: string) => {
      const element = document.createElement("div");
      element.className = `mark ${kind}`;
      element.setAttribute("role", "img");
      element.setAttribute("aria-label", label);
      return new view.ml.Marker({ element }).setLngLat([p.lon, p.lat]).addTo(view.map);
    };
    const at = pin ?? focus?.at;
    const marks = [...saved.map((p) => mark(p, "saved", `Saved place: ${p.label}`)), ...(at ? [mark(at, "pin", at.label)] : [])];
    return () => marks.forEach((m) => m.remove());
  }, [made, pin, saved, focus]);

  useEffect(() => {
    const at = pin ?? focus?.at;
    gl.current?.map.getSource<MapLibre.GeoJSONSource>("spots")?.setData(spots([...(sites ?? []), ...saved, ...(at ? [at] : [])]));
  }, [made, styles, sites, saved, pin, focus]);

  const numbered = JSON.stringify(sites ?? []); // a new array of the same sites must not steal keyboard focus
  useEffect(() => {
    const view = gl.current;
    if (!view) return;
    const met = new Map<string, number>();
    const marks = (sites ?? []).map((site) => {
      // Buildings known only by their town share its centre: each is set beside the last, so that all can be read.
      const spot = `${site.lon},${site.lat}`, nth = met.get(spot) ?? 0;
      met.set(spot, nth + 1);
      const element = document.createElement("button");
      element.type = "button";
      element.className = `site ${site.level}`;
      element.textContent = String(site.n);
      element.style.zIndex = String(1000 - site.n); // the most urgent lies on top
      if (site.level === "unknown") { // a mark that reads without colour
        const mark = element.appendChild(document.createElement("span"));
        mark.textContent = "?";
        mark.setAttribute("aria-hidden", "true");
      }
      element.setAttribute("aria-label", `${site.n}: ${site.name}${SITE_STATUS[site.level] ?? ""}`);
      element.onclick = (e) => { e.stopPropagation(); latest.current.onSite?.(site.id); }; // not a pin as well
      return new view.ml.Marker({ element, offset: [(nth % 3) * 25, Math.floor(nth / 3) * 25] }).setLngLat([site.lon, site.lat]).addTo(view.map);
    });
    return () => marks.forEach((m) => m.remove());
  }, [made, numbered]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { // a new focus moves the map, once; a focus on nothing shows all the sites again
    const map = gl.current?.map;
    if (!map || !focus || flown.current === focus.n) return;
    const around = focus.province ? PROVINCE
      : focusBox(focus, latest.current.data) ?? extent((latest.current.sites ?? []).map((s) => [s.lon, s.lat]));
    if (around) { flown.current = focus.n; aim(map, around); }
  }, [made, focus?.n]); // eslint-disable-line react-hooks/exhaustive-deps

  const spread = sites?.map((s) => `${s.lon},${s.lat}`).join(";");
  useEffect(() => {
    const map = gl.current?.map, around = extent((sites ?? []).map((s) => [s.lon, s.lat]));
    if (map && !focus && around) aim(map, around);
  }, [made, spread]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const map = gl.current?.map;
    if (!map) return;
    const tell = () => {
      const { sites, onView, padding: cover = BARE } = latest.current;
      if (!onView) return;
      const bounds = map.getBounds(), { clientWidth: w, clientHeight: h } = map.getContainer();
      onView((sites ?? []).filter(({ lon, lat }) => {
        const { x, y } = map.project([lon, lat]);
        // The bounds alone are too generous on a tipped map, and the screen position alone behind its horizon.
        // A site under the panel or the bar is as good as off the map.
        return !(bounds.contains([lon, lat]) && x >= cover.left && x <= w - cover.right && y >= cover.top && y <= h - cover.bottom);
      }).map((s) => s.id));
    };
    map.on("moveend", tell);
    if (!map.isMoving()) tell(); // a map on its way says when it gets there
    return () => { map.off("moveend", tell); };
  }, [made, numbered, padding?.left, padding?.bottom]);

  useEffect(() => { // a printed WebGL canvas comes out blank: print a still of it, the same size so markers line up
    let picture: HTMLImageElement | null = null;
    const thaw = () => {
      if (!picture) return;
      (picture.previousElementSibling as HTMLElement).style.visibility = "";
      picture.remove();
      picture = null;
    };
    const freeze = () => {
      const map = gl.current?.map;
      if (!map || picture) return;
      try {
        map.redraw(); // the canvas can be read only straight after it is drawn
        const canvas = map.getCanvas();
        picture = new Image();
        picture.src = canvas.toDataURL();
        picture.alt = "";
        picture.className = "map-still";
        Object.assign(picture.style, { width: canvas.style.width, height: canvas.style.height });
        canvas.after(picture);
        canvas.style.visibility = "hidden";
      } catch { picture = null; }
    };
    window.addEventListener("beforeprint", freeze);
    window.addEventListener("afterprint", thaw);
    return () => { window.removeEventListener("beforeprint", freeze); window.removeEventListener("afterprint", thaw); };
  }, []);

  const missing = data ? LAYERS.filter((l) => data.layers[l.layer].state === "unavailable").map((l) => l.short) : [];
  const zoom = (way: "zoomIn" | "zoomOut") => () => { aimed.current = null; gl.current?.map[way]({ duration: reducedMotion() ? 0 : 300 }); };
  const { top, right, bottom, left } = padding ?? BARE;
  const covered = { "--over": `${top}px`, "--right": `${right}px`, "--under": `${bottom}px`, "--left": `${left}px` } as CSSProperties;
  return (
    <div className={picking ? "map picking" : "map"} style={covered}>
      <div ref={box} className="gl" role="region" aria-label="Map of wildfires and evacuation areas" inert={broken}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || !picking || e.target !== gl.current?.map.getCanvas()) return;
          e.preventDefault(); // or the same Enter would press the button that gets the focus back
          const { lat, lng } = gl.current!.map.getCenter();
          if (inBC(lat, lng)) props.onPin?.({ label: "your pin", lat: +lat.toFixed(5), lon: +lng.toFixed(5), exact: true });
        }} />
      {broken ? (
        <div className="map-fallback">
          <p role="alert">The map can’t be drawn on this device. The records are listed here instead.</p>
          <Records data={data} onAsk={onAsk} />
        </div>
      ) : (
        <>
          <div className="map-top">
            {picking && <p className="map-note pick" role="status">{picking}<span className="keys"> Arrow keys move the map. Enter checks the cross.</span></p>}
            {!drawn && <p className="map-note" role="status">Records are not drawn on the map yet.</p>}
            {!data && <p className="map-note" role="status">Official records are not loaded yet.</p>}
            {missing.length > 0 && <p className="map-note" role="status">Could not load {missing.join(", ")}. Missing records do not mean there are none.</p>}
            {background && <p className="map-note" role="status">{background === "map" ? "Background map" : "Terrain"} unavailable. Official records are still drawn.</p>}
          </div>
          {picking && <span className="cross" aria-hidden="true" />}
          <div className="map-tools">
            <button aria-label="Zoom in" onClick={zoom("zoomIn")}><Icon name="plus" weight={2} /></button>
            <button aria-label="Zoom out" onClick={zoom("zoomOut")}><Icon name="minus" weight={2} /></button>
            <button aria-pressed={three} disabled={!made} onClick={tilt}>3D</button>
            <details ref={more} className="map-more" onKeyDown={(e) => {
              if (e.key !== "Escape" || !more.current!.open) return;
              e.stopPropagation();
              more.current!.open = false;
              more.current!.querySelector("summary")!.focus();
            }}>
              <summary title="Legend and records on this map"><Icon name="layers" /><span className="sr">Legend and records on this map</span></summary>
              <div className="map-card">
                <ul className="legend" aria-label="Map legend">
                  <li><img src={ICONS.ooc.url} alt="" />Out of Control</li>
                  <li><img src={ICONS.held.url} alt="" />Being Held</li>
                  <li><img src={ICONS.under.url} alt="" />Under Control</li>
                  <li><img src={ICONS.order.url} alt="" /><span className="swatch order" />Order</li>
                  <li><img src={ICONS.alert.url} alt="" /><span className="swatch alert" />Alert</li>
                  <li><span className="swatch perimeter" />Mapped perimeter</li>
                </ul>
                <h2>Records on this map</h2>
                <Records data={data} onPick={made ? pick : undefined} onAsk={onAsk} />
              </div>
            </details>
          </div>
        </>
      )}
      <div className="map-foot">
        <button className="short-credit" aria-expanded={credit} onClick={() => setCredit(!credit)}>© OpenMapTiles<br />© OpenStreetMap</button>
        <p className={credit ? "map-credit all" : "map-credit"}>
          <a href="https://registry.opendata.aws/terrain-tiles/" {...LINK}>Terrain Tiles</a>, <a href="https://openfreemap.org/" {...LINK}>OpenFreeMap</a>,{" "}
          © <a href="https://openmaptiles.org/" {...LINK}>OpenMapTiles</a>, © <a href="https://www.openstreetmap.org/copyright" {...LINK}>OpenStreetMap contributors</a>.{" "}
          B.C. data: <a href="https://www2.gov.bc.ca/gov/content?id=A519A56BC2BF44E4A008B33FCF527F61" {...LINK}>Open Government Licence – B.C.</a>
        </p>
        {props.children}
      </div>
    </div>
  );
}
