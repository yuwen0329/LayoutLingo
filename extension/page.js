'use strict';

// This script runs in an isolated world, once per explicitly chosen tab.
(() => {
  if (globalThis.__lumiActive) return;
  globalThis.__lumiActive = true;

  const undo = [];
  let revision = 0;
  let stopCaptions = null;
  const state = { running: false, selection: null, status: '', error: '' };

  async function request(texts, { source, target }) {
    let result;
    try {
      result = await chrome.runtime.sendMessage({ type: 'lumi.translate', texts, source, target });
    } catch {
      throw new Error('與 LayoutLingo 的連線中斷，請重新整理網頁後再試。');
    }
    if (result?.error) throw new Error(result.error);
    if (!result?.translations) throw new Error('請確認 LayoutLingo 主程式正在執行。');
    return result.translations;
  }

  function resetPage() {
    while (undo.length) undo.pop()();
  }

  function restore() {
    revision++;
    stopCaptions?.();
    resetPage();
    Object.assign(state, { running: false, selection: null, status: '已還原。', error: '' });
  }

  const blocks = 'p,h1,h2,h3,h4,h5,h6,blockquote,li,dt,dd,figcaption,th,td,summary,[role="heading"]';
  const skipped = 'pre,code,kbd,samp,script,style,textarea,input,button,select,video,audio,canvas,svg,math,' +
    '[aria-hidden="true"],[hidden],[translate="no"],.notranslate,[contenteditable]:not([contenteditable="false"])';

  function readPage() {
    const entries = [];
    for (const element of document.querySelectorAll(blocks + ',div')) {
      if (element.isContentEditable || element.closest(skipped)) continue;
      if (element.matches('div') && (element.parentElement?.closest(blocks) ||
          element.querySelector('div,section,article,main,aside,header,footer,form,nav'))) continue;
      if (element.querySelector(blocks + ',' + skipped + ',img,iframe,object')) continue;
      if (element.getClientRects().length === 0 || getComputedStyle(element).visibility !== 'visible') continue;
      const text = element.innerText.trim();
      if (!/\p{L}/u.test(text)) continue;
      entries.push({ element, text });
    }
    return entries;
  }

  function display({ element, text }, translation, { bilingual, target }) {
    if (!element.isConnected || element.innerText.trim() !== text || text === translation) return;
    const line = document.createElement('span');
    line.lang = target;
    line.translate = false;
    line.dir = 'auto';
    line.textContent = translation;
    line.style.overflowWrap = 'anywhere';
    line.style.whiteSpace = 'pre-line';
    if (bilingual) {
      Object.assign(line.style, {
        display: 'block', marginBlock: '.34em', paddingInlineStart: '.7em',
        borderInlineStart: '3px solid #27a394', fontWeight: 'normal',
        lineHeight: '1.6', textAlign: 'start'
      });
    } else {
      // Retain each DOM node and its listeners. Do not overwrite later site edits on undo.
      for (const node of element.childNodes) {
        if (node.nodeType === Node.TEXT_NODE) {
          const original = node.data;
          node.data = '';
          undo.push(() => { if (node.data === '') node.data = original; });
        } else if (node instanceof HTMLElement) {
          const originalStyle = node.getAttribute('style');
          const previous = node.style.display;
          const priority = node.style.getPropertyPriority('display');
          node.style.setProperty('display', 'none', 'important');
          const appliedStyle = node.getAttribute('style');
          undo.push(() => {
            if (node.getAttribute('style') === appliedStyle) {
              if (originalStyle === null) node.removeAttribute('style');
              else node.setAttribute('style', originalStyle);
            } else if (node.style.display === 'none') node.style.setProperty('display', previous, priority);
          });
        }
      }
    }
    element.append(line);
    undo.push(() => line.remove());
  }

  function pieces(text) {
    const chunks = [];
    let remaining = text;
    while (remaining.length > 1200) {
      const prefix = remaining.slice(0, 1200);
      const end = Math.max(...['。', '！', '？', '. ', '! ', '? ', '\n', ' '].map(ch => prefix.lastIndexOf(ch)));
      let length = end > 500 ? end + 1 : 1200;
      if (/[\uD800-\uDBFF]/.test(remaining[length - 1])) length--;
      chunks.push(remaining.slice(0, length).trim());
      remaining = remaining.slice(length).trimStart();
    }
    if (remaining) chunks.push(remaining);
    return chunks.filter(Boolean);
  }

  async function translatePage(settings, job) {
    resetPage();
    state.selection = null;
    const entries = readPage();
    if (!entries.length) throw new Error('找不到可翻譯的段落。可以先選取文字，再按「選取文字」。');
    let completed = 0;
    const tasks = entries.flatMap(entry => {
      entry.translated = [];
      const parts = pieces(entry.text);
      return parts.map((part, i) => ({ entry, part, last: i === parts.length - 1 }));
    });
    state.status = '正在翻譯 0 / ' + entries.length + ' 段';
    for (let i = 0; i < tasks.length;) {
      const batch = [];
      let size = 0;
      while (i < tasks.length && batch.length < 8 && size + tasks[i].part.length <= 1800) {
        size += tasks[i].part.length;
        batch.push(tasks[i++]);
      }
      const translations = await request(batch.map(task => task.part), settings);
      if (job !== revision) return;
      batch.forEach(({ entry, last }, index) => {
        entry.translated.push(translations[index]);
        if (last) {
          display(entry, entry.translated.join(' '), settings);
          completed++;
        }
      });
      state.status = '正在翻譯 ' + completed + ' / ' + entries.length + ' 段';
    }
    state.status = '已處理 ' + completed + ' 個段落。';
  }

  async function translateSelection(settings, job) {
    const original = window.getSelection()?.toString().trim();
    state.selection = null;
    if (!original) throw new Error('請先在網頁上反白選取要翻譯的文字。');
    if (original.length > 20000) throw new Error('請選取 20,000 字以內的文字，或使用文件翻譯。');
    state.status = '正在翻譯選取文字…';
    const translations = [];
    for (const part of pieces(original)) {
      const [translation] = await request([part], settings);
      if (job !== revision) return;
      translations.push(translation);
    }
    state.selection = { original, translated: translations.join(' ') };
    state.status = '已翻譯選取文字。';
  }

  function startCaptions(settings) {
    const videos = [...document.querySelectorAll('video')].sort((a, b) => Number(a.paused) - Number(b.paused));
    const track = videos.flatMap(video => [...video.textTracks]).find(item =>
      item.mode === 'showing' && ['subtitles', 'captions'].includes(item.kind)
    );
    if (!track) throw new Error('請先開啟影片的內建文字字幕。自訂播放器或內嵌字幕可能不支援。');
    const changes = new Map();
    let stopped = false, working = false, again = false;
    const update = async () => {
      if (stopped) return;
      if (working) { again = true; return; }
      working = true;
      try {
        const current = track.activeCues?.[0];
        if (!current) return;
        const list = track.cues;
        const start = Array.prototype.indexOf.call(list, current);
        if (start < 0) return;
        const tasks = [];
        // Read ahead so the next few lines can appear as soon as playback reaches them.
        for (let i = start; i < Math.min(list.length, start + 5); i++) {
          const cue = list[i];
          if (changes.has(cue) || typeof cue.text !== 'string') continue;
          const plain = (cue.getCueAsHTML?.().textContent || cue.text).trim();
          if (plain && plain.length <= 1200) tasks.push({ cue, plain, original: cue.text });
        }
        if (!tasks.length) return;
        const results = await request(tasks.map(task => task.plain), settings);
        if (stopped) return;
        tasks.forEach(({ cue, original, plain }, i) => {
          if (cue.text !== original || results[i] === plain) return;
          const safe = results[i].replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
          const value = settings.bilingual ? original + '\n' + safe : safe;
          changes.set(cue, { original, value });
          cue.text = value;
        });
      } catch (error) {
        if (!stopped) {
          stopCaptions();
          state.error = error.message;
        }
      } finally {
        working = false;
        if (again && !stopped) { again = false; void update(); }
      }
    };
    stopCaptions = () => {
      stopped = true;
      track.removeEventListener('cuechange', update);
      for (const [cue, { original, value }] of changes) {
        if (cue.text === value) cue.text = original;
      }
      stopCaptions = null;
      state.status = '已還原影片字幕。';
    };
    track.addEventListener('cuechange', update);
    state.status = '影片字幕翻譯已開啟。';
    void update();
  }

  async function run(settings) {
    const { action, source, target } = settings;
    if (action === 'restore') return restore();
    if (state.running) return;
    state.error = '';
    if (action === 'captions' && stopCaptions) return stopCaptions();
    const job = ++revision;
    state.running = true;
    try {
      if (source === target) throw new Error('請選擇不同的原文和譯文語言。');
      if (action === 'page') await translatePage(settings, job);
      if (action === 'selection') await translateSelection(settings, job);
      if (action === 'captions') startCaptions(settings);
    } catch (error) {
      if (job === revision) state.error = error.message;
    } finally {
      if (job === revision) state.running = false;
    }
  }

  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id || message?.type !== 'lumi.action') return;
    if (message.action !== 'status') void run(message);
    reply({ ...state, changed: undo.length > 0, captions: !!stopCaptions });
  });
})();
