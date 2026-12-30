// Writes diagram.js, diagram.css and the licenses of what's in them into the pages' folder for files from others.
import { build } from "esbuild";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";

const out = "../src/t3rig/pages/static/vendor";
const { metafile } = await build({
  entryPoints: { diagram: "flow.jsx" },
  outdir: out,
  bundle: true,
  minify: true,
  metafile: true,
  jsx: "automatic",
  target: "es2023",
  format: "iife",
  legalComments: "none",
  define: { "process.env.NODE_ENV": '"production"' },
});
const packages = new Set(Object.keys(metafile.inputs).map((x) => x.match(/node_modules\/((?:@[^/]+\/)?[^/]+)\//)?.[1]).filter(Boolean));
const borrowed = { "react-compiler-runtime": "react" }; // From React's own repository, but published without the file.
const texts = [...packages].sort().map((name) => {
  const { version } = JSON.parse(readFileSync(`node_modules/${name}/package.json`));
  const folder = `node_modules/${borrowed[name] ?? name}`;
  const file = readdirSync(folder).find((x) => /^licen[cs]e/i.test(x));
  if (!file) throw new Error(`${name} has no license file`);
  return `${name} ${version}\n\n${readFileSync(`${folder}/${file}`, "utf8").trim()}\n`;
});
writeFileSync(`${out}/LICENSE-diagram`, texts.join(`\n${"-".repeat(80)}\n\n`));
