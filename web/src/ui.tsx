/** The pieces the map page and the boards page share. */

import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { Level, Situation } from "./api";
import { Icon, type IconName } from "./icons";

export const EMERGENCY_INFO = "https://www.emergencyinfobc.gov.bc.ca/";
const OUT = { target: "_blank", rel: "noreferrer" };

/** Drills are always labelled, in full on paper. `source` is what the records shown came from. */
export function Drill({ source }: { source: string | undefined }) {
  if (!source || source === "live") return null;
  return <p className="drill">Drill: these fires are invented<span>. This is not wildfire information.</span></p>;
}

/** The mark, the name and the other page. `children` sit beside the name. */
export function Head({ on, children }: { on: "map" | "boards"; children?: ReactNode }) {
  return (
    <header className="head">
      <span className="brand">
        <span className="logo"><Icon name="flame" size={18} weight={1.5} fill /></span><span className="name">FireLens</span>
      </span>
      {children}
      <nav aria-label="Pages">
        <a href="/" aria-current={on === "map" ? "page" : undefined}>Map</a>
        <a href="/boards" aria-current={on === "boards" ? "page" : undefined}>Boards</a>
      </nav>
    </header>
  );
}

/** Always on screen: the number to call, and where orders and alerts are official. */
export function Danger() {
  return (
    <p className="dial">
      <span className="ask">In danger? </span>
      <a className="call" href="tel:911" aria-label="In danger? Call 911"><Icon name="phone" size={18} weight={1.9} />Call 911</a>
      <a className="info" href={EMERGENCY_INFO} {...OUT}>EmergencyInfoBC<Icon name="out" size={18} /></a>
    </p>
  );
}

/** The two in one row, for a page that has no map behind it. */
export const Top = ({ on }: { on: "map" | "boards" }) => <div className="masthead"><Head on={on} /><Danger /></div>;

/** How much of each edge of a map something lies over. */
export type Cover = { top: number; right: number; bottom: number; left: number };

/**
 * The panel over the map: a floating column on a wide screen, a sheet with a handle on a phone.
 * It tells the map how much it hides, so that what the map is asked to show is beside or above it.
 */
export function Panel({ phone, big, onBig, onCover, head, foot, children }: {
  phone: boolean; big: boolean; onBig: (big: boolean) => void; onCover: (cover: Cover) => void;
  head?: ReactNode; foot: ReactNode; children: ReactNode;
}) {
  const panel = useRef<HTMLElement>(null);
  const drag = useRef<{ from: number; top: number; by: number } | null>(null);
  useEffect(() => {
    const box = panel.current!;
    if (!window.ResizeObserver) return;
    let later: number | undefined;
    const measure = () => onCover(phone ? { top: 84, right: 0, bottom: box.offsetHeight, left: 0 }
      : { top: 64, right: 64, bottom: 0, left: box.offsetLeft + box.offsetWidth });
    const watch = new ResizeObserver(() => { clearTimeout(later); later = window.setTimeout(measure, 100); });
    watch.observe(box);
    return () => { watch.disconnect(); clearTimeout(later); };
  }, [phone, onCover]);

  const release = () => {
    panel.current!.removeAttribute("style");
    const by = drag.current?.by ?? 0;
    if (Math.abs(by) > 40) onBig(by > 0);
  };
  return (
    <main className="panel" ref={panel}>
      {phone && (
        <button className="grab" aria-label={big ? "Smaller map" : "Larger map"} aria-expanded={big}
          onPointerDown={(e) => {
            drag.current = { from: e.clientY, top: panel.current!.offsetTop, by: 0 };
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={(e) => {
            const d = drag.current;
            if (!d || !e.buttons) return;
            d.by = e.clientY - d.from;
            Object.assign(panel.current!.style, { transition: "none", top: `${Math.max(112, d.top + d.by)}px` });
          }}
          onPointerUp={release} onPointerCancel={release}
          onClick={() => { if (Math.abs(drag.current?.by ?? 0) < 8) onBig(!big); drag.current = null; }}><span /></button>
      )}
      {head}
      <div className="scroll">{children}</div>
      <div className="foot">{foot}</div>
    </main>
  );
}

/** Words to send: Enter sends, Shift and Enter start a line. The caller keeps the text, so it can put it back when something fails. */
export function Prompt({ label, placeholder, go, value, onChange, onSubmit, onStop, busy, max = 1000, tool }: {
  label: string; placeholder: string; go: string; value: string; onChange: (text: string) => void;
  onSubmit: (text: string) => void; onStop?: () => void; busy: boolean; max?: number; tool?: ReactNode;
}) {
  const id = useId();
  const ready = !busy && !!value.trim();
  const submit = (e: FormEvent) => { e.preventDefault(); if (ready) onSubmit(value.trim()); };
  return (
    <form className="prompt" onSubmit={submit}>
      <label className="sr" htmlFor={id}>{label}</label>
      <div className="grow" data-value={value || placeholder}>
        <textarea id={id} rows={1} value={value} maxLength={max} placeholder={placeholder} autoComplete="off" enterKeyHint="send"
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
            e.preventDefault();
            e.currentTarget.form!.requestSubmit();
          }} />
      </div>
      {tool}
      {/* preventDefault: the same button is a send button by the time the click is done, and would send what was typed meanwhile */}
      {busy && onStop ? <button type="button" className="send" aria-label="Stop" onClick={(e) => { e.preventDefault(); onStop(); }}><span className="stop" /></button>
        // not `disabled`: a button that had the focus would lose it when the answer ends
        : <button className="send" aria-label={go} aria-disabled={!ready}><Icon name="up" size={21} weight={2.1} /></button>}
    </form>
  );
}

export const SIGN: Record<Level, IconName> = {
  inside_order: "octagon", inside_alert: "triangle", unknown: "triangle",
  evacuation_nearby: "pin", fire_nearby: "flame", nothing_found: "pin",
};

/** The block that says an official status: red for an order, yellow for an alert, ink when it could not be checked. */
export function Plate({ level, word, title, label, children }: { level: Level; word: string; title?: string; label?: string; children?: ReactNode }) {
  return (
    <section className={`plate ${level}`} aria-label={label}>
      <p className="word"><Icon name={SIGN[level]} size={20} weight={1.9} />{word}</p>
      {title && <h2>{title}</h2>}
      {children}
    </section>
  );
}

export const Tag = ({ of }: { of: Situation }) => <span className={`tag ${of.level}`}>{of.status}</span>;
export const Num = ({ n, level }: { n: number; level?: Level }) => <span className={`num ${level ?? ""}`}>{n}</span>;

/** A dialog over the page. It opens when it is rendered; Escape and Close both call `onClose`. */
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  const id = useId();
  // A layout effect: closing while the dialog is still in the page is what returns focus to where it was.
  useLayoutEffect(() => {
    const dialog = box.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={box} className="sheet" aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <header><h1 id={id}>{title}</h1><button type="button" onClick={onClose}>Close</button></header>
      {children}
    </dialog>
  );
}

/** Copies text and says so. Where the browser will not, `said` asks the person to select it. */
export function useCopy(): { said: string; copy: (text: string, done?: string) => Promise<void> } {
  const [said, setSaid] = useState("");
  const copy = async (text: string, done = "Copied") => {
    try { await navigator.clipboard.writeText(text); setSaid(done); } catch { setSaid("Could not copy. Select the text and copy it."); }
  };
  return { said, copy };
}
