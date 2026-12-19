import os from "os";
import fs from "node:fs";
import path from "node:path";
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition, ensureBrowser } from "@remotion/renderer";

const args = process.argv.slice(2);
const specPath = args[0];
const outWebm = args[1];

if (!specPath || !outWebm) {
  console.error("Usage: node render_overlay.mjs <spec.json> <output.webm>");
  process.exit(1);
}

const spec = JSON.parse(fs.readFileSync(specPath, "utf-8").replace(/^\uFEFF/, ""));
const chromeCandidates = [
  process.env.REMOTION_CHROME_EXECUTABLE,
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
].filter(Boolean);
// Prefer Remotion's chrome-headless-shell (about 2x faster frame capture than desktop Chrome);
// fall back to an installed Chrome/Edge only if it cannot be found or downloaded.
let browserExecutable = null;
if (process.env.REMOTION_CHROME_EXECUTABLE && fs.existsSync(process.env.REMOTION_CHROME_EXECUTABLE)) {
  browserExecutable = process.env.REMOTION_CHROME_EXECUTABLE;
} else {
  try {
    await ensureBrowser();
  } catch (e) {
    browserExecutable = chromeCandidates.find((p) => fs.existsSync(p)) || null;
  }
}

const projectRoot = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const entryPoint = path.resolve(projectRoot, "src", "index.tsx");
const publicDir = path.resolve(projectRoot, "public");
const bundleDir = path.resolve(projectRoot, ".remotion-bundle");

// Rebuild the cached bundle whenever any source / public asset is newer than it.
const newestMtime = (dir) => {
  let newest = 0;
  if (!fs.existsSync(dir)) return 0;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    newest = Math.max(newest, entry.isDirectory() ? newestMtime(p) : fs.statSync(p).mtimeMs);
  }
  return newest;
};
const bundleIndex = path.join(bundleDir, "index.html");
const bundleTime = fs.existsSync(bundleIndex) ? fs.statSync(bundleIndex).mtimeMs : 0;
const sourceTime = Math.max(newestMtime(path.join(projectRoot, "src")), newestMtime(publicDir));

const serveUrl =
  bundleTime > sourceTime
    ? bundleDir
    : await bundle({
        entryPoint,
        outDir: bundleDir,
        publicDir,
      });

const inputProps = spec.props || {};
const composition = await selectComposition({
  serveUrl,
  id: "NaniKitchenStudioReel",
  inputProps,
  browserExecutable,
});

composition.width = spec.width || 720;
composition.height = spec.height || 1280;
composition.fps = spec.fps || 30;
composition.durationInFrames = spec.durationInFrames || composition.durationInFrames;

const __t0 = Date.now();
await renderMedia({
  composition,
  serveUrl,
  codec: "vp8",
  pixelFormat: "yuva420p",
  imageFormat: "png",
  muted: true,
  outputLocation: outWebm,
  inputProps,
  browserExecutable,
  concurrency: Number(process.env.REMOTION_CONCURRENCY || Math.max(4, Math.min(10, Math.floor(os.cpus().length * 0.6)))),
  timeoutInMilliseconds: 60000,
});

console.log("REMOTION_RENDER_SEC:" + ((Date.now() - __t0) / 1000).toFixed(1));
console.log("REMOTION_OVERLAY_OK:" + outWebm);
