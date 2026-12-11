/** Validate synthetic Bot projections with the real, unchanged Viewer decoder. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [contractPath, casesPath] = process.argv.slice(2);
assert.ok(contractPath && casesPath, 'Usage: node --experimental-transform-types verify_viewer_contract.mjs CONTRACT.ts CASES.json');
const { decodeSnapshot } = await import(pathToFileURL(resolve(contractPath)).href);
const cases = JSON.parse(await readFile(casesPath, 'utf8'));
assert.ok(Array.isArray(cases) && cases.length);
const counts = {};
for (const entry of cases) {
  const before = JSON.stringify(entry.snapshot);
  const decoded = decodeSnapshot(entry.snapshot);
  assert.deepEqual(Object.keys(decoded.modules), ['pb', 'flag', 'specialist', 'crown']);
  assert.ok(Object.values(decoded.modules).every(cards => cards.length <= 4));
  assert.equal(JSON.stringify(entry.snapshot), before);
  counts[entry.preferences.focus] = Object.fromEntries(Object.entries(decoded.modules).map(([module, cards]) => [module, cards.length]));
}

// Keep a negative probe: widening Viewer to accept the old six-card output
// must fail this integration check instead of silently changing its contract.
const oversized = structuredClone(cases.find(entry => entry.snapshot.modules.pb.length)?.snapshot);
assert.ok(oversized);
while (oversized.modules.pb.length < 6) {
  const card = structuredClone(oversized.modules.pb[0]);
  card.actionId = createHash('sha256').update('overflow-'+oversized.modules.pb.length).digest('hex');
  oversized.modules.pb.push(card);
}
assert.throws(() => decodeSnapshot(oversized), error =>
  error.statusCode === 502 && error.data?.code === 'INVALID_PROVIDER_RESPONSE');
process.stdout.write(JSON.stringify({ validatedCases: cases.length, oversizedRejected: true, counts })+'\n');
