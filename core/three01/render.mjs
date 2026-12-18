// node render.mjs <node_modules_dir> <out.png> [chromium_executable]
// Serves this folder + node_modules on localhost, opens scene.html in headless Chromium (SwiftShader WebGL, CPU), screenshots it.
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path'; import { pathToFileURL, fileURLToPath } from 'node:url';
const [nm, out, exe] = process.argv.slice(2);
const T0 = Date.now(); const here = path.dirname(fileURLToPath(import.meta.url));
const pw = await import(pathToFileURL(path.join(nm, 'playwright-core', 'index.mjs')).href);
const types = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript' };
const srv = http.createServer((q, r) => {
  const u = decodeURIComponent(q.url.split('?')[0]);
  const p = u.startsWith('/node_modules/') ? path.join(nm, u.slice(14)) : path.join(here, u === '/' ? 'scene.html' : u);
  if (!fs.existsSync(p) || fs.statSync(p).isDirectory()) { r.writeHead(404); return r.end(); }
  r.writeHead(200, { 'content-type': types[path.extname(p)] || 'application/octet-stream' }); fs.createReadStream(p).pipe(r);
});
await new Promise(res => srv.listen(0, '127.0.0.1', res));
const b = await pw.chromium.launch({ headless: true, executablePath: exe || undefined, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const T1 = Date.now();
const pg = await b.newPage({ viewport: { width: 1920, height: 1080 } });
pg.on('console', m => console.log('page:', m.text())); pg.on('pageerror', e => console.log('pageerror:', e.message));
await pg.goto(`http://127.0.0.1:${srv.address().port}/scene.html`);
await pg.waitForFunction(() => window.info && window.info.ready, null, { timeout: 600000 });
const info = await pg.evaluate(() => window.info);
await pg.screenshot({ path: out });
const T2 = Date.now();
console.log(JSON.stringify({ browser_launch_s: (T1 - T0) / 1000, page_build_and_render_s: (T2 - T1) / 1000, webgl_render_ms: info.render_ms, scene_total_ms: info.total_ms, gl: info.gl }));
await b.close(); srv.close();
