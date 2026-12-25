/** Validate synthetic Bot projections with the real Viewer decoder. */
import assert from 'node:assert/strict';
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
  assert.deepEqual(Object.values(decoded.modules).flat().map(card => card.actionId), entry.delivered);
  assert.equal(JSON.stringify(entry.snapshot), before);
  counts[entry.preferences.focus] = Object.fromEntries(Object.entries(decoded.modules).map(([module, cards]) => [module, cards.length]));
}

const duplicate = structuredClone(cases.find(entry => entry.snapshot.modules.pb.length > 4).snapshot);
duplicate.modules.pb[4].actionId = duplicate.modules.pb[0].actionId;
assert.throws(() => decodeSnapshot(duplicate), error =>
  error.statusCode === 502 && error.data?.code === 'INVALID_PROVIDER_RESPONSE');
process.stdout.write(JSON.stringify({ validatedCases: cases.length, duplicateRejected: true, counts })+'\n');
