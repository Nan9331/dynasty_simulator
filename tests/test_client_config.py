"""
配置 → API 客户端参数传递测试（Web config）。

历史问题：`config.yaml` 的生成参数（temperature / max_tokens / penalty）与重试配置
（max_retries / retry_delay_seconds）只在 CLI 传入，Web 端构造 `DeepSeekClient` 时被忽略，
导致线上改配置不生效。这里锁定共享构造函数 `build_client_kwargs` 的行为。

不发起网络请求。
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from api.deepseek_client import (  # noqa: E402
    DeepSeekClient,
    build_client_kwargs,
)
from server.game_session import GameSession  # noqa: E402


def _distinct_config():
    return {
        "api": {
            "provider": "deepseek",
            "deepseek": {
                "base_url": "https://example.invalid/v1",
                "model_chat": "test-chat-model",
                "model_reasoner": "test-reasoner-model",
                "api_key": "test-key",
            },
            "narrative_temperature": 0.42,
            "narrative_max_tokens": 1234,
            "npc_temperature": 0.66,
            "npc_max_tokens": 777,
            "frequency_penalty": 0.5,
            "max_retries": 5,
            "retry_delay_seconds": 0.25,
        }
    }


class BuildClientKwargsTest(unittest.TestCase):
    def test_propagates_generation_and_retry_config(self):
        api_config = _distinct_config()["api"]
        kwargs = build_client_kwargs(
            api_config, "deepseek", api_config["deepseek"], "test-key",
        )
        self.assertEqual(kwargs["api_key"], "test-key")
        self.assertEqual(kwargs["base_url"], "https://example.invalid/v1")
        self.assertEqual(kwargs["model_chat"], "test-chat-model")
        self.assertEqual(kwargs["model_reasoner"], "test-reasoner-model")
        self.assertEqual(kwargs["provider"], "deepseek")
        self.assertAlmostEqual(kwargs["narrative_temperature"], 0.42)
        self.assertEqual(kwargs["narrative_max_tokens"], 1234)
        self.assertAlmostEqual(kwargs["npc_temperature"], 0.66)
        self.assertEqual(kwargs["npc_max_tokens"], 777)
        self.assertAlmostEqual(kwargs["frequency_penalty"], 0.5)
        self.assertEqual(kwargs["max_retries"], 5)
        self.assertAlmostEqual(kwargs["retry_delay"], 0.25)

    def test_defaults_when_config_missing(self):
        kwargs = build_client_kwargs({}, "deepseek", {}, "test-key")
        self.assertEqual(kwargs["narrative_temperature"], 0.85)
        self.assertEqual(kwargs["narrative_max_tokens"], 12288)
        self.assertEqual(kwargs["npc_temperature"], 0.9)
        self.assertEqual(kwargs["npc_max_tokens"], 4096)
        self.assertEqual(kwargs["frequency_penalty"], 0.0)
        self.assertEqual(kwargs["max_retries"], 3)
        self.assertEqual(kwargs["retry_delay"], 1.0)

    def test_init_uses_larger_token_budget(self):
        # 初始化 JSON 较长：默认预算 12288；完整性校验与重试在 turn_executor 层
        api_config = _distinct_config()["api"]
        client = DeepSeekClient(**build_client_kwargs(
            api_config, "deepseek", api_config["deepseek"], "test-key",
        ))
        with mock.patch.object(client, "generate_narrative", return_value={}) as gen:
            client.generate_init([{"role": "user", "content": "x"}])
        self.assertEqual(gen.call_args.kwargs["max_tokens"], 12288)

    def test_client_attributes_from_kwargs(self):
        api_config = _distinct_config()["api"]
        client = DeepSeekClient(**build_client_kwargs(
            api_config, "deepseek", api_config["deepseek"], "test-key",
        ))
        self.assertAlmostEqual(client.narrative_temperature, 0.42)
        self.assertEqual(client.narrative_max_tokens, 1234)
        self.assertAlmostEqual(client.npc_temperature, 0.66)
        self.assertEqual(client.npc_max_tokens, 777)
        self.assertEqual(client.max_retries, 5)
        self.assertAlmostEqual(client.retry_delay, 0.25)


class WebSessionConfigTest(unittest.TestCase):
    """Web 会话初始化必须把 config 传给客户端（此前被忽略）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = os.path.join(self._tmp.name, "web_game.db")
        self._env_backup = os.environ.pop("DEEPSEEK_API_KEY", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._env_backup is not None:
            os.environ["DEEPSEEK_API_KEY"] = self._env_backup

    def test_initialize_uses_config_generation_params(self):
        session = GameSession("web-user", self.db_path, _distinct_config())
        try:
            session.initialize()
            self.assertAlmostEqual(session.api.narrative_temperature, 0.42)
            self.assertEqual(session.api.narrative_max_tokens, 1234)
            self.assertAlmostEqual(session.api.npc_temperature, 0.66)
            self.assertEqual(session.api.npc_max_tokens, 777)
            self.assertEqual(session.api.max_retries, 5)
            self.assertAlmostEqual(session.api.retry_delay, 0.25)
        finally:
            session.close()


class ContentRetryTest(unittest.TestCase):
    """应用层内容重试次数：未显式传参时使用客户端配置。"""

    def _client(self, max_retries=2, retry_delay=0.0):
        return DeepSeekClient(
            api_key="test-key",
            base_url="https://example.invalid/v1",
            max_retries=max_retries,
            retry_delay=retry_delay,
        )

    def test_default_retries_from_config(self):
        client = self._client(max_retries=2)
        with mock.patch.object(client, "_call_api", side_effect=RuntimeError("boom")) as call:
            with self.assertRaises(RuntimeError):
                client.generate_narrative([{"role": "user", "content": "x"}])
        self.assertEqual(call.call_count, 2)

    def test_explicit_retries_override_config(self):
        client = self._client(max_retries=5)
        with mock.patch.object(client, "_call_api", side_effect=RuntimeError("boom")) as call:
            with self.assertRaises(RuntimeError):
                client.generate_narrative(
                    [{"role": "user", "content": "x"}], max_retries=1,
                )
        self.assertEqual(call.call_count, 1)


if __name__ == "__main__":
    unittest.main()
