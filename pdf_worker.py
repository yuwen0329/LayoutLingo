"""Run native PDF rewriting outside the HTTP service, entirely in memory."""
from __future__ import annotations

import json
import multiprocessing
import time


_REDACT_SECONDS = 8
_EXPORT_SECONDS = 150  # Leave time for the browser's three-minute timeout.
_FAILED = "PDF 排版失敗，譯文和修改已保留。請重試或先複製譯文。"


def _render(pipe, data, lines, bilingual, fallback):
    from pdf_formats import render_pdf

    def report(stage, page, total):
        pipe.send_bytes(json.dumps([stage, page, total]).encode())

    with pipe:
        try:
            result = render_pdf(data, lines, bilingual, fallback_pages=fallback, progress=report)
        except ValueError as exc:
            pipe.send_bytes(json.dumps(["error", str(exc), 0]).encode())
        else:
            pipe.send_bytes(result)


def render_isolated(data, lines, bilingual, progress, cancelled):
    """Retry slow redactions from the untouched source, never a partially edited PDF."""
    ctx = multiprocessing.get_context("spawn")
    deadline = time.monotonic() + _EXPORT_SECONDS
    fallback = set()
    stage, page, total = "start", 0, 0
    redact_deadline = None
    while True:
        if cancelled.is_set():
            raise ValueError("已停止 PDF 匯出。")
        progress(stage, page, total, sorted(fallback))
        reader, writer = ctx.Pipe(duplex=False)
        worker = ctx.Process(target=_render, args=(writer, data, lines, bilingual, fallback),
                             daemon=True)
        with reader, writer:
            worker.start()
            writer.close()
            try:
                while True:
                    if cancelled.is_set():
                        raise ValueError("已停止 PDF 匯出。")
                    if time.monotonic() >= deadline:
                        raise ValueError("PDF 排版逾時，譯文和修改已保留。請先複製譯文，或分段匯出。")
                    if not reader.poll(.2):
                        if redact_deadline is not None and time.monotonic() >= redact_deadline:
                            fallback.add(page)
                            stage = "retry"
                            redact_deadline = None
                            break
                        continue
                    message = reader.recv_bytes()
                    if message.startswith(b"%PDF-"):
                        worker.join(.2)
                        return message, tuple(sorted(fallback))
                    stage, value, total = json.loads(message)
                    if stage == "error":
                        raise ValueError(value)
                    page = value
                    redact_deadline = time.monotonic() + _REDACT_SECONDS if stage == "redact" else None
                    if stage == "retry":
                        fallback.add(page)
                    progress(stage, page, total, sorted(fallback))
            except (EOFError, OSError) as exc:
                raise ValueError(_FAILED) from exc
            finally:
                if worker.is_alive():
                    worker.terminate()
                worker.join()
                worker.close()
