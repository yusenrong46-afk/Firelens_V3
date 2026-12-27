# The FireLens film

Source for the 80-second film at the top of the main README, made with [Remotion](https://www.remotion.dev/). The app does not use this folder.

- `github.json` is the script. Each line is spoken, captioned, and sets how long its picture stays.
- `src/scenes/github.tsx` draws the pictures.
- `public/app/` holds screens of the real app in drill mode, replaying answers that the real models gave on December 27, 2026.
  The fires, buildings and names are invented, and waiting times are shortened.
- `facts.json` says where each number, name and command comes from. `npm run check` tests it against the repository.

To make the film again, put the [Kokoro voice](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX) (Apache 2.0, runs on your machine)
in a folder: that repository's `onnx/model.onnx` and its JSON files. Then:

```bash
npm ci
```

```bash
MODEL_DIR=/path/to/Kokoro-82M npm run voice
```

```bash
npm run render
```

Remotion is free for individuals and organisations of up to three people. Larger companies need [a licence](https://www.remotion.dev/docs/license).
Map: Terrain Tiles, OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors. B.C. data: Open Government Licence – British Columbia.
