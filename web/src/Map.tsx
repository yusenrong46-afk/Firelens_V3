import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef, useState } from "react";
import type { FeatureProps, MapData, Place } from "./api";
import bc from "./bc.json";

export type Focus = { refs: string[]; at?: Place; km?: number; n: number };
type Props = {
  data: MapData | null; focus: Focus | null; pin: Place | null; saved: Place[];
  onPin: (place: Place) => void; onAsk: (question: string) => void;
};

const HOME: L.LatLngBoundsLiteral = [[48.2, -139.1], [60, -114]];
const FIRE: Record<string, string> = { "Out of Control": "ooc", "Being Held": "held", "Under Control": "under" };

function style(p: FeatureProps, on: boolean): L.PathOptions {
  if (p.layer === "evacuations") {
    const order = p.status === "Order";
    return { color: order ? "#b3123a" : "#a85a00", weight: on ? 4 : 2, fillColor: order ? "#d81b4a" : "#f0a020",
      fillOpacity: 0.28, ...(order ? {} : { dashArray: "7 5" }) };
  }
  return { color: "#3b2a20", weight: on ? 3 : 1.5, dashArray: "2 5", fillColor: "#3b2a20", fillOpacity: 0.12 };
}

function icon(p: FeatureProps, on: boolean): L.DivIcon {
  return L.divIcon({
    className: "", iconSize: [28, 28],
    html: `<span class="fire ${FIRE[p.status] ?? "under"}${on ? " on" : ""}"></span>`,
  });
}

function popup(p: FeatureProps, onAsk: (q: string) => void): HTMLElement {
  const box = document.createElement("div");
  const line = (tag: string, text: string) => { const e = document.createElement(tag); e.textContent = text; box.append(e); return e; };
  line("strong", p.layer === "evacuations" ? `Evacuation ${p.status}: ${p.name}` : p.name);
  line("p", [p.layer === "evacuations" ? p.issuer : p.status, p.size, p.updated && `updated ${p.updated}`].filter(Boolean).join(" · "));
  if (p.layer === "fires") line("button", "Ask about this fire").onclick = () => onAsk(`Tell me about the ${p.name} fire.`);
  const a = line("a", "Official source") as HTMLAnchorElement;
  if (/^https:\/\//.test(p.url)) Object.assign(a, { href: p.url, target: "_blank", rel: "noreferrer" });
  return box;
}

export function FireMap({ data, focus, pin, saved, onPin, onAsk }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const records = useRef<L.LayerGroup | null>(null);
  const marks = useRef<L.LayerGroup | null>(null);
  const calls = useRef({ onPin, onAsk });
  calls.current = { onPin, onAsk };
  const [noTiles, setNoTiles] = useState(false);

  useEffect(() => {
    const m = L.map(box.current!, { zoomControl: false, minZoom: 4, maxZoom: 15 }).fitBounds([[48.6, -130], [58.5, -116]]);
    L.control.zoom({ position: "topright" }).addTo(m);
    L.control.scale({ imperial: false, position: "topright" }).addTo(m);
    m.createPane("land").style.zIndex = "150"; // under the tiles: seen only when they fail
    L.geoJSON(bc as GeoJSON.Geometry, { pane: "land", interactive: false, style: { color: "#5f7a70", weight: 1.5, fillColor: "#e9ede4", fillOpacity: 1 } }).addTo(m);
    let ok = false;
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 15, referrerPolicy: "origin", className: "tiles",
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · B.C. data: <a href="https://www2.gov.bc.ca/gov/content?id=A519A56BC2BF44E4A008B33FCF527F61">Open Government Licence – B.C.</a>',
    }).on("tileload", () => { ok = true; setNoTiles(false); }).on("tileerror", () => { if (!ok) setNoTiles(true); }).addTo(m);
    m.on("click", (e) => {
      if (L.latLngBounds(HOME).contains(e.latlng))
        calls.current.onPin({ label: "your pin", lat: +e.latlng.lat.toFixed(5), lon: +e.latlng.lng.toFixed(5), exact: true });
    });
    records.current = L.layerGroup().addTo(m);
    marks.current = L.layerGroup().addTo(m);
    map.current = m;
    const resize = new ResizeObserver(() => m.invalidateSize());
    resize.observe(box.current!);
    return () => { resize.disconnect(); m.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const group = records.current!;
    group.clearLayers();
    const order = { perimeters: 0, evacuations: 1, fires: 2 };
    for (const f of [...(data?.features ?? [])].sort((a, b) => order[a.properties.layer] - order[b.properties.layer])) {
      const p = f.properties, on = focus?.refs.includes(p.ref) ?? false;
      L.geoJSON(f, {
        style: () => style(p, on), bubblingMouseEvents: p.layer !== "fires",
        pointToLayer: (_, at) => L.marker(at, { icon: icon(p, on), title: `${p.name}, ${p.status}`, alt: `${p.name}, ${p.status}` }),
      } as L.GeoJSONOptions).bindPopup(() => popup(p, (q) => calls.current.onAsk(q))).addTo(group);
    }
  }, [data, focus]);

  useEffect(() => {
    const group = marks.current!;
    group.clearLayers();
    const add = (p: Place, kind: string) =>
      L.marker([p.lat, p.lon], { interactive: false, keyboard: false, icon: L.divIcon({ className: "", iconSize: [22, 22], html: `<span class="mark ${kind}"></span>` }) }).addTo(group);
    saved.forEach((p) => add(p, "saved"));
    if (pin) add(pin, "pin");
    else if (focus?.at) add(focus.at, "pin");
  }, [pin, saved, focus]);

  useEffect(() => {
    if (!focus || !map.current) return;
    const bounds = L.latLngBounds([]);
    if (focus.at) bounds.extend(L.latLng(focus.at.lat, focus.at.lon).toBounds((focus.km ?? 25) * 2000));
    if (focus.refs.length && data) {
      const picked = data.features.filter((f) => focus.refs.includes(f.properties.ref));
      if (picked.length) bounds.extend(L.geoJSON(picked).getBounds());
    }
    if (bounds.isValid()) {
      const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
      map.current.flyToBounds(bounds.pad(0.15), { maxZoom: 11, animate: !still, duration: 0.8 });
    }
  }, [focus?.n]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="map">
      <div ref={box} className="leaflet" role="region" aria-label="Map of wildfires and evacuation areas" />
      {noTiles && <p className="map-note">Background map unavailable. Fires and evacuation areas are still shown.</p>}
      <ul className="legend" aria-label="Map legend">
        <li><span className="fire ooc" />Out of Control</li><li><span className="fire held" />Being Held</li>
        <li><span className="fire under" />Under Control</li>
        <li><span className="swatch order" />Order</li><li><span className="swatch alert" />Alert</li>
        <li><span className="swatch perimeter" />Mapped perimeter</li>
      </ul>
    </div>
  );
}
