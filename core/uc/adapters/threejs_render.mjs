// uc.adapter/1 Three.js session renderer. One browser per worker session, reused across tasks.
// Usage: node threejs_render.mjs <scene_html> <node_modules_dir> <width> <height>
// stdin: one JSON task per line {task_id, data_dir, frames:[...], out_dir}
// stdout: one JSON result per line.
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path'; import readline from 'node:readline';
import { pathToFileURL } from 'node:url';
const [scene, nm, W, H] = process.argv.slice(2);
const pw = await import(pathToFileURL(path.join(nm, 'playwright-core', 'index.mjs')).href);
// real paths: a symlink inside an allowed folder must not reach outside it
const ROOT = fs.realpathSync(path.dirname(path.resolve(scene))); const SCENE = path.basename(scene); const NM = fs.realpathSync(path.resolve(nm));
// containment by path segments, not string prefix (/a/sc must not admit /a/sc2/...)
const inside = (base, p) => { const r = path.relative(base, p); return r === '' || (!r.startsWith('..') && !path.isAbsolute(r)); };
let dataDir = null;
const types = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json' };
const srv = http.createServer((q, r) => {
  const u = decodeURIComponent(q.url.split('?')[0]);
  let p;
  if (u.startsWith('/node_modules/')) p = path.join(NM, u.slice('/node_modules/'.length));
  else if (dataDir && fs.existsSync(path.join(dataDir, path.basename(u))) && u.split('/').length === 2) p = path.join(dataDir, path.basename(u));
  else p = path.join(ROOT, u);
  if (!fs.existsSync(p)) { r.writeHead(404); return r.end(); }
  p = fs.realpathSync(p);
  const okRoot = inside(ROOT, p) || inside(NM, p) || (dataDir && inside(dataDir, p));
  if (!okRoot || fs.statSync(p).isDirectory()) { r.writeHead(404); return r.end(); }
  r.writeHead(200, { 'content-type': types[path.extname(p)] || 'application/octet-stream', 'cache-control': 'no-store' });
  fs.createReadStream(p).pipe(r);
});
await new Promise(res => srv.listen(0, '127.0.0.1', res));
const port = srv.address().port;
const t0 = Date.now();
const browser = await pw.chromium.launch({ headless: true, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const launch_ms = Date.now() - t0;
process.stdout.write(JSON.stringify({ ready: true, launch_ms, port }) + '\n');
const rl = readline.createInterface({ input: process.stdin });
for await (const line of rl) {
  if (!line.trim()) continue;
  const task = JSON.parse(line);
  const out = { task_id: task.task_id, ok: false, frames: [], errors: [] };
  let page;
  try {
    dataDir = fs.realpathSync(path.resolve(task.data_dir));
    fs.mkdirSync(task.out_dir, { recursive: true });
    const s0 = Date.now();
    page = await browser.newPage({ viewport: { width: +W, height: +H } });
    page.on('pageerror', e => out.errors.push(String(e)));
    // only this task's own server may be reached: an undeclared external dependency fails the task (it is not fingerprinted)
    await page.route('**/*', route => {
      const u = route.request().url();
      if (u.startsWith(`http://127.0.0.1:${port}/`) || u.startsWith('data:') || u.startsWith('blob:')) return route.continue();
      out.errors.push('blocked external request: ' + u); return route.abort();
    });
    await page.goto(`http://127.0.0.1:${port}/${SCENE}#${encodeURIComponent(JSON.stringify(task.params || {}))}`);
    await page.waitForFunction(() => window.info && window.info.ready, null, { timeout: 180000 });
    out.setup_ms = Date.now() - s0;
    let k = 0;
    for (const i of task.frames) {
      const w0 = Date.now();
      const r = await page.evaluate(i => window.renderFrame(i), i);
      fs.writeFileSync(path.join(task.out_dir, `f_${String(k).padStart(6, '0')}.png`), Buffer.from(r.url.split(',')[1], 'base64'));
      out.frames.push({ i, wall_ms: Date.now() - w0 }); k++;
    }
    out.ok = out.errors.length === 0;
  } catch (e) { out.errors.push(String(e && e.stack || e)); }
  finally { if (page) await page.close().catch(() => {}); }
  process.stdout.write(JSON.stringify(out) + '\n');
}
await browser.close(); srv.close();
