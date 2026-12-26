import "@fontsource/barlow/400.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow/700.css";
import "@fontsource/barlow-semi-condensed/700.css";
import { lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./ui.css";

const Boards = lazy(() => import("./boards/Boards").then((m) => ({ default: m.Boards })));

// Two pages, chosen by address: /boards and /b/<id>#<token> are boards, everything else is the map.
const boards = /^\/(boards|b\/)/.test(location.pathname);
createRoot(document.getElementById("root")!).render(boards ? <Suspense><Boards /></Suspense> : <App />);
