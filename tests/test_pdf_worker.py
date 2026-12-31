"""Use real spawned workers, including a stalled native redaction."""
import json
import threading
import time
import unittest
from unittest.mock import patch

import pymupdf as pdf

import app
import pdf_worker
from formats import Document


def _stall_second_page(pipe, data, lines, bilingual, fallback):
    if 2 not in fallback:
        pipe.send_bytes(json.dumps(["redact", 2, 2]).encode())
        time.sleep(30)
        return
    pdf_worker._render(pipe, data, lines, bilingual, fallback)


def _exit_early(pipe, *args):
    pipe.close()


def _job():
    with pdf.open() as doc:
        for title in ("First page", "Second page"):
            doc.new_page().insert_text((40, 70), title)
        document = Document.read("pdf", doc.tobytes())
    return app.Job(document=document, translations=["首頁", "次頁"], status="done")


class WorkerTests(unittest.TestCase):
    def test_slow_page_is_retried_and_cached_with_edits_and_page_numbers(self):
        job = _job()
        headers = {}
        edits = {"1": "校訂"}
        with patch.object(pdf_worker, "_render", _stall_second_page), \
                patch.object(pdf_worker, "_REDACT_SECONDS", .1), \
                patch.object(job, "report_output", wraps=job.report_output) as report:
            result = job.export("pdf", edits, False, True, headers=headers)
        self.assertEqual(headers["X-Fallback-Pages"], "2")
        report.assert_any_call("retry", 2, 2, [2])
        self.assertEqual(job.output_status["stage"], "idle")
        with pdf.open(stream=result) as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn("首頁", doc[0].get_text())
            self.assertIn("校訂", doc[1].get_text())
            self.assertNotIn("Second", doc[1].get_text())
        with patch.object(app, "render_isolated", side_effect=AssertionError):
            headers.clear()
            self.assertIs(job.export("pdf", edits, False, False, headers=headers), result)
            self.assertEqual(headers["X-Fallback-Pages"], "2")

    def test_timeout_and_failed_worker_release_export_lock(self):
        job = _job()
        with patch.object(pdf_worker, "_render", _stall_second_page), \
                patch.object(pdf_worker, "_EXPORT_SECONDS", .1):
            with self.assertRaisesRegex(ValueError, "逾時"):
                job.export("pdf", {}, True, False)
        with patch.object(pdf_worker, "_render", _exit_early):
            with self.assertRaisesRegex(ValueError, "排版失敗"):
                job.export("pdf", {}, True, False)
        self.assertFalse(job.output_lock.locked())
        self.assertEqual(job.output_status["stage"], "idle")
        self.assertIsNone(job.preview)
        self.assertTrue(job.export("pdf", {}, True, False).startswith(b"%PDF"))

    def test_clearing_job_interrupts_stuck_worker(self):
        cancelled = threading.Event()

        def progress(stage, page, total, fallback):
            if stage == "redact":
                cancelled.set()

        with patch.object(pdf_worker, "_render", _stall_second_page):
            with self.assertRaisesRegex(ValueError, "已停止"):
                pdf_worker.render_isolated(b"", [], False, progress, cancelled)
