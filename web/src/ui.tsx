/** The pieces the map page and the boards page share. */

import { type FormEvent, type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import type { Level, Situation } from "./api";

export const EMERGENCY_INFO = "https://www.emergencyinfobc.gov.bc.ca/";
const OUT = { target: "_blank", rel: "noreferrer" };

/** Drills are always labelled. `source` is what the records shown came from. */
export function Drill({ source }: { source: string | undefined }) {
  if (!source || source === "live") return null;
  return (
    <p className="drill">
      <span className="full">Drill: these fires are invented. This is not wildfire information.</span>
      <span className="short">Drill: invented fires, not real information</span>
    </p>
  );
}

export function Top({ on }: { on: "map" | "boards" }) {
  return (
    <header className="top">
      <div>
        <span className="name">FireLens</span>
        <nav aria-label="Pages">
          <a href="/" aria-current={on === "map" ? "page" : undefined}>Map</a>
          <a href="/boards" aria-current={on === "boards" ? "page" : undefined}>Boards</a>
        </nav>
      </div>
      <p>In danger? Call <a href="tel:911"><b>911</b></a><span className="more">. Orders and alerts: <a href={EMERGENCY_INFO} {...OUT}>EmergencyInfoBC</a></span></p>
    </header>
  );
}

/** One line of words to send. The caller keeps the text, so it can put it back when something fails. */
export function Prompt({ label, placeholder, go, value, onChange, onSubmit, onStop, busy, max = 1000 }: {
  label: string; placeholder: string; go: string; value: string; onChange: (text: string) => void;
  onSubmit: (text: string) => void; onStop?: () => void; busy: boolean; max?: number;
}) {
  const id = useId();
  const submit = (e: FormEvent) => { e.preventDefault(); if (value.trim() && !busy) onSubmit(value.trim()); };
  return (
    <form className="prompt" onSubmit={submit}>
      <label htmlFor={id}>{label}</label>
      <div>
        <input id={id} type="text" value={value} maxLength={max} placeholder={placeholder} autoComplete="off" onChange={(e) => onChange(e.target.value)} />
        {busy && onStop ? <button type="button" onClick={onStop}>Stop</button> : <button className="primary" disabled={busy || !value.trim()}>{go}</button>}
      </div>
    </form>
  );
}

/** The coloured block for a place inside an order or alert, or one that could not be checked. */
export function Plate({ level, word, title, children }: { level: Level; word: string; title: string; children?: ReactNode }) {
  return (
    <section className={`plate ${level}`}>
      <p className="word">{word}</p>
      <h2>{title}</h2>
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
      <header><h1 id={id}>{title}</h1><button type="button" className="quiet" onClick={onClose}>Close</button></header>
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
