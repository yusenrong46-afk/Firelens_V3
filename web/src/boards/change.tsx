/** A change typed in words, checked before it is applied. It takes the board's place in the panel. */

import { useEffect, useRef } from "react";
import { answerBuild, type Board, type Preview } from "../api";
import { Icon, type IconName } from "../icons";
import { Ask, Steps, type Build } from "./pieces";

/** The server's line, set out as what over how, in its own words: "Add: Depot, ..." reads "Add Depot" over the rest. */
function setOut(line: string, names: string[]): { icon: IconName; what: string; how: string } {
  const at = line.indexOf(": ");
  const verb = line.slice(0, at), rest = line.slice(at + 2);
  const icon = verb.startsWith("Add") ? "plus" : verb.startsWith("Remove") ? "minus" : "pen";
  const name = names.filter((n) => rest === n || rest.startsWith(`${n}, `)).sort((a, b) => b.length - a.length)[0];
  if (!name) return { icon, what: verb, how: rest };
  const how = rest.slice(name.length + 2);
  const what = verb === "Change" ? name : verb.includes(" ") ? `${verb}: ${name}` : `${verb} ${name}`;
  return { icon, what, how: how.charAt(0).toUpperCase() + how.slice(1) };
}

const named = (board: Board) => [...board.sites.map((s) => s.name), ...board.people.map((p) => p.name), ...board.tasks.map((t) => t.text)];

export function Change({ build, asked, title, before, busy, onApply, onCancel }: {
  build: Build; asked: string; title: string; before: Board; busy: boolean;
  onApply: (preview: Preview) => Promise<void>; onCancel: () => void;
}) {
  const shown = build.shown!;
  const preview = shown.type === "preview" ? shown : null;
  const heading = useRef<HTMLHeadingElement>(null);
  // Nothing that saves has the focus when this arrives. It starts at its heading, so that a phone's short sheet
  // holds as much as it can of what would change and the button under it.
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView?.({ block: "start" });
  }, [shown]);
  useEffect(() => { // Escape goes back, as it would from a dialog
    const escape = (e: KeyboardEvent) => { // from the panel, or with nothing focused: not from the map's own lists
      const at = e.target as Element;
      if (e.key === "Escape" && (at === document.body || at.closest?.(".panel"))) onCancel();
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [onCancel]);

  return (
    <>
      <button type="button" className="back" aria-label={`Back to ${title}`} onClick={onCancel}>
        <Icon name="next" size={20} weight={2} />{title}
      </button>
      <p className="bubble">{asked}</p>
      <div>
        <h2 ref={heading} tabIndex={-1}>{preview ? "Check this change" : "One question first"}</h2>
        {preview && <p className="soft">Nothing is saved until you apply it.</p>}
      </div>
      {preview ? (
        <ul className="card rows diff">
          {preview.changes.map((line, i) => {
            const { icon, what, how } = setOut(line, [...named(before), ...named(preview.board)]);
            return (
              <li key={i}>
                <span className="mark-of"><Icon name={icon} size={18} weight={2} /></span>
                <div><b>{what}</b> <span className="soft">{how}</span></div>
              </li>
            );
          })}
        </ul>
      ) : shown.type === "question" && (
        <Ask id="change-ask" key={shown.sites.map((s) => `${s.name} ${s.address}`).join()} question={shown}
          onAnswer={(choices) => { if (!build.busy) void build.run((on, signal) => answerBuild(shown, { choices }, on, signal)); }} />
      )}
      {preview?.note && <p className="gap">{preview.note}</p>}
      {build.busy && <Steps steps={build.steps} />}
      {build.error && <p className="error" role="alert">{build.error}</p>}
      <div className="row">
        {preview
          ? <button key="apply" type="button" className="primary" disabled={busy} onClick={() => void onApply(preview)}><Icon name="check" size={19} weight={2} />Apply change</button>
          : <button key="continue" className="primary" disabled={busy} form="change-ask">Continue</button>}
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
      {preview && <p className="fine">You can undo this afterwards.</p>}
    </>
  );
}
