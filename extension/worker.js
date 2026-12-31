'use strict';

const languages = new Set(['en', 'zh-TW', 'zh-CN', 'ja', 'ko', 'fr', 'de', 'es']);

async function translate({ texts, source, target }) {
  if (!languages.has(target) || (source !== 'auto' && !languages.has(source)) ||
      !Array.isArray(texts) || !texts.length || texts.length > 16 ||
      texts.some(text => typeof text !== 'string' || !text.trim() || text.length > 4000)) {
    throw new Error('文字或語言設定不正確，請重新選取。');
  }
  let response;
  try {
    response = await fetch('http://127.0.0.1:17862/api/quick', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Lumi-Client': 'extension' },
      body: JSON.stringify({ texts, source, target }),
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
      signal: AbortSignal.timeout(28000)
    });
  } catch (error) {
    if (error.name === 'TimeoutError') {
      throw new Error('翻譯時間較長，請確認語言包已安裝，稍後再試。');
    }
    throw new Error('無法連線。請先在這台電腦啟動 LayoutLingo 主程式。');
  }
  const result = await response.json().catch(() => null);
  if (typeof result?.error === 'string' && result.error) throw new Error(result.error);
  if (!response.ok || !Array.isArray(result?.translations) ||
      result.translations.length !== texts.length ||
      result.translations.some(text => typeof text !== 'string' || !text.trim())) {
    throw new Error('本機程式沒有傳回完整譯文，請稍後再試。');
  }
  return { translations: result.translations };
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !sender.tab || message?.type !== 'lumi.translate') return;
  translate(message).then(reply, error => reply({ error: error.message }));
  return true;
});
