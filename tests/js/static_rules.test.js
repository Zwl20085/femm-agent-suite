// Static front-end rules (docs/dev/studio-architecture.md, Rules): no HTML sinks in the page scripts, no external URL.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "femm_agent", "studio", "static");

function scripts(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...scripts(p));
    else if (name.endsWith(".js")) out.push(p);
  }
  return out;
}

test("static scripts exist", () => {
  assert.ok(scripts(STATIC).length >= 2);
});

test("no innerHTML, outerHTML, insertAdjacentHTML or document.write", () => {
  for (const p of scripts(STATIC)) {
    const src = readFileSync(p, "utf8");
    for (const sink of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"]) {
      assert.equal(src.includes(sink), false, `${p} uses ${sink}`);
    }
  }
});

test("the shell's modules are all covered (recursive scan of static/js)", () => {
  const names = scripts(STATIC).map((p) => p.slice(STATIC.length + 1).replaceAll("\\", "/"));
  for (const want of ["js/main.js", "js/shell/dock.js", "js/shell/mascot.js", "js/panels/inspector.js", "js/viewport/index.js",
    "js/output/index.js", "js/graphs/index.js", "js/views/report.js"]) {
    assert.ok(names.includes(want), want);
  }
});

test("nothing the CSP refuses: no inline style attribute, no inline handler, no eval", () => {
  for (const p of scripts(STATIC)) {
    const src = readFileSync(p, "utf8");
    assert.equal(/setAttribute\(\s*["']style["']/.test(src), false, `${p} sets a style attribute (use classes or the CSSOM)`);
    assert.equal(/\.style\.cssText|style:\s*["']/.test(src), false, `${p} writes inline style text`);
    assert.equal(/setAttribute\(\s*["']on[a-z]+["']/.test(src), false, `${p} sets an inline event handler`);
    assert.equal(/\beval\(|new Function\(|setTimeout\(\s*["'`]/.test(src), false, `${p} evaluates code from a string`);
  }
});

test("no external URL in the static scripts", () => {
  for (const p of scripts(STATIC)) {
    const src = readFileSync(p, "utf8").replaceAll("http://www.w3.org/2000/svg", "");
    assert.equal(/https?:\/\//.test(src), false, `${p} names an external URL`);
  }
});
