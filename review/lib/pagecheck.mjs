// headless check of a review page: every video reaches readyState >= 2, images load, no page errors, switching variants works.
// usage: node pagecheck.mjs /abs/path/index.html
// needs puppeteer-core: resolved from PLAYTHRU_PUPPETEER (a dir containing node_modules/puppeteer-core, or its package.json) or
// the normal node resolution; Chrome from PLAYTHRU_CHROME (default /usr/bin/google-chrome).
import { createRequire } from 'node:module'; import path from 'node:path';
const base = process.env.PLAYTHRU_PUPPETEER ? path.join(process.env.PLAYTHRU_PUPPETEER, 'package.json') : import.meta.url;
const puppeteer = createRequire(base)('puppeteer-core');
const b = await puppeteer.launch({ executablePath: process.env.PLAYTHRU_CHROME || '/usr/bin/google-chrome', headless: 'new',
  args: ['--no-sandbox', '--allow-file-access-from-files', '--autoplay-policy=no-user-gesture-required'] });
const pg = await b.newPage(); const errs = []; pg.on('pageerror', (e) => errs.push(e.message)); pg.on('requestfailed', (r) => errs.push('fail ' + r.url()));
await pg.goto('file://' + process.argv[2], { waitUntil: 'load' }); await new Promise((r) => setTimeout(r, 5000));
const r = await pg.evaluate(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms)); const v = [...document.querySelectorAll('video')];
  const shown = () => v.filter((x) => getComputedStyle(x).visibility !== 'hidden').map((x) => x.src.split('/').pop());
  const out = { videos: v.length, notReady: v.filter((x) => x.readyState < 2).map((x) => x.src.split('/').pop()), steps: [] };
  for (const btn of [...document.querySelectorAll('#vb button')].slice(0, 4)) { btn.click(); await sleep(1200); out.steps.push(btn.textContent + ' -> ' + shown().join(',') + ' | ' + document.querySelector('[aria-live]').textContent); }
  out.cacheBusted = v.every((x) => /[?&]v=/.test(x.src)); out.version = document.getElementById('ver').textContent;
  out.brokenImgs = [...document.images].filter((i) => !i.naturalWidth).map((i) => i.src.split('/').pop()); return out; });
console.log(JSON.stringify(r, null, 1), 'errors', errs.slice(0, 5)); await b.close();
process.exit(r.notReady.length || r.brokenImgs.length || errs.length || !r.cacheBusted ? 1 : 0);
