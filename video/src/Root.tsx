import { Composition } from "remotion";
import script from "../github.json";
import times from "../public/voice/times.json";
import { Film } from "./Film";
import { GITHUB } from "./scenes/github";
import { FPS, place, type Script, type Times } from "./timeline";

const film = place(script as Script, times as Times);
export const Root = () => (
  <Composition id="github" width={1920} height={1080} fps={FPS} durationInFrames={film.frames}
    component={() => <Film {...film} bodies={GITHUB} voice="voice" />} />
);
