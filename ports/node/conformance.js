#!/usr/bin/env node
// sf-process-governor — Node port conformance check.
// Reproduces telemetry.subject() and pressure scoring; verifies against ../conformance/vectors.tsv.
'use strict';
const fs = require('fs');
const path = require('path');

const W = { error: 0.30, retry: 0.15, fail: 0.20, oom: 0.50, timeout: 0.45,
            poll_minute: 0.04, resource_over: 0.40, stall_minute: 0.03 };

function tok(s) {
  // mirror Python _tok: str(s or "na") -> replace [^A-Za-z0-9_]+ with '-' -> strip '-' -> or "na"
  if (s === undefined || s === null || s === '') s = 'na';
  s = String(s).replace(/[^A-Za-z0-9_]+/g, '-').replace(/^-+|-+$/g, '');
  return s === '' ? 'na' : s;
}
function subject(prefix, kind, env, pack, agent) {
  return [prefix, tok(kind), tok(env), tok(pack), tok(agent)].join('.');
}
function pressureAdd(sig) {
  return W.error * sig[0] + W.retry * sig[1] + W.fail * sig[2] + W.oom * sig[3]
       + W.timeout * sig[4] + W.poll_minute * (sig[5] / 60.0)
       + W.resource_over * Math.max(0.0, sig[6] - 1.0)
       + W.stall_minute * (sig[7] / 60.0);
}

const tsv = fs.readFileSync(path.join(__dirname, '..', 'conformance', 'vectors.tsv'), 'utf8');
let pass = 0, fail = 0;
for (const line of tsv.split('\n')) {
  if (!line || line.startsWith('#')) continue;
  const f = line.split('\t');
  if (f[0] === 'SUBJECT') {
    // SUBJECT prefix kind env pack agent => expected
    const [, prefix, kind, env, pack, agent, , expected] = f;
    const got = subject(prefix, kind, env, pack, agent);
    if (got === expected) pass++; else { fail++; console.error(`SUBJECT FAIL want=${expected} got=${got}`); }
  } else if (f[0] === 'PRESSURE') {
    const sig = f.slice(1, 9).map(Number);
    const add = pressureAdd(sig), p = Math.min(1.0, add);
    const wantAdd = Number(f[10]), wantP = Number(f[11]);
    if (Math.abs(add - wantAdd) < 1e-6 && Math.abs(p - wantP) < 1e-6) pass++;
    else { fail++; console.error(`PRESSURE FAIL want=${wantAdd}/${wantP} got=${add}/${p}`); }
  }
}
console.log(`node: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
