/** The boards pages: /boards lists this browser's boards and starts one; /b/<id>#<token> is a board. */

import { useEffect, useState } from "react";
import { answerBuild, build as askBuild, getHealth, type Health } from "../api";
import { Drill, Top } from "../ui";
import { Board } from "./Board";
import { ByHand, Draft } from "./draft";
import { myBoards } from "./lib";
import { Steps, useBuild } from "./pieces";
import "./boards.css";

const here = () => location.pathname + location.hash;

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
  const draft = useBuild();
  const [mine] = useState(myBoards);
  useEffect(() => { getHealth().then(setHealth, () => {}); }, []);
  const off = health?.ai === false;

  if (byHand) return <ByHand source={health?.source} onSaved={onSaved} onDiscard={() => setByHand(false)} />;
  if (draft.shown) return <Draft build={draft} source={health?.source} onSaved={onSaved} onDiscard={draft.clear} />;

  return (
    <>
      <Drill source={health?.source} />
      <Top on="boards" />
      <main className="describe">
        {deleted && <p className="wide" role="status">Deleted “{deleted}”.</p>}
        {mine.length > 0 && (
          <section className="wide mine">
            <h2>Your boards</h2>
            <ul>
              {mine.map((b) => (
                <li key={b.id}>
                  <a href={`/b/${b.id}#${b.token}`}>{b.title}</a>
                  {b.role === "view" && <span className="soft">View only</span>}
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
          <label htmlFor="tell">Your buildings, their addresses and who is responsible for each</label>
          <textarea id="tell" rows={9} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="row">
            <button className="primary" disabled={off || draft.busy || !text.trim()}>Draft my board</button>
            {draft.busy && <button type="button" onClick={draft.stop}>Stop</button>}
            <button type="button" className={off || draft.error ? "" : "quiet"} onClick={() => { draft.clear(); setByHand(true); }}>
              Add buildings one by one
            </button>
          </div>
          {off && <p role="status">The assistant is off right now. Buildings can still be added one by one.</p>}
          {draft.busy && <Steps steps={draft.steps} />}
          {draft.error && <p className="error" role="alert">{draft.error}</p>}
          <p className="soft">You check the draft before anything is saved.</p>
        </form>
        <aside>
          <section>
            <h2>What you get</h2>
            <p>One page that ranks your buildings by official evacuation status, shows what changed since you last looked, and keeps track of who has done what.</p>
          </section>
          <section>
            <h2>Leave out tenants’ details</h2>
            <p>Do not enter tenants’ names, numbers or health needs. Names and work numbers for your own staff are fine.</p>
          </section>
          <section>
            <h2>Who can see it</h2>
            <p>Only people with the link. There is no account, so keep your edit link somewhere you will find it.</p>
          </section>
        </aside>
      </main>
    </>
  );
}
