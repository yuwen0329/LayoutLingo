"""LayoutLingo desktop service. Bind exclusively to loopback."""
from __future__ import annotations
import json
import mimetypes
import secrets
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from concurrent.futures import ThreadPoolExecutor
import re
import os

from engine import translate, LANGUAGES, route
from domain_profiles import CATALOG, DOMAINS
from formats import Document, EXTENSIONS
from pdf_formats import preview_page
from pdf_worker import render_isolated
from install_models import PAIRS, installed

ROOT = Path(__file__).resolve().parent
PORT = 17862
HOST = f"127.0.0.1:{PORT}"
URL = "http://" + HOST
STATIC = {"/":"index.html", "/app.js":"app.js", "/style.css":"style.css", "/mark.svg":"mark.svg",
          "/sample.pdf":"sample.pdf", "/favicon.ico":"mark.svg", "/upload.svg":"upload.svg"}
MIME = {"pdf":"application/pdf","docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pptx":"application/vnd.openxmlformats-officedocument.presentationml.presentation"}
LOCK = threading.RLock()
QUEUE = ThreadPoolExecutor(max_workers=1, thread_name_prefix="documents")
QUICK = threading.BoundedSemaphore(2)
JOBS = {}


@dataclass(frozen=True)
class PdfPreview:
    bilingual: bool
    edits: dict[str, str]
    data: bytes
    fallback: tuple[int, ...] = ()


@dataclass
class Job:
    status: str = "queued"
    progress: int = 0
    error: str = ""
    source: str = ""
    target: str = ""
    document: Document | None = None
    preview: PdfPreview | None = None
    output_lock: threading.Lock = field(default_factory=threading.Lock)
    output_status: dict = field(default_factory=lambda: {"stage":"idle"})
    translations: list = field(default_factory=list)
    details: dict = field(default_factory=dict)
    cancelled: threading.Event = field(default_factory=threading.Event)
    touched: float = field(default_factory=time.monotonic)

    def report(self, part):
        if self.cancelled.is_set():
            raise InterruptedError
        self.progress = 5 + int(part * 94)

    def run(self, ext, data, source, target, fixed, domain="auto"):
        try:
            if self.cancelled.is_set():
                return
            self.status = "layout" if fixed else "reading"
            doc = Document.read(ext, data, fixed)
            if len(doc.originals) > 30000 or sum(map(len, doc.originals)) > 1200000:
                raise ValueError("超過 30,000 段或 120 萬字，請分割文件再翻譯。")
            self.status = "translating"
            self.source, self.translations = translate(doc.originals, source, target, self.report,
                                                       domain=domain, details=self.details)
            self.target, self.document = target, doc
            self.progress, self.status = 100, "done"
        except InterruptedError:
            self.status = "cancelled"
        except Exception as e:
            self.error = str(e) if isinstance(e, ValueError) else "本機翻譯失敗，請確認檔案可以正常開啟，且語言包完整。"
            if os.environ.get("LL_DEBUG"):
                import traceback
                traceback.print_exc()
            self.status = "error"
        finally:
            self.touched = time.monotonic()

    def info(self):
        out = {"status":self.status, "progress":self.progress, "error":self.error}
        if self.status == "done":
            out.update(originals=self.document.originals, translations=self.translations, ext=self.document.ext,
                       source=self.source, target=self.target, pivot=len(route(self.source, self.target)) == 2,
                       domain=self.details.get("domain", "general"),
                       evidence=self.details.get("evidence", []), fields=self.details.get("fields", []))
        return out

    def report_output(self, stage, page, total, fallback):
        self.output_status = {"stage":stage, "page":page, "total":total, "fallback":fallback}

    def export(self, fmt, edits, bilingual, is_preview, *, headers=None):
        if not self.output_lock.acquire(blocking=False):
            raise ValueError("這份文件的匯出仍在處理中，請稍後再試。")
        try:
            if fmt == "original":
                fmt = self.document.ext
            cached = self.preview
            if fmt == "pdf" and cached and cached.bilingual == bilingual and cached.edits == edits:
                if headers is not None:
                    headers["X-Fallback-Pages"] = ",".join(map(str, cached.fallback))
                return cached.data
            lines = self.translations.copy()
            for key, value in edits.items():
                if (not key.isascii() or not key.isdigit() or len(key) > 5 or int(key) >= len(lines)
                        or not isinstance(value, str) or not value.strip() or len(value) > 80000):
                    raise ValueError("請確認每段都有譯文，且段落長度低於 8 萬字。")
                if self.document.ext in ("srt", "vtt") and ("\n" in value or "\r" in value):
                    raise ValueError("字幕修改請勿插入換行。")
                lines[int(key)] = value
            fallback = ()
            if fmt == self.document.ext == "pdf":
                data, fallback = render_isolated(self.document.data, lines, bilingual,
                                                 self.report_output, self.cancelled)
            else:
                data = self.document.export(lines, bilingual, fmt)
            if fmt == "pdf":
                if headers is not None:
                    headers["X-Fallback-Pages"] = ",".join(map(str, fallback))
                if is_preview or self.document.ext == "pdf":
                    self.preview = PdfPreview(bilingual, edits.copy(), data, fallback)
            return data
        finally:
            self.report_output("idle", 0, 0, [])
            self.touched = time.monotonic()
            self.output_lock.release()


def cleanup():
    now = time.monotonic()
    with LOCK:
        for key, job in list(JOBS.items()):
            if now - job.touched > 3600 and job.status in ("done", "error", "cancelled"):
                JOBS.pop(key)


def lookup(key):
    with LOCK:
        job = JOBS.get(key)
        if not job:
            raise ValueError("工作不存在或已逾時，請重新選取檔案。")
        job.touched = time.monotonic()
        return job


class Handler(BaseHTTPRequestHandler):
    server_version = "LayoutLingo"

    def log_message(self, *args):
        pass

    def send(self, data, kind="application/json; charset=utf-8", status=200, headers=None):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        for header, value in (headers or {}).items():
            self.send_header(header, str(value))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def body(self, limit):
        size = int(self.headers.get("Content-Length", "-1"))
        if size <= 0 or size > limit:
            raise ValueError("內容空白或超過檔案大小限制。")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("未收到完整檔案，請再試一次。")
        return data

    def json_body(self, limit):
        obj = json.loads(self.body(limit))
        if not isinstance(obj, dict):
            raise ValueError("請求格式錯誤。")
        return obj

    def execute(self):
        url = urlsplit(self.path)
        path = url.path
        params = {k:v[0] for k,v in parse_qs(url.query).items()}
        origin = self.headers.get("Origin")
        client = self.headers.get("X-Lumi-Client")
        ext_call = path == "/api/quick" and client == "extension" and (
            not origin or re.fullmatch(r"chrome-extension://[a-p]{32}", origin))
        if self.headers.get("Host") != HOST or (not ext_call and origin and origin != URL):
            return self.send({"error":"拒絕非本機請求。"}, status=403)
        if self.command == "GET" and path in STATIC:
            file = ROOT / "web" / STATIC[path]
            if file.is_file():
                return self.send(file.read_bytes(), mimetypes.guess_type(file)[0] or "application/octet-stream")
        if self.command == "GET" and path == "/api/health":
            return self.send({"app":"LayoutLingo", "languages":LANGUAGES,
                              "domains":CATALOG.labels, "domainErrors":CATALOG.errors,
                              "ready":sum(installed(p) for p in PAIRS),
                              "total":len(PAIRS)})
        if not ext_call and client != "ui":
            return self.send({"error":"請從本機程式操作。"}, status=403)
        if self.command == "GET" and path == "/api/status":
            return self.send(lookup(params.get("id")).info())
        if self.command == "GET" and path == "/api/export-status":
            return self.send(lookup(params.get("id")).output_status)
        if self.command != "POST":
            return self.send({"error":"找不到此操作。"}, status=404)
        if path == "/api/quick":
            obj = self.json_body(180000)
            texts = obj.get("texts")
            if (not isinstance(texts, list) or not 0 < len(texts) <= 16 or not all(isinstance(s,str) for s in texts)
                    or sum(map(len, texts)) > 20000):
                raise ValueError("請每次傳入 1 至 16 段文字，合計至多 20,000 字。")
            with QUICK:
                source, result = translate(texts, obj.get("source"), obj.get("target"))
            return self.send({"source":source,"translations":result})
        if path == "/api/start":
            ext = params.get("ext")
            domain = params.get("domain", "auto")
            if domain not in DOMAINS:
                raise ValueError("請選擇支援的專業領域。")
            if ext not in EXTENSIONS:
                raise ValueError("不支援此格式，請另存為 PDF 或支援的文件格式。")
            data = self.body((100 if ext == "pdf" else 50) << 20)
            key, job = secrets.token_urlsafe(24), Job()
            cleanup()
            with LOCK:
                if len(JOBS) >= 8:
                    raise ValueError("目前開啟的工作太多，請先清除其他工作。")
                JOBS[key] = job
            QUEUE.submit(job.run, ext, data, params.get("source"), params.get("target"),
                         params.get("fixed") == "1", domain)
            return self.send({"id":key})
        if path == "/api/clear":
            with LOCK:
                job = JOBS.pop(params.get("id"), None)
                if job:
                    job.cancelled.set()
            return self.send({"ok":True})
        if path == "/api/touch":
            lookup(params.get("id"))
            return self.send({"ok":True})
        if path == "/api/page":
            job = lookup(params.get("id"))
            preview = job.preview
            if not preview:
                raise ValueError("請重新產生版面預覽。")
            png, pages, extra = preview_page(preview.data, int(params.get("index", 0)),
                                             job.document.data if job.document.ext == "pdf" else None)
            return self.send(png, "image/png", headers={"X-Pages":pages, "X-Extra":extra})
        if path == "/api/export":
            job = lookup(params.get("id"))
            if job.status != "done":
                raise ValueError("請先完成翻譯。")
            obj = self.json_body(18 << 20)
            fmt, edits = obj.get("format", job.document.ext), obj.get("edits", {})
            if not isinstance(fmt, str) or not isinstance(edits, dict):
                raise ValueError("修改內容格式不正確。")
            is_preview = fmt == "pdf" and obj.get("preview") is True
            headers = {}
            result = job.export(fmt, edits, obj.get("bilingual") is True, is_preview, headers=headers)
            if is_preview:
                return self.send({"ok":True}, headers=headers)
            return self.send(result, MIME.get(fmt, "application/octet-stream"), headers=headers)
        return self.send({"error":"找不到此操作。"}, status=404)

    def handle_request(self):
        try:
            self.execute()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except ValueError as exc:
            self.send({"error":str(exc)}, status=400)
        except Exception:
            if os.environ.get("LL_DEBUG"):
                import traceback
                traceback.print_exc()
            self.send({"error":"無法處理檔案。請確認檔案完整或改用其他格式。"}, status=500)

    do_GET = do_POST = handle_request


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def service_actions(self):
        cleanup()


def main():
    auto = "--no-browser" not in sys.argv
    try:
        server = LocalServer(("127.0.0.1", PORT), Handler)
    except OSError:
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
        conn.request("GET", "/api/health")
        if json.loads(conn.getresponse().read()).get("app") == "LayoutLingo" and auto:
            webbrowser.open(URL)
            return
        raise
    print(f"LayoutLingo   {URL}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
    if auto:
        threading.Timer(.4, webbrowser.open, args=[URL]).start()
    try:
        with server:
            server.serve_forever(poll_interval=1)
    except KeyboardInterrupt:
        pass
    finally:
        with LOCK:
            for job in JOBS.values():
                job.cancelled.set()
        QUEUE.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    main()
