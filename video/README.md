# The FireLens film

Source for a short film about FireLens, made with [Remotion](https://www.remotion.dev/). **Work in progress: two of its scenes exist so far.**
The app does not use this folder.

- `github.json` is the script. Each line is spoken, captioned, and sets how long its picture stays.
- `src/scenes/github.tsx` draws the pictures. `public/app/` holds real screens of the app in drill mode. The fires are invented.

To render it, install with `npm ci`, then make the voice and the film. The voice is [Kokoro](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX)
(Apache 2.0) and runs on your machine: put that repository's `onnx/model.onnx` and JSON files in a folder and name it in `MODEL_DIR`.

```bash
MODEL_DIR=/path/to/Kokoro-82M npm run voice
```

```bash
npm run render
```

Remotion is free for individuals and organisations of up to three people. Larger companies need [a licence](https://www.remotion.dev/docs/license).
Map: Terrain Tiles, OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors.
