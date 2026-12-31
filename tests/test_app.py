"""Offline integration checks for translation, exports, and the loopback boundary."""
import http.client
import json
import threading
import unittest
from unittest.mock import patch
import app
import engine
import install_models
from formats import Document


class FormatTests(unittest.TestCase):
    def test_subtitle_markup_and_timing(self):
        for ext, header, separator in [("vtt", "WEBVTT\r\n\r\n", "."), ("srt", "", ",")]:
            stamp = "00:00:02,000 --> 00:00:03,500".replace(",", separator)
            sample = header + "1\r\n" + stamp + "\r\n<i>Good night.</i>\r\n\r\n"
            doc = Document.read(ext, sample.encode())
            self.assertEqual(doc.originals, ["Good night."])
            self.assertEqual(doc.export(["晚安。"], False).decode(), sample.replace("Good night.", "晚安。"))
            both = doc.export(["晚安。"], True).decode()
            self.assertIn("<i>Good night.</i>\r\n<i>晚安。</i>", both)
            self.assertEqual(both.count(stamp), 1)

    def test_text_whitespace(self):
        doc = Document.read("txt", b"Morning\r\n\r\nNight")
        self.assertEqual(doc.export(["早上", "夜晚"],False).decode(), "早上\r\n\r\n夜晚")
        self.assertEqual(doc.export(["早上", "夜晚"],True).decode(), "Morning\r\n早上\r\n\r\nNight\n夜晚")

    def test_routes_and_conversion(self):
        self.assertEqual(engine.route("ja","zh-TW"),["ja_en","en_zh"])
        self.assertEqual(engine.route("zh-TW","zh-CN"),[])
        self.assertEqual(engine.translate(["圖書館"],"zh-TW","zh-CN")[1],["图书馆"])
        self.assertEqual(engine.translate(["  QUANTITY ","https://example.com","123.45"],"en","zh-TW")[1],
                         ["  數量 ","https://example.com","123.45"])
        self.assertEqual("".join(engine._chunks("A"*900)), "A"*900)

    def test_preview_download_reuses_only_matching_pdf(self):
        document = Document.read("txt", b"Annual report")
        job = app.Job(document=document, translations=["年度報告"], status="done")
        with patch.object(document, "export", wraps=document.export) as render:
            preview = job.export("pdf", {"0": "年度報告"}, True, True)
            self.assertIs(job.export("pdf", {"0": "年度報告"}, True, False), preview)
            self.assertEqual(render.call_count, 1)
            self.assertNotEqual(job.export("pdf", {"0": "年度報告"}, False, False), preview)
            self.assertNotEqual(job.export("pdf", {"0": "修訂報告"}, True, False), preview)
            self.assertEqual(render.call_count, 3)

    @unittest.skipUnless(install_models.complete(), "Install language packs to run inference tests")
    def test_actual_model_offline(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network connection")):
            lang, translated = engine.translate(["This is my first book.", "Annual report"], "auto", "zh-TW")
            self.assertEqual(lang, "en")
            self.assertIn("書", translated[0])
            self.assertEqual(translated[1], "年度報告")
            self.assertIn("book", engine.translate(["這是我的第一本書。"],"auto","en")[1][0].lower())


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.server = app.LocalServer(("127.0.0.1",0),app.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval":.05})
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def quick(self, origin, host=app.HOST, client="extension"):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        data = json.dumps({"texts":["Quantity"], "source":"en", "target":"zh-TW"})
        connection.request("POST","/api/quick",data,headers={"Host":host,"Origin":origin,"X-Lumi-Client":client})
        response = connection.getresponse()
        body = json.loads(response.read())
        connection.close()
        return response.status, body

    def test_extension_only(self):
        self.assertEqual(self.quick("chrome-extension://"+"a"*32), (200, {"source":"en","translations":["數量"]}))
        self.assertEqual(self.quick("https://example.com")[0], 403)
        self.assertEqual(self.quick(app.URL, "example.com")[0],403)
        self.assertEqual(self.quick(app.URL, client="")[0],403)
