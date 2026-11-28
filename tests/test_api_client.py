"""
API 客户端传输层稳定性测试（Gate 2）。

背景：`044415c` 曾为 OpenAI SDK 设置 httpx 超时与传输层重试，
但被 `a4aa6c9`（日志迁移提交）误删，导致调用可能挂到 SDK 默认 600s。
这里锁定恢复后的配置，防止再次回退。

不发起任何网络请求，仅检查客户端初始化参数。
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from api.deepseek_client import (  # noqa: E402
    DeepSeekClient,
    HTTP_TIMEOUT_CONNECT,
    HTTP_TIMEOUT_POOL,
    HTTP_TIMEOUT_READ,
    HTTP_TIMEOUT_WRITE,
    SDK_MAX_RETRIES,
)


class ApiClientTransportTest(unittest.TestCase):
    """SDK 必须配置细粒度超时与传输层重试。"""

    @classmethod
    def setUpClass(cls):
        cls.client = DeepSeekClient(
            api_key="test-key",
            base_url="https://api.deepseek.com",
        )

    def test_timeout_is_configured(self):
        timeout = self.client.client.timeout
        self.assertIsNotNone(timeout, "OpenAI SDK 未设置 timeout（会回退到默认 600s）")
        self.assertAlmostEqual(timeout.connect, HTTP_TIMEOUT_CONNECT)
        self.assertAlmostEqual(timeout.read, HTTP_TIMEOUT_READ)
        self.assertAlmostEqual(timeout.write, HTTP_TIMEOUT_WRITE)
        self.assertAlmostEqual(timeout.pool, HTTP_TIMEOUT_POOL)

    def test_read_timeout_has_headroom_for_narrative(self):
        # 正常主叙事调用 40-90s，read 超时必须显著大于它，避免把正常慢调用误杀
        self.assertGreaterEqual(HTTP_TIMEOUT_READ, 100.0)

    def test_sdk_retries_configured(self):
        self.assertEqual(self.client.client.max_retries, SDK_MAX_RETRIES)
        self.assertGreaterEqual(SDK_MAX_RETRIES, 1)


if __name__ == "__main__":
    unittest.main()
