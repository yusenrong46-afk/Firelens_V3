// api.ts and this map name GeoJSON types globally; they come with maplibre-gl.
/// <reference types="geojson" />
/**
 * FireLens's own map style. Terrain first, water second, labels only where they help someone find
 * themselves; everything saturated on it is a wildfire record.
 *
 * It comes in two parts so that records never wait for the background: `firstStyle` holds nothing
 * remote, and `addBackground` slides the terrain and streets in underneath once that is on screen.
 * Only types come from maplibre-gl here, so this file does not pull the library into the page.
 */
import type {
  ExpressionSpecification, FilterSpecification, LayerSpecification, Map as GlMap, SourceSpecification, StyleSpecification,
} from "maplibre-gl";
import type { MapData } from "./api";
import bc from "./bc.json";

const VECTOR = "https://tiles.openfreemap.org/planet";
const FONTS = "fonts://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf";
/** Height data. 3D asks for its own copy, only when 3D is asked for. */
export const TERRAIN: SourceSpecification = {
  type: "raster-dem", tiles: ["https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"],
  encoding: "terrarium", tileSize: 256, maxzoom: 12,
};

// Fire stages differ by shape as well as colour: filled, thick ring, ring with a dot. The signs that stand
// for an evacuation area differ from those and from each other: eight sides for an order, three for an alert.
const svg = (size: number, body: string) => ({
  size,
  url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">${body}</svg>`)}`,
});
const FLAME = "M20 5c1 6 9 9 9 18a9 9 0 0 1-18 0c0-4 2-6 4-9 0 3 1 5 3 5 3 0 3-7 2-14z";
export const ICONS = {
  ooc: svg(40, `<circle cx="20" cy="20" r="18" fill="#c62d00" stroke="#fff" stroke-width="3"/><path d="${FLAME}" fill="#fff" transform="translate(3.4 2.6) scale(.83)"/>`),
  held: svg(40, `<circle cx="20" cy="20" r="15" fill="#fff" stroke="#c62d00" stroke-width="5"/><path d="${FLAME}" fill="#c62d00" transform="translate(6 5) scale(.7)"/>`),
  under: svg(40, `<circle cx="20" cy="20" r="12" fill="#fff" stroke="#55605f" stroke-width="4"/><circle cx="20" cy="20" r="4.5" fill="#55605f"/>`),
  order: svg(30, `<path d="M9 2h12l7 7v12l-7 7H9l-7-7V9z" fill="#a50d26" stroke="#fff" stroke-width="3"/><path d="M13 7h4l-.8 10h-2.4zM15 19a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 1 0 0-4.6z" fill="#fff"/>`),
  alert: svg(30, `<path d="M15 3 28 26.5H2z" fill="#ffc53d" stroke="#14181a" stroke-width="2.5" stroke-linejoin="round"/><path d="M13.5 11h3l-.5 8h-2zM15 20.5a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 1 0 0-3.6z" fill="#14181a"/>`),
  // Four lines running past the edges, 8 apart, so that tiles join: the stripes must not break up.
  hatch: svg(16, `<path d="M-2 6 6-2M-2 14 14-2M2 18 18 2M10 18 18 10" stroke="#7a4b00" stroke-width="2.4" opacity=".6"/>`),
  spot: svg(34, ""), // nothing to see: it keeps names clear of a building's number or a pin, which lie over the map
  burn: svg(12, `<circle cx="3" cy="3" r="1.3" fill="#7a2400"/><circle cx="9" cy="9" r="1.3" fill="#7a2400"/>`),
};

/**
 * Fetches the letters for street names. MapLibre holds back a street tile until it has them, so a font host
 * that never answers would hide the streets too: give up after a while, and the device's own font is used.
 */
export async function fonts({ url }: { url: string }): Promise<{ data: ArrayBuffer }> {
  const response = await fetch(url.replace("fonts:", "https:"), { referrerPolicy: "no-referrer", signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error("no font");
  return { data: await response.arrayBuffer() };
}

/** An icon as pixels, at twice its size. MapLibre asks for each the first time a record needs it. */
export async function rasterise(id: string): Promise<ImageData | null> {
  const icon = ICONS[id as keyof typeof ICONS];
  if (!icon) return null;
  const image = new Image();
  await new Promise((done, failed) => { image.onload = done; image.onerror = failed; image.src = icon.url; });
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = icon.size * 2;
  const pen = canvas.getContext("2d");
  if (!pen) return null;
  pen.drawImage(image, 0, 0, canvas.width, canvas.height);
  return pen.getImageData(0, 0, canvas.width, canvas.height);
}

type Stops = (number | string)[];
const exp = (...stops: Stops) => ["interpolate", ["exponential", 1.4], ["zoom"], ...stops] as unknown as ExpressionSpecification;
const lin = (...stops: Stops) => ["interpolate", ["linear"], ["zoom"], ...stops] as unknown as ExpressionSpecification;
const is = (property: string, value: string | boolean) => ["==", ["get", property], value] as unknown as ExpressionSpecification;
const cls = (...classes: string[]) => ["match", ["get", "class"], classes, true, false] as unknown as ExpressionSpecification;

/**
 * Where the sign for an area goes, a point inside its largest part, and the zoom at which that part is
 * about 32 pixels across and speaks for itself.
 */
function signAt(shape: GeoJSON.Geometry): { at: number[]; upto: number } | null {
  const parts = (g: GeoJSON.Geometry): number[][][][] =>
    g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates
    : g.type === "GeometryCollection" ? g.geometries.flatMap(parts) : [];
  const box = (ring: number[][]) => {
    const x = ring.map((p) => p[0]!), y = ring.map((p) => p[1]!);
    return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)] as const;
  };
  const size = ([w, s, e, n]: readonly [number, number, number, number]) => (e - w) * (n - s);
  const rings = parts(shape).filter((p) => p[0]?.length).sort((a, b) => size(box(b[0]!)) - size(box(a[0]!)))[0];
  if (!rings) return null;
  const [w, s, e, n] = box(rings[0]!);
  // The middle of the widest stretch of the area along its middle latitude: inside, whatever its shape.
  const y = (s + n) / 2;
  const crossings = rings.flatMap((ring) => ring.slice(1).flatMap((b, i) => {
    const [ax, ay] = ring[i] as [number, number], [bx, by] = b as [number, number];
    return (ay <= y) !== (by <= y) ? [ax + ((y - ay) / (by - ay)) * (bx - ax)] : [];
  })).sort((a, b) => a - b);
  let at = rings[0]![0]!, widest = 0;
  for (let i = 0; i + 1 < crossings.length; i += 2) {
    const [from, to] = [crossings[i]!, crossings[i + 1]!];
    if (to - from > widest) [at, widest] = [[(from + to) / 2, y], to - from];
  }
  const mercator = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) / (2 * Math.PI);
  const across = Math.max((e - w) / 360, mercator(n) - mercator(s), 1e-9); // as a share of the world's width
  return { at, upto: Math.log2(32 / (512 * across)) };
}

/** What the map draws from the records: only what styling and clicking need. `on` marks a focused record. */
export function recordData(features: MapData["features"], on: ReadonlySet<string>) {
  const layer = (name: string): GeoJSON.FeatureCollection => ({
    type: "FeatureCollection",
    features: features.filter((f) => f.properties.layer === name).map((f) => {
      const { ref, name: label, status } = f.properties;
      return { type: "Feature", geometry: f.geometry, properties: { ref, name: label, status, on: on.has(ref) } };
    }),
  });
  const fires = layer("fires"), areas = layer("evacuations");
  const signs: GeoJSON.FeatureCollection = {
    type: "FeatureCollection",
    features: areas.features.flatMap((f) => {
      const sign = signAt(f.geometry);
      return sign ? [{ type: "Feature", geometry: { type: "Point", coordinates: sign.at }, properties: { ...f.properties, upto: sign.upto } }] : [];
    }),
  };
  // Names have a source of their own: a tile waits for its fonts, and the icons must not.
  return { pe: layer("perimeters"), ev: areas, "ev-at": signs, fi: fires, "fi-name": fires };
}

/** Where numbers and pins lie, for the names to keep clear of. */
export const spots = (at: { lon: number; lat: number }[]): GeoJSON.Feature => ({
  type: "Feature", properties: {}, geometry: { type: "MultiPoint", coordinates: at.map((p) => [p.lon, p.lat]) },
});

/** Where a click finds a record. */
export const CLICKABLE = ["ev-at", "fi", "fi-name", "or-f", "al-f", "pe-f"];
const FIRST_AREA = "pe-f", FIRST_POINT = "fi-on"; // the background goes under the first, labels under the second

const ORDER = is("status", "Order"), ALERT = is("status", "Alert");
const thick = (focused: number, usual: number) => ["case", is("on", true), focused, usual] as unknown as ExpressionSpecification;
const byStatus = (...pairs: (string | number)[]) =>
  ["match", ["get", "status"], ...pairs] as unknown as ExpressionSpecification;
const edge = { "line-join": "round" } as const;

/** Fills fade as you zoom in so streets stay readable. An area's edge can be off the screen there, so its fill stays plain to see. */
const RECORDS: LayerSpecification[] = [
  { id: "pe-f", type: "fill", source: "pe", paint: { "fill-color": "#8a2f0a", "fill-opacity": lin(10, 0.22, 13, 0.12, 15, 0.07) } },
  { id: "pe-p", type: "fill", source: "pe", paint: { "fill-pattern": "burn", "fill-opacity": lin(10, 0.75, 14, 0.35) } },
  { id: "pe-l", type: "line", source: "pe", layout: edge, paint: { "line-color": "#7a2400", "line-width": thick(4.5, 2), "line-dasharray": [1.5, 0.8] } },
  { id: "al-f", type: "fill", source: "ev", filter: ALERT, paint: { "fill-color": "#ffb914", "fill-opacity": lin(10, 0.42, 13, 0.3, 15, 0.24) } },
  { id: "al-p", type: "fill", source: "ev", filter: ALERT, paint: { "fill-pattern": "hatch", "fill-opacity": lin(10, 0.55, 14, 0.4) } },
  { id: "or-f", type: "fill", source: "ev", filter: ORDER, paint: { "fill-color": "#c4112f", "fill-opacity": lin(10, 0.42, 13, 0.32, 15, 0.28) } },
  { id: "ev-c", type: "line", source: "ev", layout: edge, paint: { "line-color": "#fff", "line-width": thick(11, 6), "line-opacity": 0.9 } },
  { id: "al-l", type: "line", source: "ev", filter: ALERT, layout: edge, paint: { "line-color": "#8a5600", "line-width": thick(6, 3), "line-dasharray": [3, 1.6] } },
  { id: "or-l", type: "line", source: "ev", filter: ORDER, layout: edge, paint: { "line-color": "#a50d26", "line-width": thick(6.5, 3.5) } },
  { id: "fi-on", type: "circle", source: "fi", filter: is("on", true), paint: { "circle-radius": 25, "circle-color": "#ffffff", "circle-opacity": 0.55, "circle-stroke-color": "#14181a", "circle-stroke-width": 3 } },
  // Under the icons, so that a name gives way to an icon and never covers one.
  {
    id: "fi-name", type: "symbol", source: "fi-name",
    layout: {
      "text-field": ["step", ["zoom"], "", 6.4, ["get", "name"]], "text-font": ["Noto Sans Bold"], "text-size": 13,
      // Far enough down to clear its own icon, and the ring when focused: closer, and it is never drawn.
      "text-offset": ["case", is("on", true), ["literal", [0, 2.4]], ["literal", [0, 1.9]]],
      "text-anchor": "top", "symbol-sort-key": byStatus("Out of Control", 0, "Being Held", 1, 2),
    },
    paint: { "text-color": "#8a1f00", "text-halo-color": "#fffaf2", "text-halo-width": 2 },
  },
  {
    id: "fi", type: "symbol", source: "fi",
    layout: {
      "icon-image": byStatus("Out of Control", "ooc", "Being Held", "held", "under"), "icon-size": lin(4, 0.7, 9, 1),
      "icon-allow-overlap": true, "symbol-sort-key": byStatus("Out of Control", 3, "Being Held", 2, 1),
    },
  },
  // On top of everything, and never dropped: an order over an alert. A little up and to the right, as the
  // fire behind an order is often at the same spot and must still show.
  {
    id: "ev-at", type: "symbol", source: "ev-at", filter: ["<", ["zoom"], ["get", "upto"]],
    layout: {
      "icon-image": byStatus("Order", "order", "alert"), "icon-size": lin(4, 0.85, 9, 1), "icon-offset": [15, -15],
      "icon-allow-overlap": true, "symbol-sort-key": byStatus("Order", 1, 0),
    },
  },
  { id: "spots", type: "symbol", source: "spots", layout: { "icon-image": "spot", "icon-allow-overlap": true } },
];

const OUTLINE: GeoJSON.Feature = { type: "Feature", properties: {}, geometry: bc as GeoJSON.Polygon };

/** Everything here is inline: no source, font or sprite to wait for. Record names use the device's own font. */
export function firstStyle(records: ReturnType<typeof recordData>): StyleSpecification {
  const sources: Record<string, SourceSpecification> = { bc: { type: "geojson", data: OUTLINE }, spots: { type: "geojson", data: spots([]) } };
  for (const [id, data] of Object.entries(records)) sources[id] = { type: "geojson", data };
  return {
    version: 8, sources,
    sky: { "sky-color": "#a9cde0", "horizon-color": "#eef2ea", "fog-color": "#e8ece2", "sky-horizon-blend": 0.6, "horizon-fog-blend": 0.6, "fog-ground-blend": 0.75 },
    layers: [
      { id: "land", type: "background", paint: { "background-color": "#cfdcdf" } },
      { id: "bc", type: "fill", source: "bc", paint: { "fill-color": "#dfe5ce" } },
      { id: "bc-line", type: "line", source: "bc", paint: { "line-color": "#5f7a70", "line-width": 1.5 } },
      ...RECORDS,
    ],
  };
}

// The sea floor is drawn as water in case the street tiles, which hold the water, do not arrive.
const HEIGHTS = [
  "interpolate", ["linear"], ["elevation"], -60, "#a3c6d8", -15, "#cddabb", 250, "#d6dfc0", 500, "#dfe3c6", 900, "#e6e4cd",
  1400, "#e9e1d2", 1900, "#ece6dd", 2400, "#f7f5f2", 3200, "#ffffff",
] as unknown as ExpressionSpecification;
/** Washes out everything outside B.C. Gone by street level, where the bundled outline is too coarse for a coast. */
const BEYOND: GeoJSON.Feature = {
  type: "Feature", properties: {},
  geometry: { type: "Polygon", coordinates: [[[-180, 30], [-80, 30], [-80, 75], [-180, 75], [-180, 30]], bc.coordinates[0]!] },
};

const name: ExpressionSpecification = ["coalesce", ["get", "name:en"], ["get", "name"]];
const MOTORWAY = cls("motorway", "trunk"), PRIMARY = cls("primary"), SECONDARY = cls("secondary", "tertiary"), MINOR = cls("minor", "service");
const road = (id: string, filter: ExpressionSpecification, color: string, width: ExpressionSpecification, minzoom: number): LayerSpecification => ({
  id, type: "line", source: "osm", "source-layer": "transportation", minzoom,
  filter: ["all", filter, ["!=", ["get", "brunnel"], "tunnel"]] as unknown as FilterSpecification,
  layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": color, "line-width": width },
});
const water = { "text-color": "#2c6483", "text-halo-color": "#a9cede", "text-halo-width": 1 };
const waterName = (id: string, geometry: "Point" | "LineString", placement: "point" | "line"): LayerSpecification => ({
  id, type: "symbol", source: "osm", "source-layer": "water_name", minzoom: 5, filter: ["==", ["geometry-type"], geometry],
  layout: {
    "text-field": name, "text-font": ["Noto Sans Italic"], "text-size": lin(5, 11, 10, 14.5), "text-letter-spacing": 0.08,
    "text-max-width": 7, "symbol-placement": placement, "symbol-spacing": 400,
  },
  paint: water,
});
const around = { "text-variable-anchor": ["center", "top", "bottom", "left", "right"] as ("center" | "top" | "bottom" | "left" | "right")[], "text-justify": "auto" as const };

const BACKGROUND_SOURCES: Record<string, SourceSpecification> = {
  dem: TERRAIN, beyond: { type: "geojson", data: BEYOND }, osm: { type: "vector", url: VECTOR },
};
const GROUND: LayerSpecification[] = [
  { id: "height", type: "color-relief", source: "dem", paint: { "color-relief-color": HEIGHTS } },
  { id: "forest", type: "fill", source: "osm", "source-layer": "landcover", filter: cls("wood"), paint: { "fill-antialias": false, "fill-color": "#7da06d", "fill-opacity": lin(5, 0.1, 9, 0.2, 13, 0.24) } },
  { id: "ice", type: "fill", source: "osm", "source-layer": "landcover", filter: cls("ice"), paint: { "fill-color": "#fbfdff", "fill-opacity": 0.8 } },
  { id: "beyond", type: "fill", source: "beyond", paint: { "fill-color": "#f1f1ea", "fill-opacity": lin(8, 0.62, 11, 0), "fill-antialias": false } },
  { id: "town", type: "fill", source: "osm", "source-layer": "landuse", filter: cls("residential", "commercial", "industrial", "retail", "suburb", "neighbourhood"), paint: { "fill-color": "#efe3d3", "fill-opacity": lin(6, 0.5, 10, 0.85) } },
  {
    id: "shade", type: "hillshade", source: "dem",
    paint: {
      "hillshade-method": "multidirectional", "hillshade-illumination-direction": [270, 315, 0, 45], "hillshade-illumination-altitude": [32, 34, 32, 30],
      "hillshade-shadow-color": ["#2f4a5c80", "#2c465a80", "#3f566680", "#50647080"], "hillshade-highlight-color": ["#fffaf066", "#fff7e666", "#ffffff55", "#ffffff44"],
      "hillshade-exaggeration": lin(4, 0.42, 8, 0.5, 12, 0.36),
    },
  },
  { id: "park", type: "line", source: "osm", "source-layer": "park", minzoom: 8, paint: { "line-color": "#5c8a58", "line-opacity": 0.45, "line-width": lin(8, 0.8, 12, 2) } },
  { id: "river", type: "line", source: "osm", "source-layer": "waterway", filter: cls("river"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#74a9c4", "line-width": exp(5, 0.5, 9, 1.4, 13, 4) } },
  { id: "stream", type: "line", source: "osm", "source-layer": "waterway", minzoom: 11, filter: cls("stream", "canal"), paint: { "line-color": "#8bb8cd", "line-width": exp(11, 0.5, 14, 1.6) } },
  { id: "water", type: "fill", source: "osm", "source-layer": "water", paint: { "fill-color": lin(4, "#94c1d6", 9, "#8abbd2"), "fill-outline-color": "#5f98b4" } },
  { id: "building", type: "fill", source: "osm", "source-layer": "building", minzoom: 13.5, paint: { "fill-color": "#d9cbb8", "fill-outline-color": "#c4b39c" } },
  road("minor-case", MINOR, "#c9bda8", exp(11, 0.8, 14, 4, 16, 11), 11),
  road("second-case", SECONDARY, "#b8a88d", exp(8.5, 0.8, 11, 2.6, 14, 7, 16, 15), 8.5),
  road("primary-case", PRIMARY, "#a98d5d", exp(6.5, 0.8, 10, 3.2, 14, 9, 16, 18), 6.5),
  road("highway-case", MOTORWAY, "#9a6f2a", exp(5, 1, 8, 3, 11, 5.4, 14, 11, 16, 20), 5),
  road("minor", MINOR, "#ffffff", exp(11, 0.3, 14, 2.6, 16, 9), 11.5),
  road("second", SECONDARY, "#ffffff", exp(8.5, 0.3, 11, 1.5, 14, 5.4, 16, 13), 9),
  road("primary", PRIMARY, "#fff3d2", exp(6.5, 0.3, 10, 2, 14, 7, 16, 15.5), 7),
  road("highway", MOTORWAY, "#ffd98a", exp(5, 0.4, 8, 1.7, 11, 3.6, 14, 8.6, 16, 17), 5.5),
  { id: "rail", type: "line", source: "osm", "source-layer": "transportation", minzoom: 9, filter: cls("rail"), paint: { "line-color": "#8d8577", "line-width": 1, "line-dasharray": [4, 3] } },
  { id: "border", type: "line", source: "osm", "source-layer": "boundary", filter: ["all", ["<=", ["coalesce", ["get", "admin_level"], 9], 4], ["!=", ["get", "maritime"], 1]], paint: { "line-color": "#6d6677", "line-opacity": 0.7, "line-width": lin(4, 1, 9, 1.8), "line-dasharray": [5, 2, 1, 2] } },
];
const LABELS: LayerSpecification[] = [
  waterName("water-name", "Point", "point"),
  waterName("lake-name", "LineString", "line"),
  { id: "peak", type: "symbol", source: "osm", "source-layer": "mountain_peak", minzoom: 9.4, filter: ["all", ["==", ["get", "rank"], 1], [">", ["to-number", ["get", "ele"], 0], 1450]], layout: { "text-field": ["concat", name, "\n", ["get", "ele"], " m"], "text-font": ["Noto Sans Italic"], "text-size": 11, "text-max-width": 8 }, paint: { "text-color": "#6a5b4c", "text-halo-color": "#f6f3ea", "text-halo-width": 1.2 } },
  { id: "park-name", type: "symbol", source: "osm", "source-layer": "park", minzoom: 9, filter: ["all", ["has", "name"], ["<=", ["coalesce", ["get", "rank"], 9], 2]], layout: { "text-field": name, "text-font": ["Noto Sans Italic"], "text-size": 11.5, "text-max-width": 8 }, paint: { "text-color": "#3c6b3b", "text-halo-color": "#eef1df", "text-halo-width": 1.3 } },
  { id: "road-name", type: "symbol", source: "osm", "source-layer": "transportation_name", minzoom: 12.5, layout: { "text-field": name, "text-font": ["Noto Sans Regular"], "text-size": 12, "symbol-placement": "line" }, paint: { "text-color": "#51493c", "text-halo-color": "#ffffff", "text-halo-width": 1.6 } },
  { id: "shield", type: "symbol", source: "osm", "source-layer": "transportation_name", minzoom: 7, filter: ["all", ["match", ["get", "class"], ["motorway", "trunk", "primary"], true, false], ["has", "ref"], ["<=", ["length", ["get", "ref"]], 4]], layout: { "text-field": ["get", "ref"], "text-font": ["Noto Sans Bold"], "text-size": 11, "symbol-placement": "line", "symbol-spacing": 420, "text-rotation-alignment": "viewport" }, paint: { "text-color": "#6b4a12", "text-halo-color": "#ffe9b8", "text-halo-width": 3 } },
  { id: "village", type: "symbol", source: "osm", "source-layer": "place", minzoom: 9, filter: cls("village", "hamlet", "suburb"), layout: { "text-field": name, "text-font": ["Noto Sans Regular"], "text-size": lin(9, 11.5, 13, 15), "text-max-width": 8, "symbol-sort-key": ["get", "rank"] }, paint: { "text-color": "#37413f", "text-halo-color": "#f7f5ec", "text-halo-width": 1.6 } },
  { id: "town-name", type: "symbol", source: "osm", "source-layer": "place", minzoom: 5.6, filter: cls("town"), layout: { ...around, "text-radial-offset": 1.5, "text-field": name, "text-font": ["Noto Sans Regular"], "text-size": lin(6, 12, 10, 16.5), "text-max-width": 8, "symbol-sort-key": ["get", "rank"] }, paint: { "text-color": "#1f2a29", "text-halo-color": "#f9f7ef", "text-halo-width": 1.8 } },
  { id: "city", type: "symbol", source: "osm", "source-layer": "place", minzoom: 4, filter: cls("city"), layout: { ...around, "text-radial-offset": 1.5, "text-field": name, "text-font": ["Noto Sans Bold"], "text-size": lin(4, 12, 7, 14.5, 11, 20), "text-max-width": 8, "symbol-sort-key": ["get", "rank"] }, paint: { "text-color": "#14181a", "text-halo-color": "#fbf9f2", "text-halo-width": 2 } },
];

/** Terrain, water, roads and names, each under the records. Fails or stalls without touching them. */
export function addBackground(map: GlMap): void {
  for (const [id, source] of Object.entries(BACKGROUND_SOURCES)) map.addSource(id, source);
  for (const layer of GROUND) map.addLayer(layer, FIRST_AREA);
  map.setGlyphs(FONTS);
  for (const layer of LABELS) map.addLayer(layer, FIRST_POINT);
}
