// Bundle the shared Walk with one city's settings. Called by tools/walk.py:
//   node tools/bundle_walk.mjs <shared code folder> <output file> <settings as JSON>
import {createRequire} from "node:module";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";

const [engine, outfile, settings] = process.argv.slice(2);
const esbuild = createRequire(resolve(engine, "viewer/package.json"))("esbuild");
let used = 0;
const city = {name: "city", setup(b) {
  b.onLoad({filter: /medford\/walk\/src\/city\.mjs$/}, () => (used++, {contents: settings, loader: "json"}));
}};
const licences = [["Open Cambridge and Open Medford", "LICENSE"], ["three.js", "viewer/THREE-LICENSE"], ["earcut", "viewer/EARCUT-LICENSE"],
  ["Boston Drive (sky cloud banks)", "viewer/BOSTON-DRIVE-LICENSE"]];
await esbuild.build({
  absWorkingDir: engine, entryPoints: ["medford/walk/src/app.mjs"], outfile, bundle: true, minify: true, format: "iife",
  platform: "browser", target: "es2022", nodePaths: [resolve(engine, "viewer/node_modules")], legalComments: "none", plugins: [city],
  banner: {js: "/*! " + licences.map(([n, f]) => n + ": " + readFileSync(resolve(engine, f), "utf8").trim().replaceAll("*/", "* /")).join("\n\n") + " */"},
});
if (used !== 1) throw new Error("The Walk's city settings were not replaced");
