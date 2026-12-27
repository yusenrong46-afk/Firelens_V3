/** The design's icons: one path each on a 24 grid, drawn in the colour of the text around them. */

const PATHS = {
  flame: "M12 3c.5 3.3 5 5.5 5 10.2a5 5 0 0 1-10 0c0-1.7.8-3.1 1.8-4.2.2 1.3.9 2.1 1.8 2.4C10.3 8.7 10.5 5.3 12 3z",
  octagon: "M8.3 3.5h7.4l4.8 4.8v7.4l-4.8 4.8H8.3l-4.8-4.8V8.3zM12 8v4.8M12 16h.01",
  triangle: "M12 4.2 3 19.5h18zM12 10v4M12 16.8h.01",
  up: "M12 19V5.5M6 11.5l6-6 6 6",
  out: "M8 16l8-8M9.5 8H16v6.5",
  next: "M9.5 6.5 15 12l-5.5 5.5",
  down: "M6.5 9.5 12 15l5.5-5.5",
  turn: "M6 5v6.5a2.5 2.5 0 0 0 2.5 2.5H18M14 10l4 4-4 4",
  check: "M5.5 12.5l4.3 4.3L18.5 8",
  close: "M7 7l10 10M17 7 7 17",
  plus: "M12 5.5v13M5.5 12h13",
  minus: "M5.5 12h13",
  layers: "M12 4.5 20.5 9 12 13.5 3.5 9zM4 13.5l8 4.2 8-4.2",
  pin: "M12 21s6.5-5.7 6.5-11a6.5 6.5 0 1 0-13 0c0 5.3 6.5 11 6.5 11zM14.3 10a2.3 2.3 0 1 1-4.6 0 2.3 2.3 0 0 1 4.6 0z",
  pen: "M19.5 12v5.5a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2H12M10 14l.6-3L18 3.7l2.3 2.3L13 13.4z",
  phone: "M6.5 4h3l1.5 4-2 1.5a11 11 0 0 0 5.5 5.5l1.5-2 4 1.5v3a2 2 0 0 1-2.2 2A16 16 0 0 1 4.5 6.2 2 2 0 0 1 6.5 4z",
  bookmark: "M7.5 4h9A1.5 1.5 0 0 1 18 5.5V20l-6-4-6 4V5.5A1.5 1.5 0 0 1 7.5 4z",
  message: "M5.5 5h13A2.5 2.5 0 0 1 21 7.5v7a2.5 2.5 0 0 1-2.5 2.5H12l-4.5 3.5V17h-2A2.5 2.5 0 0 1 3 14.5v-7A2.5 2.5 0 0 1 5.5 5z",
  list: "M10.5 7H20M10.5 17H20M3.5 7l1.7 1.7L8 5.5M3.5 17l1.7 1.7L8 15.5",
  share: "M12 15V4.5M8 8l4-4 4 4M6.5 11.5h-1v8h13v-8h-1",
  print: "M7.5 9V4.5h9V9M7.5 17h-2A1.5 1.5 0 0 1 4 15.5v-5A1.5 1.5 0 0 1 5.5 9h13a1.5 1.5 0 0 1 1.5 1.5v5a1.5 1.5 0 0 1-1.5 1.5h-2M7.5 14h9v5.5h-9z",
  copy: "M11 8.5h6a2.5 2.5 0 0 1 2.5 2.5v6a2.5 2.5 0 0 1-2.5 2.5h-6A2.5 2.5 0 0 1 8.5 17v-6A2.5 2.5 0 0 1 11 8.5zM15.5 5.5a1.5 1.5 0 0 0-1.5-1H7A2.5 2.5 0 0 0 4.5 7v7a1.5 1.5 0 0 0 1 1.5",
  bag: "M6 9h12v9.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 18.5zM9 9V6.5a3 3 0 0 1 6 0V9M9 13.5h6",
  book: "M12 6.5c-2-1.3-4.7-1.6-8-1.5v13c3.3-.1 6 .2 8 1.5 2-1.3 4.7-1.6 8-1.5V5c-3.3-.1-6 .2-8 1.5zM12 6.5v13",
  building: "M5.5 20V5.5A1.5 1.5 0 0 1 7 4h7a1.5 1.5 0 0 1 1.5 1.5V20M15.5 10H18a1.5 1.5 0 0 1 1.5 1.5V20M3.5 20h17M9 8.5h3M9 12h3M9 15.5h3",
};

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 20, weight = 1.7, fill = false }: { name: IconName; size?: number; weight?: number; fill?: boolean }) {
  return (
    <svg className="icon" aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill={fill ? "currentColor" : "none"}
      stroke="currentColor" strokeWidth={weight} strokeLinecap="round" strokeLinejoin="round">
      <path d={PATHS[name]} />
    </svg>
  );
}
