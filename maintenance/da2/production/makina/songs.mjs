import { createConnection } from 'node:net';

const socketPath = '/run/taiko-da2-makina-knowledge.sock';

async function documents(command, allowed) {
  const socket = createConnection(socketPath);
  socket.setTimeout(5000, () => socket.destroy(new Error('Catalog request timed out')));
  const chunks = [];
  const entries = new Map();
  try {
    socket.end(command + '\n');
    for await (const chunk of socket) chunks.push(chunk);
    const raw = Buffer.concat(chunks);
    let cursor = raw.indexOf(10) + 1;
    if (!cursor) throw new Error();
    const manifest = JSON.parse(raw.toString('utf8', 0, cursor));
    const expected = command === 'search' || command === 'list' ? [...allowed] : [command];
    if (manifest.length !== expected.length) throw new Error();
    for (const [index, [name, , size]] of manifest.entries()) {
      if (name !== expected[index] || !Number.isSafeInteger(size) || size < 1 || size > 16 * 1024 * 1024)
        throw new Error();
      const start = cursor;
      if (command !== 'list') cursor += size;
      const doc = raw.subarray(start, cursor);
      if (doc.subarray(0, 4096).includes(0)) throw new Error();
      entries.set(name, doc);
    }
    if (cursor !== raw.length) throw new Error();
    return entries;
  } catch {
    throw new Error('Public PostgreSQL catalog unavailable');
  } finally {
    socket.destroy();
  }
}

function publicText(file, doc, redact) {
  const text = doc.toString('utf8');
  const safe = redact(text);
  // A compact song array contains legitimate SECRET tags. Keep the original
  // line redaction on each field instead of dropping the entire catalog.
  if (file.endsWith('.json') && safe.trim() === '[REDACTED sensitive field]') {
    return redact(JSON.stringify(JSON.parse(text), null, 2));
  }
  return safe;
}

export async function querySongs(input, allowed, redact, maxOutput) {
  const { source, action, path = '', query = '' } = input;
  if (source !== 'taiko-songs' || (path && !allowed.has(path)))
    throw new Error('Only approved public song catalogs are available');
  if (action === 'read') {
    if (!allowed.has(path)) throw new Error('Only public text source files can be read');
    const docs = await documents(path, allowed);
    const text = publicText(path, docs.get(path), redact);
    const offset = Number.isInteger(input.offset) ? Math.max(0, Math.min(input.offset, text.length)) : 0;
    return { source, path, offset, text: text.slice(offset, offset + maxOutput),
      nextOffset: offset + maxOutput < text.length ? offset + maxOutput : null };
  }
  if (action === 'list') {
    const files = [...(await documents('list', allowed)).keys()];
    return { source, files: path ? files.filter(name => path === name) : files, bounded: true };
  }
  if (action !== 'search' || typeof query !== 'string' || query.length < 2 || query.length > 160)
    throw new Error('Search requires a literal query of 2-160 characters');
  const matches = [];
  const needle = query.toLowerCase();
  const docs = await documents(path || 'search', allowed);
  let scanned = 0;
  const start = Date.now();
  for (const [file, doc] of docs) {
    if (++scanned > 300 || Date.now() - start > 3000) break;
    const text = publicText(file, doc, redact);
    const at = text.toLowerCase().indexOf(needle);
    if (at >= 0) {
      matches.push({ path: file, offset: at, excerpt: text.slice(Math.max(0, at - 180), at + 420) });
      if (matches.length >= 15) break;
    }
  }
  return { source, matches, scanned, bounded: true };
}
