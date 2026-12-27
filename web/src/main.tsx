import "./ui.css"; // first: it has the font and the shared rules that pages then add to
import { lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";

const Boards = lazy(() => import("./boards/Boards").then((m) => ({ default: m.Boards })));

// Two pages, chosen by address: /boards and /b/<id>#<token> are boards, everything else is the map.
const boards = /^\/(boards|b\/)/.test(location.pathname);
createRoot(document.getElementById("root")!).render(boards ? <Suspense><Boards /></Suspense> : <App />);
