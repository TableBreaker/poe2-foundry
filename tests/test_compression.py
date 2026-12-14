"""压缩协商测试：gzip 只在该用的时候用，且解压后的内容必须与不压缩时一致。

这几条是关键：协商写错会导致浏览器拿到乱码、Content-Length 与实际字节数不符
会让请求直接挂断，而这两类问题在本地开发时几乎看不出来。
"""
from __future__ import annotations

import gzip
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.server_harness import HttpServerTestCase  # noqa: E402


class AcceptEncodingParsingTests(unittest.TestCase):
    """Accept-Encoding 解析（含 q=0 明确拒绝、通配符、大小写）。"""

    @classmethod
    def setUpClass(cls):
        import web_ui

        cls.accepts = staticmethod(web_ui._accepts_gzip)

    def test_parsing(self):
        cases = {
            "": False,
            "identity": False,
            "gzip": True,
            "GZIP": True,
            "deflate, gzip": True,
            "gzip;q=0.5": True,
            "gzip; q=0.5": True,
            "gzip;q=0": False,
            "gzip;q=0.0": False,
            "deflate, gzip;q=0": False,
            "*": True,
            "*;q=0": False,
            "br, deflate": False,
            "gzip, deflate": True,
            "gzip;q=abc": False,
        }
        for header, expected in cases.items():
            with self.subTest(header=header):
                self.assertIs(self.accepts(header), expected)

    def test_parsing_rejects_noisy_header(self):
        self.assertTrue(self.accepts("deflate, br, gzip;q=0.001"))
        self.assertFalse(self.accepts("gzip;q=0, *;q=0"))


class CompressionTests(HttpServerTestCase):
    GZIP = {"Accept-Encoding": "gzip"}

    # ------------------------------------------------------------------
    # 大响应：协商成功时压缩
    # ------------------------------------------------------------------
    def test_large_json_is_gzipped(self):
        status, headers, body = self.request("/api/passive_graph", headers=self.GZIP)
        self.assertEqual(status, 200)
        self.assertEqual((headers.get("Content-Encoding") or "").lower(), "gzip")
        self.assertEqual(int(headers["Content-Length"]), len(body), "Content-Length 与实际字节数不符")

        payload = json.loads(self.decode(headers, body).decode("utf-8"))
        self.assertGreater(len(payload["nodes"]), 4000, "解压后数据不完整")

    def test_compression_actually_saves_bytes(self):
        _, _, gz_body = self.request("/api/passive_graph", headers=self.GZIP)
        _, _, raw_body = self.request("/api/passive_graph", headers={"Accept-Encoding": "identity"})
        self.assertLess(len(gz_body), len(raw_body) * 0.5, "天赋图压缩率异常")

    def test_decompressed_content_matches_uncompressed(self):
        _, gz_headers, gz_body = self.request("/api/hover_data?scope=all", headers=self.GZIP)
        _, raw_headers, raw_body = self.request(
            "/api/hover_data?scope=all", headers={"Accept-Encoding": "identity"}
        )
        self.assertEqual((gz_headers.get("Content-Encoding") or "").lower(), "gzip")
        self.assertIsNone(raw_headers.get("Content-Encoding"))
        self.assertEqual(self.decode(gz_headers, gz_body), raw_body, "压缩前后内容不一致")

    # ------------------------------------------------------------------
    # 未协商 / 明确拒绝时保持明文
    # ------------------------------------------------------------------
    def test_plain_when_client_does_not_ask(self):
        status, headers, body = self.request("/api/passive_graph")
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Content-Encoding"))
        payload = json.loads(body.decode("utf-8"))
        self.assertIn("nodes", payload)

    def test_plain_when_client_refuses_with_q0(self):
        status, headers, body = self.request(
            "/api/passive_graph", headers={"Accept-Encoding": "gzip;q=0"}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Content-Encoding"), "q=0 表示明确拒绝压缩")
        self.assertIn("nodes", json.loads(body.decode("utf-8")))

    def test_plain_for_unsupported_encodings(self):
        status, headers, body = self.request(
            "/api/passive_graph", headers={"Accept-Encoding": "br, zstd"}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Content-Encoding"))
        self.assertIn("nodes", json.loads(body.decode("utf-8")))

    # ------------------------------------------------------------------
    # 小响应不值得压
    # ------------------------------------------------------------------
    def test_small_payload_is_not_compressed(self):
        status, headers, body = self.request("/api/hover_data?scope=unknown", headers=self.GZIP)
        self.assertEqual(status, 200)
        self.assertLess(len(body), self.web_ui.COMPRESS_MIN_BYTES)
        self.assertIsNone(headers.get("Content-Encoding"), "小载荷不应压缩")
        self.assertEqual(json.loads(body.decode("utf-8")), {})

    # ------------------------------------------------------------------
    # 首页 HTML
    # ------------------------------------------------------------------
    def test_html_is_gzipped(self):
        status, headers, body = self.request("/", headers=self.GZIP)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertEqual((headers.get("Content-Encoding") or "").lower(), "gzip")
        decoded = self.decode(headers, body)
        self.assertIn(b"<!DOCTYPE html>", decoded)
        self.assertGreater(len(decoded), 10000)

    def test_html_plain_without_negotiation(self):
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Content-Encoding"))
        self.assertIn(b"<!DOCTYPE html>", body)

    # ------------------------------------------------------------------
    # 缓存正确性
    # ------------------------------------------------------------------
    def test_vary_header_declared(self):
        for path in ("/", "/api/passive_graph", "/api/hover_data?scope=unknown"):
            with self.subTest(path=path):
                _, headers, _ = self.request(path, headers=self.GZIP)
                self.assertEqual(
                    (headers.get("Vary") or "").lower(), "accept-encoding",
                    f"{path} 缺少 Vary，压缩/未压缩两种表示可能被缓存串味",
                )

    def test_error_responses_stay_readable(self):
        status, headers, body = self.request("/api/unique/not_a_real_unique", headers=self.GZIP)
        self.assertEqual(status, 404)
        payload = json.loads(self.decode(headers, body).decode("utf-8"))
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main()
