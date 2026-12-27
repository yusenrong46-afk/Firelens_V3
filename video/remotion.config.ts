import { Config } from "@remotion/cli/config";
Config.setVideoImageFormat("jpeg");
Config.setJpegQuality(92);
if (process.env.CHROME) Config.setBrowserExecutable(process.env.CHROME); // only where Remotion cannot fetch its own
