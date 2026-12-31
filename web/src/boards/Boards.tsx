/** The boards pages: /boards lists this browser's boards and starts one; /b/<id>#<token> is a board. */

import { useEffect, useState } from "react";
import { answerBuild, build as askBuild, getHealth, type Health } from "../api";
import { Icon } from "../icons";
import { Board } from "./Board";
import { ByHand, Draft, type Added } from "./draft";
import { marks, myBoards, ranked, urgentRefs } from "./lib";
import { Steps, useBuild } from "./pieces";
import { Shell, useMapData } from "./shell";
import "./boards.css";

const here = () => location.pathname + location.hash;
const EXAMPLE = "Lakeview Apartments in Peachland, 24 homes, Dana looks after it. Ridge Court in West Kelowna, 40 homes, Sam.";

export function Boards() {
  const [address, setAddress] = useState(here);
  const [fresh, setFresh] = useState("");
  const [deleted, setDeleted] = useState("");
  useEffect(() => {
    const moved = () => setAddress(here());
    window.addEventListener("popstate", moved);
    window.addEventListener("hashchange", moved);
    return () => { window.removeEventListener("popstate", moved); window.removeEventListener("hashchange", moved); };
  }, []);
  const go = (url: string) => { history.pushState(null, "", url); setAddress(url); window.scrollTo?.(0, 0); };

  const [, id, hash] = /^\/b\/([^/#]+)\/?(?:#(.*))?$/.exec(address) ?? [];
  const token = hash || (id ? myBoards().find((b) => b.id === id)?.token : undefined) || "";
  useEffect(() => { // the address bar is what gets bookmarked, so it keeps the token
    if (id && token && !hash) history.replaceState(null, "", `/b/${id}#${token}`);
  }, [id, token, hash]);

  if (id) return (
    <Board key={`${id}#${token}`} id={id} token={token} fresh={fresh === id} onFreshSeen={() => setFresh("")}
      onDeleted={(title) => { setDeleted(title); go("/boards"); }} />
  );
  return <Start deleted={deleted} onSaved={(board, edit) => { setFresh(board); setDeleted(""); go(`/b/${board}#${edit}`); }} />;
}

function Start({ deleted, onSaved }: { deleted: string; onSaved: (id: string, token: string) => void }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [text, setText] = useState("");
  const [byHand, setByHand] = useState(false);
  const [added, setAdded] = useState<Added[]>([]);
  const [back, setBack] = useState(false); // from a draft, which took the focus with it
  const draft = useBuild();
  const [mine] = useState(myBoards);
  const data = useMapData();
  useEffect(() => { getHealth().then(setHealth, () => {}); }, []);
  const off = health?.ai === false;

  if (health?.boards === false) return (
    <Shell name="start" data={data} source={health.source} chart={{ view: "draft", sites: [], near: [] }}>
      <h1>Boards are not available here</h1>
      <p className="soft">This copy of FireLens has nowhere to save a board. The map and questions still work.</p>
      <p><a className="button primary" href="/">Go to the map</a></p>
    </Shell>
  );

  const preview = draft.shown?.type === "preview" ? draft.shown : null;
  const rows = byHand ? ranked(added, Object.fromEntries(added.map((a) => [a.id, a])))
    : preview ? ranked(preview.board.sites, preview.sites) : [];
  const discard = () => { setBack(true); setByHand(false); setAdded([]); draft.clear(); };

  return (
    <Shell name={byHand || draft.shown ? "draft" : "start"} data={data} source={preview?.source ?? health?.source}
      chart={{ view: byHand ? "byhand" : "draft", sites: marks(rows), near: urgentRefs(rows) }}>
      {byHand ? <ByHand sites={added} setSites={setAdded} onSaved={onSaved} onDiscard={discard} />
        : draft.shown ? <Draft build={draft} onSaved={onSaved} onDiscard={discard} />
        : <>
          {deleted && <p className="gap" role="status">Deleted “{deleted}”.</p>}
          {mine.length > 0 && (
            <section>
              <h2 className="label">Your boards</h2>
              <ul className="card rows mine">
                {mine.map((b) => (
                  <li key={b.id}>
                    <a href={`/b/${b.id}#${b.token}`}>
                      <span>{b.title}</span>
                      {b.role === "view" && <span className="soft">View only</span>}
                      <Icon name="next" size={17} weight={2} />
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <form className="tell" onSubmit={(e) => {
            e.preventDefault();
            if (text.trim() && !draft.busy) void draft.run((on, signal) => askBuild({ text: text.trim() }, undefined, on, signal));
          }}>
            <h1>Tell FireLens what you look after</h1>
            <label htmlFor="tell" className="soft">Your buildings, their addresses and who is responsible for each</label>
            <div className="composer">
              <textarea id="tell" rows={4} maxLength={4000} value={text} placeholder={EXAMPLE} autoFocus={back} onChange={(e) => setText(e.target.value)} />
              <div className="row">
                {draft.busy && <button type="button" onClick={draft.stop}>Stop</button>}
                <button className="primary" disabled={off || draft.busy || !text.trim()}>Draft my board</button>
              </div>
            </div>
            {off && <p className="gap" role="status">The assistant is off right now. Buildings can still be added one by one.</p>}
            {draft.busy && <Steps steps={draft.steps} />}
            {draft.error && <p className="error" role="alert">{draft.error}</p>}
            <button type="button" className={off || draft.error ? "primary" : ""} onClick={() => { draft.clear(); setByHand(true); }}>
              Add buildings one by one
            </button>
          </form>
          <ul className="notes">
            <li>You check the draft before anything is saved. The board ranks your buildings by official status and shows what changed.</li>
            <li>Leave out tenants’ names, numbers and health needs. Your own staff’s names and work numbers are fine.</li>
            <li>Only people with the link can see it. There is no account, so keep your edit link.</li>
          </ul>
        </>}
    </Shell>
  );
}
