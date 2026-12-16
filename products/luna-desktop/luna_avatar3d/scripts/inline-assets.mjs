import { createHash } from "node:crypto";
import { readFile, writeFile, rm } from "node:fs/promises";
import path from "node:path";

const dist = path.resolve("dist");
const htmlPath = path.join(dist, "index.html");
let html = await readFile(htmlPath, "utf8");

function resolveAsset(relativeUrl) {
  const relativePath = decodeURIComponent(relativeUrl.replace(/^\.\//, ""));
  const absolutePath = path.resolve(dist, relativePath);
  if (absolutePath !== dist && !absolutePath.startsWith(dist + path.sep)) {
    throw new Error(`Build asset escaped dist/: ${relativeUrl}`);
  }
  return absolutePath;
}

const scriptMatch = html.match(/<script\b(?=[^>]*\bsrc=["']([^"']+)["'])[^>]*>\s*<\/script>/i);
if (!scriptMatch) throw new Error("Vite output did not contain one external module script.");
let scriptSource = await readFile(resolveAsset(scriptMatch[1]), "utf8");
// Prevent a literal HTML closing tag from terminating the inline module early.
scriptSource = scriptSource.replace(/<\/script/gi, "<\\/script");
const scriptHash = createHash("sha256").update(scriptSource, "utf8").digest("base64");
// A function replacement: the minified bundle contains `$` sequences
// (`$&`, `$'`) that a string replacement would expand and corrupt the page.
html = html.replace(scriptMatch[0], () => `<script type="module">${scriptSource}</script>`);

const cssMatches = [...html.matchAll(/<link\b(?=[^>]*\brel=["']stylesheet["'])[^>]*\bhref=["']([^"']+)["'][^>]*>/gi)];
for (const match of cssMatches) {
  const cssSource = await readFile(resolveAsset(match[1]), "utf8");
  html = html.replace(match[0], () => `<style>${cssSource}</style>`);
}

// No preloaded or dynamically imported chunks may escape the self-contained page.
html = html.replace(/<link\b(?=[^>]*\brel=["']modulepreload["'])[^>]*>/gi, "");
const policy = html.match(/(<meta\s+http-equiv=["\x27]Content-Security-Policy["\x27]\s+content=["\x27])([^"]+)(["\x27][^>]*>)/i);
if (!policy) throw new Error("Content Security Policy meta tag was not found.");
const securedPolicy = policy[2].replace(
  /script-src\s+'self'/,
  `script-src 'self' 'sha256-${scriptHash}'`
);
html = html.replace(policy[0], () => policy[1] + securedPolicy + policy[3]);

if (/\bsrc=["']\.\/assets\//i.test(html) || /<link\b[^>]*\brel=["']modulepreload["']/i.test(html)) {
  throw new Error("Renderer HTML still references an external Vite asset.");
}
await writeFile(htmlPath, html, "utf8");
await rm(path.join(dist, "assets"), { recursive: true, force: true });
console.log("Built a single-file offline LUNA avatar page with a SHA-256 CSP script allowlist.");
