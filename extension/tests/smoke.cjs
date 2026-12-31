// Run with Node 20+ and Playwright. Mock the Chrome messaging boundary and the local
// translation engine, but exercise the worker, page, popup, DOM and native cues.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const file = name => path.resolve(__dirname, '..', name);
const manifest = JSON.parse(fs.readFileSync(file('manifest.json'), 'utf8'));
for (const name of [...Object.values(manifest.icons), manifest.action.default_popup, manifest.background.service_worker]) {
  assert(fs.existsSync(file(name)), 'Missing ' + name);
}
let listener, delay = 0, offline = false;
const calls = [];
vm.runInNewContext(fs.readFileSync(file('worker.js'), 'utf8'), {
  chrome: { runtime: { id: 'test', onMessage: { addListener: fn => { listener = fn; } } } },
  AbortSignal,
  fetch: async (url, options) => {
    assert.equal(url, 'http://127.0.0.1:17862/api/quick');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['X-Lumi-Client'], 'extension');
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
    const request = JSON.parse(options.body);
    assert(request.texts.length <= 16 && request.texts.join('').length <= 20000);
    calls.push(request);
    if (offline) throw new Error('offline');
    if (delay) await new Promise(resolve => setTimeout(resolve, delay));
    return Response.json({ translations: request.texts.map(text => '譯文 ' + text) });
  }
});
const translate = message => new Promise(resolve => {
  assert.equal(listener(message, { id: 'test', tab: {} }, resolve), true);
});

(async () => {
  const invalid = await translate({ type: 'lumi.translate', texts: ['text'], source: 'en', target: 'invalid' });
  assert.match(invalid.error, /語言/);
  assert.equal(calls.length, 0);
  const browser = await chromium.launch({ channel: process.env.CHROMIUM_CHANNEL || 'chrome', headless: true });
  try {
    const page = await browser.newPage();
    await page.exposeFunction('askWorker', translate);
    await page.setContent('<article><h1>Heading</h1><p>Read <a href="#link">this</a>.</p>' +
      '<blockquote><p>Inner paragraph</p></blockquote><div>Plain</div><p hidden>Private</p>' +
      '<p contenteditable>Do not edit</p><p translate="no">Ignored</p><textarea>Hidden</textarea>' +
      '<video></video></article>');
    const original = await page.locator('article').innerHTML();
    await page.evaluate(() => {
      globalThis.chrome.runtime = {
        id: 'test', sendMessage: window.askWorker,
        onMessage: { addListener: fn => { window.receive = fn; } }
      };
      window.command = (action, bilingual = true) => new Promise(resolve => {
        receive({ type: 'lumi.action', source: 'auto', target: 'zh-TW', action, bilingual }, { id: 'test' }, resolve);
      });
    });
    await page.addScriptTag({ path: file('page.js') });
    await page.addScriptTag({ path: file('page.js') });
    const send = (action, both = true) => page.evaluate(([action, both]) => window.command(action, both), [action, both]);
    const finish = async () => {
      await page.waitForFunction(async () => !(await window.command('status')).running);
      return send('status');
    };
    await send('page');
    assert.equal((await finish()).changed, true);
    assert.deepEqual(calls[0].texts, ['Heading', 'Read this.', 'Inner paragraph', 'Plain']);
    assert.equal(await page.locator('span').count(), 4);
    assert.match(await page.locator('p').first().innerText(), /Read this\.[\s\S]*譯文 Read this\./);
    await send('page', false);
    await finish();
    assert.equal(await page.locator('p').first().innerText(), '譯文 Read this.');
    await send('restore');
    assert.equal(await page.locator('article').innerHTML(), original);
    await page.evaluate(() => window.getSelection().selectAllChildren(document.querySelector('h1')));
    await send('selection');
    assert.equal((await finish()).selection.translated, '譯文 Heading');
    delay = 150;
    await send('page');
    await send('restore');
    await page.waitForTimeout(250);
    assert.equal(await page.locator('article').innerHTML(), original, 'stale translation appeared after restore');
    delay = 0;
    offline = true;
    await send('page');
    assert.match((await finish()).error, /無法連線/);
    offline = false;
    await page.evaluate(async () => {
      const video = document.querySelector('video');
      const canvas = document.createElement('canvas');
      canvas.getContext('2d').fillRect(1, 1, 10, 10);
      video.srcObject = canvas.captureStream(1);
      video.muted = true;
      const track = video.addTextTrack('subtitles', 'English', 'en');
      track.mode = 'showing';
      track.addCue(new VTTCue(0, 10, 'Good morning.'));
      window.track = track;
      await video.play();
    });
    assert.equal((await send('captions')).captions, true);
    await page.waitForFunction(() => window.track.cues[0].text.includes('譯文'));
    assert.equal(await page.evaluate(() => window.track.cues[0].text), 'Good morning.\n譯文 Good morning.');
    await send('restore');
    assert.equal(await page.evaluate(() => window.track.cues[0].text), 'Good morning.');

    const popup = await browser.newPage({ viewport: { width: 346, height: 600 } });
    let firstOpen = true;
    await popup.exposeFunction('sendCommand', async message => {
      const result = await send(message.action, message.bilingual);
      if (firstOpen && message.action === 'status') result.status = '';
      firstOpen = false;
      return result;
    });
    await popup.addInitScript(() => {
      globalThis.chrome.scripting = { executeScript: async () => [] };
      globalThis.chrome.tabs = { query: async () => [{ id: 1 }], sendMessage: (id, msg) => sendCommand(msg) };
    });
    await popup.goto(pathToFileURL(file('popup.html')).href);
    await popup.waitForFunction(() => !document.querySelector('#page').disabled);
    assert.equal(await popup.locator('h1').textContent(), manifest.name);
    assert.equal(await popup.title(), manifest.name);
    assert.equal(await popup.evaluate(() => document.querySelector('h1').offsetHeight <= 30), true);
    if (process.env.POPUP_PREVIEW) await popup.locator('body').screenshot({ path: process.env.POPUP_PREVIEW });
    await popup.locator('#page').click();
    await popup.waitForFunction(() => document.querySelector('#status').textContent.includes('已處理'));
    await popup.locator('#restore').click();
    await popup.locator('#restore').waitFor({ state: 'hidden' });
    assert.equal(await page.locator('article').innerHTML(), original);
    assert.equal(await popup.evaluate(() => document.documentElement.scrollWidth), 346);
    console.log('Passed worker validation, bilingual and translation-only modes, restore, selection, cancellation, offline, native subtitles and popup.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
