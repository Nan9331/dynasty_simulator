"""初始化 JSON 完整性校验与重试（防止截断半成品被静默接受）。"""
import unittest
from unittest import mock

from engine import turn_executor as te

PARTIAL = {"dynasty": {"dynasty_name": "楚", "era_name": "永昌"}}
COMPLETE = {
    "dynasty": {"dynasty_name": "楚", "era_name": "永昌"},
    "protagonist": {"name": "沈氏", "age": 16},
    "initial_options": [{"label": "A", "title": "选项"}],
}


class FakeAPI:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.init_calls = []
        self.stream_calls = 0

    def generate_init(self, messages, max_tokens=None):
        self.init_calls.append(max_tokens)
        return self.payloads.pop(0)

    def generate_narrative_stream(self, messages, temperature=None,
                                  max_tokens=None, event_callback=None,
                                  call_type=None):
        self.stream_calls += 1
        return self.payloads.pop(0)


class InitPayloadTest(unittest.TestCase):
    def test_partial_init_retries_with_larger_budget(self):
        api = FakeAPI([PARTIAL, COMPLETE])
        with mock.patch.object(te.time, "sleep"):
            data = te._generate_init_payload(api, [], max_tokens=12288, attempts=3)
        self.assertEqual(data, COMPLETE)
        self.assertEqual(api.init_calls, [12288, 14336])

    def test_all_partial_raises_instead_of_fallback(self):
        api = FakeAPI([PARTIAL, PARTIAL, PARTIAL])
        with mock.patch.object(te.time, "sleep"):
            with self.assertRaises(RuntimeError) as ctx:
                te._generate_init_payload(api, [], attempts=3)
        self.assertIn("初始化失败", str(ctx.exception))

    def test_stream_first_then_nonstream_retry(self):
        api = FakeAPI([PARTIAL, COMPLETE])
        with mock.patch.object(te.time, "sleep"):
            data = te._generate_init_payload(
                api, [], narrative_stream_callback=lambda *a: None,
                max_tokens=12288, attempts=3,
            )
        self.assertEqual(api.stream_calls, 1)
        self.assertEqual(api.init_calls, [14336])
        self.assertEqual(data, COMPLETE)

    def test_validator_rejects_partial_and_accepts_complete(self):
        ok, reason = te._init_data_complete(PARTIAL)
        self.assertFalse(ok)
        self.assertIn("protagonist", reason)

        missing_options = {**COMPLETE, "initial_options": []}
        ok, reason = te._init_data_complete(missing_options)
        self.assertFalse(ok)
        self.assertIn("initial_options", reason)

        ok, _ = te._init_data_complete(COMPLETE)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
