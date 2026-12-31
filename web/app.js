"use strict";
const $ = id => document.getElementById(id);
const show = (id, yes) => { $(id).hidden = !yes; };
const languages = {"zh-TW":"繁體中文",en:"英文",ja:"日文",ko:"韓文","zh-CN":"簡體中文",fr:"法文",de:"德文",es:"西班牙文"};
for (const [code, name] of Object.entries(languages)) {
  $("source").add(new Option(name, code));
  $("target").add(new Option(name, code));
}
let textMode = false, file = null, job = "", result = null, working = false, exporting = false;
let domains = {};
let edits = {}, page = 0, version = 0, previewURL = "", previewing = false;
let pdfIndex = 0, pageCount = 0, lastTouch = 0;
let previewFallback = "", previewExtra = 0;
let outputRequest = null;
const outputTimeout = 180000;
function touch() {
  if(job && result && Date.now()-lastTouch > 120000){
    lastTouch=Date.now();
    api("touch?id="+job, {method:"POST"}).catch(e=>notify(e.message));
  }
}
const pageSize = 20;
const ext = () => textMode ? "txt" : file?.name.split(".").pop().toLowerCase();
const both = () => document.querySelector("input[name=mode]:checked").value === "both";
const output = () => $("format").value || ext();
const sleep = n => new Promise(r => setTimeout(r, n));
const notify = (message = "") => {
  $("notice").textContent = message;
  show("notice", !!message);
};
async function api(path, options = {}) {
  let response;
  try {
    response = await fetch("/api/" + path, {...options, headers:{"X-Lumi-Client":"ui"}});
  } catch {
    throw new Error("無法連上本機服務，請重新啟動 LayoutLingo.cmd。");
  }
  if (!response.ok) throw new Error((await response.json()).error || "操作失敗，請再試一次。");
  return response;
}
async function health() {
  try {
    const {ready,total,domains:catalog,domainErrors} = await (await api("health")).json();
    domains = catalog || {};
    for (const [id, label] of Object.entries(domains).sort((a,b) => a[1].localeCompare(b[1], "zh-TW"))) {
      $("domain").add(new Option(label, id));
    }
    if (domainErrors?.length) notify("下列本機詞庫無法載入，請檢查格式後重啟程式。" + domainErrors.join("、"));
    $("health").classList.toggle("bad", ready < total);
    $("health").querySelector("span").textContent = ready === total ? "本機已就緒" : "缺少語言包";
    $("packs").textContent = "已安裝 " + ready + " / " + total + " 個本機語言包。" +
      (ready < total ? "請執行 Install.cmd 補齊。" : "目前支援 7 種語言及繁簡轉換。");
  } catch (err) {
    $("health").querySelector("span").textContent = "服務未啟動";
    $("health").classList.add("bad"); notify(err.message);
  }
}
function formats() {
  const choices = ext() === "docx" ? [["docx","Word 文件（可編輯）"],["pdf","固定版面 PDF（需本機 Word）"]] :
    ext() === "txt" ? [["txt","純文字 TXT"],["docx","Word 文件 DOCX"],["pdf","PDF 文件"]] : [];
  $("format").replaceChildren(...choices.map(([code,label]) => new Option(label, code)));
  show("formatLabel", choices.length > 0);
}
function controls() {
  const locked = working || exporting;
  const type = output();
  const ready = textMode ? !!$("original").value.trim() : !!file;
  for (const id of ["docsTab","textTab","sample","remove","again","source","target","format","preview","review","prev","next","copyBtn"]) $(id).disabled = locked;
  const englishToChinese = ["auto", "en"].includes(result?.source || $("source").value) && $("target").value.startsWith("zh-");
  show("domainLabel", englishToChinese);
  const automatic = englishToChinese && result && $("domain").value === "auto";
  show("domainNote", !!automatic);
  if (automatic) {
    const matched = result.evidence || [];
    const fields = (result.fields || []).map(code => domains[code]).filter(Boolean);
    $("domainNote").textContent = matched.length ? "辨識線索　" + matched.join("、") :
      fields.length ? "依段落套用　" + fields.slice(0,3).join("、") :
      "領域線索不足，已採用一般翻譯。可按「重新翻譯」手動指定領域。";
  }
  $("domain").disabled = $("source").disabled = $("target").disabled = locked || !!result;
  $("flip").disabled = locked || !!result;
  $("format").disabled = locked || (!!result && ext()==="docx");
  document.querySelectorAll("input[name=mode]").forEach(e => e.disabled = locked);
  $("action").disabled = locked || !ready;
  $("action").querySelector("span").textContent = working ? "翻譯中…" : result ? "下載 " + type.toUpperCase() : "開始翻譯";
  show("outputWait", exporting);
  $("action").querySelector("use").setAttribute("href", result ? "#download" : "#arrow");
  $("singleHelp").textContent = type==="txt" ? "只保留翻譯後的文字" : "以譯文取代原文，保留原版面";
  const info = {
    pdf:["左側原文，右側譯文，逐頁並排","內文依原欄位調整行距與換行。譯文過長時會縮小字級或移至附頁。圖片內文字不翻譯。"],
    docx:["原文在前，譯文從新頁開始","保留樣式與表格，譯文長度可能改變分頁。需固定位置可選 PDF。"],
    pptx:["原投影片後接同版面譯頁","沿用文字框和圖片位置，長譯文可能縮小，請在 PowerPoint 檢查。"],
    xlsx:["每張原工作表後附一張翻譯表","保留表格、欄寬和公式。長譯文請留意欄寬及跨表參照。"],
    txt:["每段原文下方附上譯文","依原文分段輸出，保留空白行。"],
    srt:["每行原文下方附上譯文","保留原始時間碼、順序與字幕標籤。"]
  };
  let [pair,hint] = info[type==="vtt"?"srt":type] || ["將原文與譯文放在同一份檔案","依原檔格式輸出，原始檔案不會被覆寫。"];
  if (ext()==="txt" && type!=="txt") {
    pair = type==="pdf" ? "左側原文，右側譯文" : "每段原文下方附上譯文";
    hint = "以原文段落重新排版，輸出 " + type.toUpperCase() + " 文件。";
  }
  if (ext()==="docx" && type==="pdf") hint = "本機 Word 會先將文件定版，再翻譯 PDF。請僅使用可信任的文件。";
  $("bothHelp").textContent = pair;
  $("hintText").textContent = hint;
  show("preview", type==="pdf");
  show("sample", !textMode && !result && !working);
  $("prev").disabled = locked || page===0;
  $("next").disabled = locked || !result || (page+1)*pageSize>=result.originals.length;
  $("before").disabled = locked || pdfIndex===0;
  $("after").disabled = locked || pdfIndex+1>=pageCount;
}
function render() {
  const editing = !working && !result;
  show("drop", editing && !textMode && !file);
  show("selected", editing && !textMode && !!file);
  show("textInput", editing && textMode);
  show("busy", working); show("result", !!result);
  $("docsTab").classList.toggle("active", !textMode);
  $("textTab").classList.toggle("active", textMode);
  $("heading").textContent = textMode ? "文字翻譯" : "文件翻譯";
  $("sub").textContent = textMode ? "輸入文字，在本機翻譯並匯出檔案。" : "在本機翻譯文件，保留原有圖表與版面。";
  controls();
}
function clearPreview() {
  previewing = false;
  previewFallback = "";
  previewExtra = 0;
  $("proof").removeAttribute("src");
  $("proof").classList.remove("enlarged");
  $("zoom").textContent="放大";
  if (previewURL) URL.revokeObjectURL(previewURL);
  previewURL = "";
  show("viewer",false); show("pairs",true);
  document.querySelector("#result > .pager").hidden = !result || result.originals.length <= pageSize;
  $("review").classList.add("active"); $("preview").classList.remove("active");
}
function dropJob(id) {
  if (id) api("clear?id="+id,{method:"POST",keepalive:true}).catch(()=>{});
}
function reset() {
  version++; dropJob(job);
  job = ""; working = false; result = null; page = 0; edits = {};
  $("pairs").replaceChildren(); clearPreview(); notify();
  $("phase").textContent = "正在讀取文件…";
  $("percent").textContent = ""; document.querySelector("progress").value = 0;
  render();
}
function switchTo(text) {
  if (text === textMode) return;
  if (result && !confirm("切換工具會清除目前的翻譯結果，請先下載需要的檔案。確定切換？")) return;
  textMode = text; formats(); reset();
}
function selectFile(f) {
  if (!f) return;
  const type = f.name.split(".").pop().toLowerCase();
  if (!["pdf","docx","pptx","xlsx","txt","vtt","srt"].includes(type)) return notify("不支援此副檔名。請先另存為 PDF 或支援的格式。");
  const max = type==="pdf" ? 100 : ["txt","vtt","srt"].includes(type) ? 5 : 50;
  if (!f.size || f.size > max*1048576) return notify("請使用有內容且小於 " + max + " MB 的文件。");
  file = f;
  $("name").textContent = f.name;
  $("size").textContent = type.toUpperCase() + "  ·  " + (f.size >= 1048576 ? (f.size/1048576).toFixed(1)+" MB" : Math.max(1,Math.round(f.size/1024))+" KB");
  formats(); reset();
}
function review() {
  clearPreview();
  touch();
  const start = page*pageSize;
  const pairs = $("pairs");
  pairs.replaceChildren();
  result.originals.slice(start,start+pageSize).forEach((original, index)=>{
    const i = start + index;
    const block = document.createElement("article"), p = document.createElement("p"), area = document.createElement("textarea");
    p.textContent = original;
    area.value = edits[i] ?? result.translations[i];
    area.rows = Math.min(8, Math.max(1, Math.ceil(area.value.length/35)));
    area.setAttribute("aria-label","第 "+(i+1)+" 段譯文");
    area.spellcheck = false;
    area.oninput = () => { edits[i] = area.value; touch(); };
    block.append(p,area); pairs.append(block);
  });
  pairs.scrollTop = 0;
  $("page").textContent = (page+1)+" / "+Math.ceil(result.originals.length/pageSize);
  controls();
}
async function start() {
  if (working || exporting) return;
  if ($("source").value === $("target").value) return notify("請選擇不同的原文和譯文語言。");
  const body = textMode ? new Blob([$("original").value]) : file;
  if (!body || !body.size) return;
  const run = ++version;
  const query = new URLSearchParams({ext:ext(),source:$("source").value,target:$("target").value,
    domain:$("domainLabel").hidden ? "auto" : $("domain").value, fixed:ext()==="docx" && output()==="pdf" ? 1:0});
  notify(); working = true; render();
  try {
    const {id} = await (await api("start?"+query,{method:"POST",body})).json();
    if(run!==version){dropJob(id);return;}
    job = id;
    while (run===version) {
      const state = await (await api("status?id="+id)).json();
      if (run!==version) return;
      if(state.status==="error") throw new Error(state.error);
      if(state.status==="done"){
        result=state; working=false;
        $("summary").textContent = (file && !textMode ? file.name+" · " : "") + languages[state.source]+" → "+languages[state.target]+
          (state.pivot?"（經英文轉譯）":"")+(domains[state.domain]?" · "+domains[state.domain]+"術語":
            state.fields?.length?" · 跨領域術語":"")+
          " · "+state.originals.length+" 段，可直接修改譯文";
        if(state.source === state.target) notify("偵測到原文與譯文語言相同。若結果不符預期，請重新翻譯並指定原文語言。");
        review(); render(); return;
      }
      $("phase").textContent = ({queued:"等待前一份文件…",layout:"正在使用 Word 固定版面…",reading:"正在分析文件版面…",translating:"正在本機翻譯…"})[state.status];
      document.querySelector("progress").value = state.progress;
      $("percent").textContent = state.progress + "%";
      await sleep(420);
    }
  } catch(e) {
    if(run!==version) return;
    reset(); notify(e.message);
  }
}
function watchPdfExport(id, signal) {
  const progress = new AbortController();
  const labels = {
    start: "正在準備 PDF", page: "正在排版", redact: "正在替換原文",
    retry: "改用相容排版", save: "正在儲存 PDF"
  };
  async function poll() {
    try {
      const response = await api("export-status?id="+id, {signal:progress.signal});
      const {stage, page, total} = await response.json();
      if (progress.signal.aborted || !Object.hasOwn(labels, stage)) return;
      const current = page > 0 && total >= page ? "　第 "+page+" / "+total+" 頁" : "";
      $("outputStatus").textContent = labels[stage]+current+"…";
    } catch {
      // A missing or slow progress endpoint must never block the actual export.
    } finally {
      if (!progress.signal.aborted) timer = setTimeout(poll, 1000);
    }
  }
  let timer = setTimeout(poll, 1000);
  function stop() {
    clearTimeout(timer);
    progress.abort();
    signal.removeEventListener("abort", stop);
  }
  signal.addEventListener("abort", stop, {once:true});
  return stop;
}

function pdfNotice(fallback, extra) {
  const pages = (fallback || "").split(",").map(Number).filter(n => Number.isSafeInteger(n) && n > 0);
  const messages = [];
  if (pages.length) messages.push("第 "+[...new Set(pages)].join("、")+" 頁改用相容排版，請特別檢查這些頁面的圖片與文字。");
  if (extra) messages.push("部分譯文超出原文字框，已在文件末尾增加 "+extra+" 頁延伸譯文，請查看編號。");
  if (messages.length) notify(messages.join(" "));
}

async function previewPage(index, signal) {
  const res=await api("page?id="+job+"&index="+index, {method:"POST",signal});
  const blob=await res.blob();
  signal.throwIfAborted();
  if (previewURL) URL.revokeObjectURL(previewURL);
  previewURL=URL.createObjectURL(blob);
  $("proof").src=previewURL;
  pdfIndex=index;
  pageCount=Number(res.headers.get("X-Pages"));
  previewExtra=Number(res.headers.get("X-Extra"));
  pdfNotice(previewFallback, previewExtra);
  $("position").textContent=(index+1)+" / "+pageCount;
  $("pageImage").scrollTo(0,0);
}

async function runOutput(message, task) {
  if(exporting || !result) return;
  const controller = new AbortController();
  outputRequest = controller;
  const timer = setTimeout(() => controller.abort(new Error(
    "匯出未在 3 分鐘內回應。譯文和修改已保留，請稍後重試。"
  )), outputTimeout);
  notify();
  exporting = true;
  $("outputStatus").textContent = message;
  $("pairs").inert = true;
  controls();
  try {
    await task(controller.signal);
  } catch (error) {
    notify(controller.signal.aborted ? controller.signal.reason.message : error.message);
  } finally {
    clearTimeout(timer);
    outputRequest = null;
    exporting = false;
    $("pairs").inert = false;
    controls();
  }
}

function turnPage(index) {
  return runOutput("正在讀取預覽頁面…", signal => previewPage(index, signal));
}

function save(preview=false) {
  return runOutput(preview ? "正在準備版面預覽…" : "正在產生檔案…", async signal => {
    if (preview) clearPreview();
    const format = output();
    const stop = result.ext==="pdf" && format==="pdf" ? watchPdfExport(job, signal) : null;
    let res;
    try {
      res = await api("export?id="+job,{
        method:"POST", body:JSON.stringify({format,bilingual:both(),edits,preview}), signal
      });
    } finally {
      stop?.();
    }
    const fallback = res.headers.get("X-Fallback-Pages");
    if(preview){
      previewFallback = fallback;
      $("outputStatus").textContent = "正在讀取預覽頁面…";
      await previewPage(0, signal);
      previewing=true;
      show("viewer",true); show("pairs",false);
      document.querySelector("#result > .pager").hidden=true;
      $("review").classList.remove("active"); $("preview").classList.add("active");
    } else {
      const blob = await res.blob();
      signal.throwIfAborted();
      const url=URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href=url;
      link.download=(textMode?"LayoutLingo":file.name.replace(/\.[^.]+$/,""))+"_"+result.target+(both()?"_雙語對照":"_僅譯文")+"."+output();
      document.body.append(link); link.click(); link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),60000);
      if (format==="pdf") pdfNotice(fallback, previewing ? previewExtra : 0);
    }
  });
}
$("docsTab").onclick=()=>switchTo(false);
$("textTab").onclick=()=>switchTo(true);
$("choose").onclick=()=>$("picker").click();
$("picker").onchange=e=>{ selectFile(e.target.files[0]); e.target.value=""; };
$("choose").ondragover=e=>{ e.preventDefault(); $("choose").classList.add("dragging"); };
$("choose").ondragleave=()=>$("choose").classList.remove("dragging");
$("choose").ondrop=e=>{
  e.preventDefault(); $("choose").classList.remove("dragging");
  if(e.dataTransfer.files.length!==1) return notify("請一次選擇一份文件。");
  selectFile(e.dataTransfer.files[0]);
};
$("sample").onclick=async()=>{
  try {
    const res=await fetch("/sample.pdf");
    if(!res.ok) throw new Error();
    if(!textMode && !result && !working){
      $("source").value="en"; $("target").value="zh-TW";
      selectFile(new File([await res.blob()],"Solar energy report.pdf",{type:"application/pdf"}));
    }
  } catch {notify("目前無法開啟範例文件。");}
};
$("remove").onclick=()=>{file=null; formats(); reset();};
$("original").oninput=()=>{ $("count").textContent=$("original").value.length.toLocaleString()+" / 20,000"; controls(); };
$("original").onkeydown=e=>{if(e.ctrlKey && e.key==="Enter" && !$("action").disabled) start();};
$("clearText").onclick=()=>{$("original").value=""; $("original").oninput(); $("original").focus();};
$("source").onchange=$("target").onchange=controls;
$("flip").onclick=()=>{
  const from=$("source").value, to=$("target").value;
  $("source").value=to; $("target").value=from==="auto" ? (to==="en"?"zh-TW":"en") : from;
  controls();
};
$("action").onclick=()=>result?save():start();
$("stopOutput").onclick=()=>outputRequest?.abort(new Error("已停止等待，譯文和修改已保留。"));
$("cancel").onclick=reset;
$("again").onclick=()=>{
  if(Object.keys(edits).length && !confirm("重新翻譯會清除手動修改的內容。確定繼續？"))return;
  reset();
};
$("preview").onclick=()=>save(true);
$("before").onclick=()=>turnPage(pdfIndex-1);
$("after").onclick=()=>turnPage(pdfIndex+1);
$("proof").onclick=$("zoom").onclick=()=>{
  const big=$("proof").classList.toggle("enlarged");
  $("zoom").textContent=big?"縮小":"放大";
  touch();
};
$("pairs").addEventListener("scroll",touch);
$("pageImage").addEventListener("scroll",touch);
$("review").onclick=()=>{clearPreview(); controls();};
$("prev").onclick=()=>{page--;review();};
$("next").onclick=()=>{page++;review();};
$("copyBtn").onclick=async()=>{
  try {
    await navigator.clipboard.writeText(result.translations.map((t,i)=>edits[i]??t).join("\n"));
    const old=$("copyBtn").innerHTML;
    $("copyBtn").textContent="已複製"; setTimeout(()=>{ $("copyBtn").innerHTML=old; },1300);
  } catch {notify("瀏覽器未允許複製，請手動選取文字。");}
};
$("format").onchange=()=>{clearPreview(); controls();};
document.querySelectorAll("input[name=mode]").forEach(input=>input.onchange=()=>{controls(); if(previewing) save(true);});
for (const id of ["guide","health","helpBtn"]) $(id).onclick=()=>$("help").showModal();
$("closeHelp").onclick=()=>$("help").close();
window.addEventListener("pagehide",e=>{if(!e.persisted)dropJob(job);});
formats();reset();health();
