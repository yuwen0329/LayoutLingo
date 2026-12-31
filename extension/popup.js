'use strict';

const el = id => document.getElementById(id);
const languages = {
  'zh-TW': '繁體中文', 'zh-CN': '簡體中文', en: '英文', ja: '日文',
  ko: '韓文', fr: '法文', de: '德文', es: '西班牙文'
};
for (const [value, label] of Object.entries(languages)) {
  el('source').add(new Option(label, value));
  el('target').add(new Option(label, value));
}
for (const id of ['source', 'target']) {
  const saved = localStorage.getItem(id);
  if (saved && languages[saved]) el(id).value = saved;
  el(id).onchange = () => localStorage.setItem(id, el(id).value);
}
const only = document.querySelector('input[value="only"]');
if (localStorage.getItem('mode') === 'only') only.checked = true;
document.querySelector('fieldset').onchange = () => {
  localStorage.setItem('mode', only.checked ? 'only' : 'both');
  el('original').hidden = only.checked;
};

let tabId, poll, revision = 0;
function showMessage(message, error = false) {
  el('status').textContent = message;
  el('status').classList.toggle('error', !!error);
}

function render(state) {
  const { running, changed, captions, selection, error, status } = state;
  el('page').disabled = running;
  el('selection').disabled = running;
  el('captions').disabled = running;
  el('captions').querySelector('span').textContent = captions ? '停止字幕' : '影片字幕';
  el('restore').hidden = !running && !changed && !captions && !selection;
  el('restore').textContent = running ? '停止並還原' : '全部還原';
  el('result').hidden = !selection;
  el('original').hidden = only.checked;
  el('original').textContent = selection?.original || '';
  el('translated').textContent = selection?.translated || '';
  showMessage(error || status || '由本機的 LayoutLingo 翻譯。', !!error);
  if (running || captions) poll = setTimeout(() => command('status'), 600);
}

function inaccessible() {
  showMessage('目前無法存取此頁，請在一般網頁開啟 LayoutLingo。', true);
  for (const item of document.querySelectorAll('button')) item.disabled = true;
}

async function command(action) {
  clearTimeout(poll);
  const current = ++revision;
  try {
    const result = await chrome.tabs.sendMessage(tabId, {
      type: 'lumi.action', action, source: el('source').value,
      target: el('target').value, bilingual: !only.checked
    }, { frameId: 0 });
    if (current === revision) render(result);
  } catch {
    if (current === revision) inaccessible();
  }
}

async function init() {
  const buttons = ['page', 'selection', 'captions', 'restore'];
  for (const id of buttons) el(id).disabled = true;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    tabId = tab.id;
    await chrome.scripting.executeScript({ target: { tabId }, files: ['page.js'] });
    for (const id of buttons) {
      el(id).disabled = false;
      el(id).onclick = () => command(id);
    }
    await command('status');
  } catch {
    inaccessible();
  }
}

el('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(el('translated').textContent);
    el('copy').textContent = '已複製';
  } catch {
    el('copy').textContent = '請手動複製';
  }
  setTimeout(() => { el('copy').textContent = '複製譯文'; }, 1600);
};
init();
