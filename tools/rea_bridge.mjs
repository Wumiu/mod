// Persistent local MCP bridge; keeps one Ghidra session for related queries.
import { spawn } from 'node:child_process';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const NODE = process.execPath;
// Point REA_AGENTS_PATH at rea-agents/scripts/rea.mjs. Defaults to a local npm install.
const REA = process.env.REA_AGENTS_PATH ||
  path.join(process.env.REA_HOME || 'D:/tools/rea', 'node_modules/rea-agents/scripts/rea.mjs');
const PORT = Number(process.env.REA_BRIDGE_PORT || 18771);
const WORK = process.env.REA_BRIDGE_WORKDIR || fileURLToPath(new URL('../_dev/rea/', import.meta.url));
fs.mkdirSync(WORK, { recursive: true });

if (!fs.existsSync(REA)) {
  console.error('rea not found: ' + REA);
  console.error('set REA_AGENTS_PATH to .../rea-agents/scripts/rea.mjs');
  process.exit(1);
}

const child = spawn(NODE, [REA, '--mcp'], { stdio: ['pipe', 'pipe', 'pipe'], env: process.env });
let buf = '';
const pending = new Map();
let nextId = 0;

child.stdout.on('data', (d) => {
  buf += d.toString('utf8');
  let i;
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i).trim();
    buf = buf.slice(i + 1);
    if (!line) continue;
    let msg;
    try { msg = JSON.parse(line); } catch { continue; }
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
  }
});
child.stderr.on('data', (d) => fs.appendFileSync(path.join(WORK, 'bridge.log'), d));
child.on('exit', (c) => { console.error('rea mcp exited', c); });

function rpc(method, params, timeoutMs = 900000) {
  const id = ++nextId;
  return new Promise((res, rej) => {
    const t = setTimeout(() => { pending.delete(id); rej(new Error('timeout ' + method)); }, timeoutMs);
    pending.set(id, (m) => { clearTimeout(t); res(m); });
    child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
  });
}

await rpc('initialize', {
  protocolVersion: '2025-06-18',
  capabilities: {},
  clientInfo: { name: 'dsh-bridge', version: '1' },
}, 120000);
child.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) + '\n');

const tools = await rpc('tools/list', {}, 60000);
fs.writeFileSync(path.join(WORK, 'tools.json'), JSON.stringify(tools.result?.tools ?? [], null, 1));

const server = http.createServer((req, res) => {
  if (req.method === 'GET') {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ ok: true, tools: (tools.result?.tools ?? []).length }));
    return;
  }
  let body = '';
  req.on('data', (c) => (body += c));
  req.on('end', async () => {
    try {
      const { name, args } = JSON.parse(body);
      const out = await rpc('tools/call', { name, arguments: args ?? {} });
      res.writeHead(200, { 'content-type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify(out));
    } catch (e) {
      res.writeHead(500, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ error: String(e) }));
    }
  });
});
server.listen(PORT, '127.0.0.1', () => console.log('bridge on ' + PORT));
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    server.close();
    child.stdin.end();
    child.kill();
  });
}
