"""Unit and integration tests for media aspect_ratio normalization and prompt enforcement."""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock

from fastapi import HTTPException

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from config import Config
from db import Database
from main import app
from routers.v1_openai import (
    _build_media_prompt,
    _normalize_aspect_ratio,
    _normalize_image_output_format,
)


async def call_asgi(app_instance, method: str, path: str, headers: list[tuple[bytes, bytes]] | None = None, body: bytes = b""):
    status_code = None
    body_chunks = []
    req_sent = False

    async def receive():
        nonlocal req_sent
        if not req_sent:
            req_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(3600)

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method.upper(),
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": headers or [],
        "scheme": "http",
        "server": ("127.0.0.1", 18610),
        "client": ("127.0.0.1", 12345),
    }
    await app_instance(scope, receive, send)
    return status_code, b"".join(body_chunks)


def _build_multipart(fields: dict[str, str], files: list[tuple[str, str, str, bytes]]) -> tuple[bytes, str]:
    boundary = "----MuseAspectRatioTestBoundary7e9a"
    lines: list[bytes] = []
    for k, v in fields.items():
        lines.append(f"--{boundary}\r\n".encode("utf-8"))
        lines.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        lines.append(v.encode("utf-8") + b"\r\n")
    for field_name, filename, content_type, data in files:
        lines.append(f"--{boundary}\r\n".encode("utf-8"))
        lines.append(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8")
        )
        lines.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
        lines.append(data + b"\r\n")
    lines.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(lines), f"multipart/form-data; boundary={boundary}"


class TestNormalizeAspectRatio(unittest.TestCase):
    def test_dimensions_and_ratios(self):
        cases = [
            ("1080x1920", ("9:16", "vertical portrait")),
            ("1920x1080", ("16:9", "horizontal landscape")),
            ("1024x1792", ("9:16", "vertical portrait")),
            ("1792x1024", ("16:9", "horizontal landscape")),
            ("1024x1536", ("2:3", "vertical portrait")),
            ("1024x1024", ("1:1", "square")),
            ("1080×1920", ("9:16", "vertical portrait")),
            ("9:16", ("9:16", "vertical portrait")),
            ("16:9", ("16:9", "horizontal landscape")),
            ("portrait", ("9:16", "vertical portrait")),
            ("landscape", ("16:9", "horizontal landscape")),
            ("square", ("1:1", "square")),
            ("", ("16:9", "horizontal landscape")),
            (None, ("16:9", "horizontal landscape")),
            ("0x0", ("16:9", "horizontal landscape")),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(_normalize_aspect_ratio(raw), expected)


class TestBuildMediaPrompt(unittest.TestCase):
    def test_1080x1920_enforces_9_16_override(self):
        out = _build_media_prompt(
            "image",
            "Caveman poster, wide 16:9 poster framing",
            "1080x1920",
            has_refs=True,
        )
        self.assertTrue(out.startswith("Using the attached reference media, generate an image (9:16 vertical portrait):"))
        self.assertNotIn("(1080x1920)", out)
        self.assertIn("[Strict Output Format Requirement:", out)
        self.assertIn("9:16 (vertical portrait)", out)
        self.assertIn("overrides any conflicting framing, aspect ratio, or orientation", out)
        self.assertIn("PNG (.png)", out)

    def test_image_without_ratio_still_enforces_png(self):
        out = _build_media_prompt("image", "A cute cat", None)
        self.assertIn("[Strict Output Format Requirement:", out)
        self.assertIn("PNG (.png)", out)

    def test_video_does_not_include_png_requirement(self):
        out = _build_media_prompt("video", "A running dog", "16:9")
        self.assertNotIn("PNG", out)

    def test_supported_image_formats_are_injected_into_prompt(self):
        expected = {
            "png": "PNG (.png)",
            "jpeg": "JPEG (.jpg)",
            "webp": "WebP (.webp)",
        }
        for output_format, format_label in expected.items():
            with self.subTest(output_format=output_format):
                out = _build_media_prompt(
                    "image", "A cute cat", None, output_format=output_format
                )
                self.assertIn(format_label, out)

    def test_image_output_format_is_validated_case_insensitively(self):
        self.assertEqual(_normalize_image_output_format(" WebP "), "webp")
        with self.assertRaises(HTTPException) as context:
            _normalize_image_output_format("gif")
        self.assertEqual(context.exception.status_code, 400)


class TestMediaAspectRatioIntegration(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="muse_ar_test_")
        self.cfg = Config(data_dir=self.tmpdir, initial_api_key="m2a_test_key")
        os.makedirs(self.cfg.media_dir, exist_ok=True)
        self.db = Database(self.cfg)

        self.captured_prompts: list[str] = []
        self.generated_event = threading.Event()
        pool = MagicMock()

        def fake_generate_media(prompt, expect_kind="image", images=None, timeout=300.0, **kwargs):
            self.captured_prompts.append(prompt)
            self.generated_event.set()
            media_file = os.path.join(self.cfg.media_dir, "img_test.png")
            with open(media_file, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            return {
                "account_id": "acc_1",
                "session_id": "sess_1",
                "filename": "img_test.png",
                "file_path": media_file,
                "size_bytes": 24,
            }

        pool.generate_media.side_effect = fake_generate_media
        app.state.cfg = self.cfg
        app.state.db = self.db
        app.state.wss_pool = pool

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_images_edits_multipart_1080x1920_with_conflicting_prompt(self):
        body, content_type = _build_multipart(
            fields={
                "model": "muse-image",
                "prompt": "Minimalist 2D poster, wide 16:9 poster framing",
                "aspect_ratio": "1080x1920",
                "output_format": "webp",
            },
            files=[("image[]", "sheet.jpg", "image/jpeg", b"\xff\xd8\xff\xe0test")],
        )
        headers = [
            (b"authorization", b"Bearer m2a_test_key"),
            (b"content-type", content_type.encode("utf-8")),
        ]
        status, resp_raw = asyncio.run(call_asgi(app, "POST", "/v1/images/edits", headers=headers, body=body))
        self.assertEqual(status, 200)

        resp = json.loads(resp_raw.decode("utf-8"))
        self.assertEqual(resp["data"][0]["size"], "9:16")

        self.assertEqual(len(self.captured_prompts), 1)
        sent_prompt = self.captured_prompts[0]
        self.assertIn("9:16 vertical portrait", sent_prompt)
        self.assertIn("[Strict Output Format Requirement:", sent_prompt)
        self.assertIn("overrides any conflicting", sent_prompt)
        self.assertIn("WebP (.webp)", sent_prompt)

        tasks = self.db.list_tasks(task_type="image", limit=10)
        self.assertEqual(len(tasks), 1)
        task_detail = self.db.get_task(tasks[0]["id"])
        stored_req = json.loads(task_detail["input_request_json"])
        self.assertEqual(stored_req["aspect_ratio"], "1080x1920")
        self.assertEqual(stored_req["output_format"], "webp")

    def test_images_generations_size_1024x1792(self):
        body = json.dumps({
            "model": "muse-image",
            "prompt": "Vertical poster",
            "size": "1024x1792",
            "output_format": "jpeg",
        }).encode("utf-8")
        headers = [
            (b"authorization", b"Bearer m2a_test_key"),
            (b"content-type", b"application/json"),
        ]
        status, resp_raw = asyncio.run(call_asgi(app, "POST", "/v1/images/generations", headers=headers, body=body))
        self.assertEqual(status, 200)

        resp = json.loads(resp_raw.decode("utf-8"))
        self.assertEqual(resp["data"][0]["size"], "9:16")

        self.assertEqual(len(self.captured_prompts), 1)
        sent_prompt = self.captured_prompts[0]
        self.assertIn("9:16 vertical portrait", sent_prompt)
        self.assertIn("[Strict Output Format Requirement:", sent_prompt)
        self.assertIn("JPEG (.jpg)", sent_prompt)

        tasks = self.db.list_tasks(task_type="image", limit=10)
        task_detail = self.db.get_task(tasks[0]["id"])
        stored_req = json.loads(task_detail["input_request_json"])
        self.assertEqual(stored_req["output_format"], "jpeg")

    def test_images_generations_rejects_unsupported_output_format(self):
        body = json.dumps({"prompt": "A cat", "output_format": "gif"}).encode("utf-8")
        headers = [
            (b"authorization", f"Bearer {self.cfg.initial_api_key}".encode("utf-8")),
            (b"content-type", b"application/json"),
        ]
        status, _ = asyncio.run(
            call_asgi(app, "POST", "/v1/images/generations", headers=headers, body=body)
        )
        self.assertEqual(status, 400)
        self.assertEqual(self.captured_prompts, [])

    def test_image_tasks_inject_requested_format(self):
        body = json.dumps({
            "prompt": "A watercolor landscape",
            "output_format": "webp",
        }).encode("utf-8")
        headers = [
            (b"authorization", f"Bearer {self.cfg.initial_api_key}".encode("utf-8")),
            (b"content-type", b"application/json"),
        ]
        status, resp_raw = asyncio.run(
            call_asgi(app, "POST", "/v1/images/tasks", headers=headers, body=body)
        )
        self.assertEqual(status, 200)
        self.assertTrue(self.generated_event.wait(timeout=1))
        self.assertIn("WebP (.webp)", self.captured_prompts[0])

        task_id = json.loads(resp_raw.decode("utf-8"))["id"]
        task_detail = self.db.get_task(task_id)
        stored_req = json.loads(task_detail["input_request_json"])
        self.assertEqual(stored_req["output_format"], "webp")


if __name__ == "__main__":
    unittest.main()
