// Run with node --test tests/export_progress.cjs. No browser or local service required.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(require.resolve('../web/app.js'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));

async function setup(ext = 'pdf') {
  const timers = new Map(), elements = new Map(), requests = [];
  const noop = () => {};
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      value: '', classList: { add: noop, remove: noop, toggle: noop },
      add: noop, append: noop, replaceChildren: noop, querySelector: element,
      addEventListener: noop, removeAttribute: noop, setAttribute: noop,
      scrollTo: noop, click: noop, remove: noop
    });
    return elements.get(id);
  }
  const context = vm.createContext({
    document: { body: element('body'), getElementById: element, createElement: element,
      querySelector: element, querySelectorAll: () => [] },
    window: { addEventListener: noop }, Option: function () {}, URL, AbortController,
    setTimeout(fn, delay) { timers.set(fn, delay); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    fetch(path, options) {
      if (path === '/api/health') return Response.json({ ready: 1, total: 1 });
      return new Promise((resolve, reject) => {
        requests.push({ path, options, resolve, reject });
        options.signal.addEventListener('abort', () => reject(options.signal.reason));
      });
    }
  });
  const run = code => vm.runInContext(code, context);
  run(app);
  await settle();
  element('format').value = 'pdf';
  run('job="job1"; file={name:"input.pdf"}; result={originals:["X"],translations:["甲"],target:"zh-TW"}; edits={0:"校訂"};');
  context.inputExt = ext;
  run('result.ext=inputExt');
  const tick = () => {
    const next = [...timers].find(([, delay]) => delay === 1000)?.[0];
    if (!next) return false;
    timers.delete(next);
    next();
    return true;
  };
  return { element, run, requests, tick };
}

test('PDF preview polls sequentially, tolerates failures and keeps both notices on page turns', async () => {
  const { element, run, requests, tick } = await setup();
  const ready = run('save(true)');
  const output = requests.shift();
  assert.equal(output.path, '/api/export?id=job1');
  assert.ok(tick());
  const first = requests.shift();
  assert.equal(first.path, '/api/export-status?id=job1');
  assert.equal(first.options.headers['X-Lumi-Client'], 'ui');
  assert.equal(tick(), false);
  first.reject(new Error('offline'));
  await settle();
  for (const [stage, label] of [['page', '正在排版'], ['redact', '替換原文'], ['retry', '相容排版']]) {
    assert.ok(tick());
    requests.shift().resolve(Response.json({ stage, page: 2, total: 5 }));
    await settle();
    assert.ok(element('outputStatus').textContent.includes(label));
    assert.match(element('outputStatus').textContent, /2 \/ 5/);
  }
  output.resolve(Response.json({ ok: true }, { headers: { 'X-Fallback-Pages': '2,4' } }));
  await settle();
  assert.equal(tick(), false);
  for (let page = 0; page < 2; page++) {
    const turn = page ? run('turnPage(1)') : ready;
    const request = requests.shift();
    assert.equal(request.path, '/api/page?id=job1&index=' + page);
    request.resolve(new Response('png', { headers: { 'X-Extra': '1', 'X-Pages': '6' } }));
    await turn;
    assert.match(element('notice').textContent, /第 2、4 頁.*相容排版.*圖片與文字.*1 頁延伸譯文/);
  }
});

test('stopping a download aborts progress without losing edits, and retry can finish', async () => {
  const { element, run, requests, tick } = await setup();
  const stopped = run('save()');
  assert.ok(tick());
  element('stopOutput').onclick();
  await stopped;
  assert.ok(requests.splice(0).every(r => r.options.signal.aborted));
  assert.equal(tick(), false);
  assert.match(element('notice').textContent, /已停止等待/);
  const retry = run('save()');
  const request = requests.shift();
  assert.equal(JSON.parse(request.options.body).edits[0], '校訂');
  request.resolve(new Response('pdf', { headers: { 'X-Fallback-Pages': '3' } }));
  await retry;
  assert.equal(tick(), false);
  assert.match(element('notice').textContent, /第 3 頁改用相容排版/);
});

test('text converted to PDF does not request page progress', async () => {
  const { run, requests, tick } = await setup('txt');
  const saved = run('save()');
  assert.equal(tick(), false);
  requests.shift().resolve(new Response('pdf'));
  await saved;
  assert.equal(requests.length, 0);
});
