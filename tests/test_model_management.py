"""Isolated model lifecycle. No real weights or network."""
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from organizer.ai import download, management

ROOT=Path(__file__).resolve().parents[1]


def response(request,timeout):
    data=io.BytesIO(b"abc")
    data.geturl=lambda:request.full_url
    return data


def fixtures(stack):
    base=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=ROOT)))
    stack.enter_context(patch.object(download,"ROOT",base))
    def entries(key):
        folder=management.CATALOG[key][1]
        return [(base/folder/"model.safetensors",3,hashlib.sha256(b"abc").hexdigest())]
    stack.enter_context(patch.object(management,"files",side_effect=entries))
    opener=stack.enter_context(patch("urllib.request.build_opener")).return_value
    opener.open.side_effect=response
    return base,opener


class ModelTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        self.base,self.opener=fixtures(self.enterContext(ExitStack()))
        self.manager=management.Manager()

    def action(self,key,action):
        self.manager.start(dict(key=key,action=action,source="modelscope",confirm=management.CATALOG[key][0]))
        self.assertTrue(self.manager.lock.acquire(timeout=10))
        self.manager.lock.release()

    def test_round_trip(self):
        for key in management.CATALOG:
            self.action(key,"download")
            self.assertIn("modelscope.cn/models/",self.opener.open.call_args.args[0].full_url)
        marker=self.base/"Qwen"/"keep.txt"
        marker.write_bytes(b"keep")
        self.action("qwen","delete")
        self.assertEqual([m["complete"] for m in management.inventory()],[True,False,True])
        self.assertEqual(marker.read_bytes(),b"keep")
        self.action("qwen","download")
        self.assertTrue(all(m["complete"] for m in management.inventory()))

    def test_reject_invalid(self):
        for data in (dict(key="../",action="delete"),dict(key="qwen",action="delete"),
                     dict(key="qwen",action="download",source="untrusted")):
            with self.assertRaises(ValueError):
                self.manager.start(data)

    def test_failed_check(self):
        def corrupt(request,timeout):
            stream=response(request,timeout)
            stream.write(b"bad")
            stream.seek(0)
            return stream
        self.opener.open.side_effect=corrupt
        self.action("qwen4","download")
        self.assertFalse(management.inventory()[2]["present"])
        self.assertIn("失败",self.manager.status["message"])

    def test_cancel_and_retry(self):
        def cancel(request,timeout):
            self.manager.cancel.set()
            return response(request,timeout)
        self.opener.open.side_effect=cancel
        self.action("qwen","download")
        self.assertIn("已停止",self.manager.status["message"])
        self.assertFalse(management.inventory()[1]["present"])
        self.opener.open.side_effect=response
        self.action("qwen","download")
        self.assertTrue(management.inventory()[1]["complete"])
