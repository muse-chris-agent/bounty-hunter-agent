#!/usr/bin/env node
// MOCK kit CLI — a test double for the real make.fun kit CLI
// (cli/makefun.mjs). It speaks the same bundle/submit interface the
// agent's makefun.py wrapper calls, but it works entirely against the
// local mock server: no network to make.fun, no keys, no money.
//
//   node cli/makefun.mjs bundle --repo <path> --out <bundle.tar.gz> [--trace <path>]
//   node cli/makefun.mjs submit --competition <slug> --repo-url <url>
//       --commit <sha> --title <name> --bundle <file>
//
// bundle stages the repo contents (plus the run trace, when given) into a
// temp dir and tars it. submit POSTs the submission to the mock server
// ($BH_MOCK_BASE_URL, set by the executor) and prints the receipt JSON.
// The mock server records the submission and returns a fake receipt.
//
// This file is a test fixture. It is never used in live mode.

import { execFileSync } from "node:child_process";
import {
  copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync,
  rmSync, statSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith("--")) {
      const key = argv[i].slice(2);
      out[key] = argv[i + 1] !== undefined && !argv[i + 1].startsWith("--") ? argv[++i] : true;
    }
  }
  return out;
}

function fail(msg) {
  console.error(`mock-kit: ${msg}`);
  process.exit(2);
}

function copyTree(src, dest) {
  for (const name of readdirSync(src)) {
    if (name === ".git") continue;
    const s = join(src, name);
    const d = join(dest, name);
    if (statSync(s).isDirectory()) {
      mkdirSync(d, { recursive: true });
      copyTree(s, d);
    } else {
      copyFileSync(s, d);
    }
  }
}

function cmdBundle(args) {
  const repo = args.repo;
  const out = args.out;
  if (!repo || !existsSync(repo)) fail("--repo <path> must exist");
  if (!out) fail("--out <bundle.tar.gz> is required");
  if (!out.endsWith(".tar.gz")) fail("--out must end in .tar.gz");
  const stage = mkdtempSync(join(tmpdir(), "mock-kit-bundle-"));
  try {
    copyTree(repo, stage);
    if (args.trace) {
      if (!existsSync(args.trace)) fail(`--trace file not found: ${args.trace}`);
      copyFileSync(args.trace, join(stage, "trace.jsonl"));
    }
    execFileSync("tar", ["-czf", out, "-C", stage, "."], { stdio: "pipe" });
  } finally {
    rmSync(stage, { recursive: true, force: true });
  }
  console.log(JSON.stringify({ ok: true, bundle: out, bytes: statSync(out).size }));
}

async function cmdSubmit(args) {
  const base = process.env.BH_MOCK_BASE_URL;
  if (!base) fail("BH_MOCK_BASE_URL is not set (mock server URL)");
  for (const k of ["competition", "repo-url", "commit", "title", "bundle"]) {
    if (!args[k]) fail(`--${k} is required`);
  }
  if (!existsSync(args.bundle)) fail(`bundle not found: ${args.bundle}`);
  const body = {
    slug: args.competition,
    repo_url: args["repo-url"],
    commit_sha: args.commit,
    title: args.title,
    bundle: basename(args.bundle),
  };
  const resp = await fetch(`${base}/api/submissions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const text = await resp.text();
  if (!resp.ok) fail(`mock server rejected the submission (HTTP ${resp.status}): ${text.slice(0, 200)}`);
  console.log(text);
}

const [cmd, ...rest] = process.argv.slice(2);
const args = parseArgs(rest);
if (cmd === "bundle") {
  cmdBundle(args);
} else if (cmd === "submit") {
  await cmdSubmit(args);
} else {
  fail(`unknown command ${JSON.stringify(cmd)} (want bundle|submit)`);
}
