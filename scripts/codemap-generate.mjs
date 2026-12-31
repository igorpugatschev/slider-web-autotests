#!/usr/bin/env node
/** Generate and verify the repository-local docs/codemap artifact trio. */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const ROOT = path.resolve(process.argv[2] === "--root" ? process.argv[3] : ".");
const CHECK = process.argv.includes("--check");
const MAP_DIR = path.join(ROOT, "docs", "codemap");
const EXCLUDED = [
  ".git", ".venv", "node_modules", "vendor", "build", "dist", "cache",
  ".cache", ".reports", "docs/codemap",
];
const DOC_PATTERN = /\.(md|markdown|txt|rst|png|jpe?g|gif|svg|pdf|ico)$/i;
const TEST_PATTERN = /(^|\/)(tests?|framework_tests|__tests__)(\/|$)/;
const TEST_FILE_PATTERN = /(^|\/)(test[_-][^/]*|[^/]*[._-]test)\.(js|mjs|cjs|ts|tsx|py)$/;
const ENTRY_MARKERS = [
  [/^#!.*\b(node|python3?|sh|bash)\b/m, "shebang"],
  [/if __name__ == ["']__main__["']/, 'if __name__ == "__main__"'],
  [/\bdef main\s*\(/, "def main"],
  [/\b(?:function main|export const main\s*=)/, "javascript main"],
];
const IMPORT_PATTERNS = [
  /(?:import|export)[^'"\n]*from\s+['"]([^'"]+)['"]/g,
  /require\(\s*['"]([^'"]+)['"]\s*\)/g,
  /import\(\s*['"]([^'"]+)['"]\s*\)/g,
  /^\s*from\s+([\w.]+)\s+import\s/gm,
  /^\s*import\s+([\w.]+)(?:\s+as\s+\w+)?\s*$/gm,
];

function fail(message) {
  console.error(message);
  process.exit(1);
}

function git(args) {
  return execFileSync("git", args, { cwd: ROOT, encoding: "utf8" });
}

function sha256(value) {
  return crypto.createHash("sha256").update(value).digest("hex");
}

function ignored(file) {
  return EXCLUDED.some((entry) => file === entry || file.startsWith(`${entry}/`));
}

function moduleOf(file) {
  const [first] = file.split("/");
  return file.includes("/") ? first : "(root)";
}

function slug(value) {
  return value.replace(/[^a-zA-Z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "root";
}

function isTextFile(file) {
  return /\.(py|js|mjs|cjs|ts|tsx|jsx|json|ya?ml|toml|sh|bash|zsh|html|css)$/i.test(file)
    || ["Dockerfile", "Makefile", "Procfile"].includes(path.basename(file));
}

function readText(file) {
  return fs.readFileSync(path.join(ROOT, file), "utf8");
}

function resolveImport(source, literal, fileSet) {
  const candidates = [];
  if (literal.startsWith(".")) {
    const base = path.posix.normalize(path.posix.join(path.posix.dirname(source), literal));
    candidates.push(
      base, `${base}.py`, `${base}.js`, `${base}.mjs`, `${base}.ts`, `${base}.tsx`,
      `${base}/__init__.py`, `${base}/index.js`, `${base}/index.ts`,
    );
  } else if (/^[\w.]+$/.test(literal) && source.endsWith(".py")) {
    const base = literal.replaceAll(".", "/");
    candidates.push(`${base}.py`, `${base}/__init__.py`);
  }
  return candidates.find((candidate) => fileSet.has(candidate));
}

function collect() {
  const files = git(["ls-files", "--cached", "--others", "--exclude-standard", "-z"])
    .split("\0")
    .filter(Boolean)
    .map((file) => file.replaceAll("\\", "/"))
    .filter((file) => !ignored(file))
    .filter((file) => fs.existsSync(path.join(ROOT, file)))
    .sort();
  const modules = new Map();
  for (const file of files) {
    const key = moduleOf(file);
    if (!modules.has(key)) modules.set(key, []);
    modules.get(key).push(file);
  }
  if (modules.size > 20) fail(`CODEMAP ERROR: ${modules.size} primary nodes exceed the limit of 20`);

  const texts = new Map();
  for (const file of files) {
    if (isTextFile(file)) texts.set(file, readText(file));
  }

  const nodes = [...modules.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([name, moduleFiles]) => {
    const tests = moduleFiles.filter((file) => TEST_PATTERN.test(file) || TEST_FILE_PATTERN.test(file));
    const entrypoints = [];
    const evidence = [];
    for (const file of moduleFiles) {
      const text = texts.get(file);
      if (text === undefined) continue;
      const marker = ENTRY_MARKERS.find(([pattern]) => pattern.test(text));
      if (marker) {
        entrypoints.push(file);
        evidence.push({ path: file, symbol: marker[1] });
      }
    }
    return {
      id: slug(name),
      path: name === "(root)" ? "." : name,
      role: `Каталог ${name}: ${moduleFiles.length} файлов в scope`,
      file_count: moduleFiles.length,
      test_count: tests.length,
      entrypoint_count: entrypoints.length,
      entrypoints: entrypoints.slice(0, 8),
      tests: tests.slice(0, 12),
      constraints: [],
      evidence: evidence.slice(0, 6),
    };
  });

  const fileSet = new Set(files);
  const groupedEdges = new Map();
  const unresolved = [];
  let unresolvedCount = 0;
  const addEdge = (from, to, type, item) => {
    const key = `${from}->${to}:${type}`;
    const edge = groupedEdges.get(key) || { from, to, type, status: "proven", evidence: [], evidence_count: 0 };
    edge.evidence_count += 1;
    if (edge.evidence.length < 20) edge.evidence.push(item);
    groupedEdges.set(key, edge);
  };

  for (const [file, text] of texts) {
    const literals = new Set();
    for (const pattern of IMPORT_PATTERNS) {
      pattern.lastIndex = 0;
      for (const match of text.matchAll(pattern)) literals.add(match[1]);
    }
    for (const literal of literals) {
      const target = resolveImport(file, literal, fileSet);
      if (!target) {
        const rootName = literal.replace(/^\.+/, "").split(".")[0].split("/")[0];
        if (literal.startsWith(".") || modules.has(rootName)) {
          unresolvedCount += 1;
          if (unresolved.length < 50) unresolved.push({ path: file, symbol: literal, status: "unknown" });
        }
        continue;
      }
      const from = slug(moduleOf(file));
      const to = slug(moduleOf(target));
      if (from === to) continue;
      const evidence = { path: file, symbol: literal, target };
      addEdge(from, to, "imports", evidence);
      if (TEST_PATTERN.test(file) || TEST_FILE_PATTERN.test(file)) {
        addEdge(to, from, "covered_by", { path: file, symbol: literal, target });
      }
    }
  }

  const fingerprints = {};
  for (const node of nodes) {
    const key = node.path === "." ? "(root)" : node.path;
    const chunks = (modules.get(key) || []).filter((file) => !DOC_PATTERN.test(file)).map((file) =>
      Buffer.concat([Buffer.from(file), Buffer.from([0]), fs.readFileSync(path.join(ROOT, file)), Buffer.from([0])]),
    );
    fingerprints[node.id] = sha256(Buffer.concat(chunks));
  }

  const commit = git(["rev-parse", "HEAD"]).trim();
  const generatedAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  return {
    map: {
      schema_version: 2,
      generated_at: generatedAt,
      generated_from_commit: commit,
      scope: nodes.map((node) => node.path === "." ? "(root)" : `${node.path}/`),
      nodes,
      edges: [...groupedEdges.values()].sort((a, b) => `${a.from}:${a.to}:${a.type}`.localeCompare(`${b.from}:${b.to}:${b.type}`)),
      unresolved_relations: unresolved,
      unresolved_relation_count: unresolvedCount,
      flows: [],
    },
    lock: {
      schema_version: 2,
      current_commit: commit,
      working_tree_dirty: git(["status", "--porcelain", "--untracked-files=normal"]).trim().length > 0,
      generated_at: generatedAt,
      scanned_scope: nodes.map((node) => node.path === "." ? "(root)" : `${node.path}/`),
      excluded_directories: EXCLUDED,
      fingerprint_algorithm: "sha256(path UTF-8 + NUL + current file bytes + NUL), files sorted lexicographically",
      fingerprint_scope: "код и конфигурация; документация и изображения исключены",
      module_fingerprints: fingerprints,
    },
  };
}

function renderHtml(name, map) {
  const data = JSON.stringify(map).replaceAll("<", "\\u003c");
  return `<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>${name} · codemap</title>
<style>body{font:14px system-ui;background:#0f1419;color:#e6e6e6;margin:0}header,main{padding:18px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #34404a;padding:7px;text-align:left}code{color:#8bd5ff}.muted{color:#9aa7b1}</style></head>
<body><header><h1>${name} codemap</h1><p class="muted">nodes: ${map.nodes.length} · edges: ${map.edges.length} · unresolved: ${map.unresolved_relation_count}</p></header>
<main><h2>Modules</h2><table><thead><tr><th>Module</th><th>Files</th><th>Tests</th><th>Entrypoints</th></tr></thead><tbody id="nodes"></tbody></table>
<h2>Relations</h2><table><thead><tr><th>From</th><th>Type</th><th>To</th><th>Evidence</th></tr></thead><tbody id="edges"></tbody></table></main>
<script id="codemap-data" type="application/json">${data}</script><script>
const map=JSON.parse(document.getElementById('codemap-data').textContent);
document.getElementById('nodes').innerHTML=map.nodes.map(n=>'<tr><td><code>'+n.id+'</code></td><td>'+n.file_count+'</td><td>'+n.test_count+'</td><td>'+n.entrypoint_count+'</td></tr>').join('');
document.getElementById('edges').innerHTML=map.edges.map(e=>'<tr><td><code>'+e.from+'</code></td><td>'+e.type+'</td><td><code>'+e.to+'</code></td><td>'+e.evidence_count+'</td></tr>').join('');
</script></body></html>\n`;
}

const { map, lock } = collect();
if (CHECK) {
  let previous;
  try { previous = JSON.parse(fs.readFileSync(path.join(MAP_DIR, "codemap.lock"), "utf8")); }
  catch { fail("CODEMAP CHECK: FAIL — codemap.lock отсутствует или не читается"); }
  const stale = Object.keys(lock.module_fingerprints).filter(
    (id) => previous.module_fingerprints?.[id] !== lock.module_fingerprints[id],
  );
  const removed = Object.keys(previous.module_fingerprints || {}).filter((id) => !(id in lock.module_fingerprints));
  if (stale.length || removed.length) fail(`CODEMAP CHECK: FAIL — stale modules: ${[...stale, ...removed].join(", ")}`);
  console.log(`CODEMAP CHECK: PASS — ${map.nodes.length} modules match current source`);
  process.exit(0);
}

fs.mkdirSync(MAP_DIR, { recursive: true });
fs.writeFileSync(path.join(MAP_DIR, "codemap.json"), `${JSON.stringify(map, null, 2)}\n`);
fs.writeFileSync(path.join(MAP_DIR, "codemap.lock"), `${JSON.stringify(lock, null, 2)}\n`);
fs.writeFileSync(path.join(MAP_DIR, "codemap.html"), renderHtml(path.basename(ROOT), map));
console.log(`CODEMAP UPDATED: files=${map.nodes.reduce((sum, node) => sum + node.file_count, 0)}, nodes=${map.nodes.length}, edges=${map.edges.length}`);
