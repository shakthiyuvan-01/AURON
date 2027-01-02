"""AURON must not start a local model server unless the user picked a local model."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import lifecycle  # noqa: E402
from core.providers import ollama as ollama_mod  # noqa: E402
from core.providers.local_gguf import LocalGGUFProvider  # noqa: E402
from core.providers.ollama import OllamaProvider, local_model_selected  # noqa: E402

CLOUD = "gemini,xkiro,ollama,aimlapi,openrouter,local_gguf"
LOCAL = "ollama,local_gguf,gemini,aimlapi,xkiro,openrouter"


class LocalModelGateTests(unittest.TestCase):
    def setUp(self):
        OllamaProvider._next_start, OllamaProvider._start_wait = 0.0, 60.0
        OllamaProvider._process = None
        lifecycle._stopping.clear()              # set by tests that close AURON

    def test_mode_follows_first_provider(self):
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": CLOUD}):
            self.assertFalse(local_model_selected())
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": LOCAL}):
            self.assertTrue(local_model_selected())

    def test_no_autostart_behind_cloud_models(self):
        env = {"AI_PROVIDER_ORDER": CLOUD, "OLLAMA_AUTOSTART": "1"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(ollama_mod.subprocess, "Popen") as popen, \
                mock.patch.object(OllamaProvider, "_fetch_tags", return_value=None):
            self.assertFalse(OllamaProvider().available())
        popen.assert_not_called()

    def test_autostart_when_ollama_is_chosen(self):
        env = {"AI_PROVIDER_ORDER": LOCAL, "OLLAMA_AUTOSTART": "1",
               "OLLAMA_EXE": "ollama", "OLLAMA_MODEL": "qwen3:4b-instruct"}
        tags = iter([None, {"qwen3:4b-instruct"}, {"qwen3:4b-instruct"}])
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(ollama_mod.subprocess, "Popen") as popen, \
                mock.patch.object(ollama_mod.atexit, "register"), \
                mock.patch.object(OllamaProvider, "_fetch_tags", side_effect=lambda *a, **k: next(tags)):
            self.assertTrue(OllamaProvider().available())
        popen.assert_called_once()

    def _chat_after_crash(self, exit_code):
        """Ask while the "ollama serve" AURON started has ended with exit_code."""
        import requests
        OllamaProvider._process = mock.Mock(poll=mock.Mock(return_value=exit_code))
        up = {"now": False}

        def launch(*_a, **_k):
            up["now"] = True
            return mock.Mock(poll=mock.Mock(return_value=None))

        def post(*_a, **_k):
            if not up["now"]:
                raise requests.ConnectionError("refused")
            return mock.Mock(status_code=200, json=lambda: {"message": {"content": "hello"}})

        env = {"AI_PROVIDER_ORDER": LOCAL, "OLLAMA_AUTOSTART": "1", "OLLAMA_EXE": "ollama"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(ollama_mod.subprocess, "Popen", side_effect=launch) as popen, \
                mock.patch.object(ollama_mod.requests, "post", side_effect=post), \
                mock.patch.object(OllamaProvider, "capabilities", return_value=set()), \
                mock.patch.object(OllamaProvider, "_fetch_tags",
                                  side_effect=lambda *a, **k: {"m"} if up["now"] else None):
            try:
                return OllamaProvider().chat([{"role": "user", "content": "hi"}]), popen.call_count
            except requests.ConnectionError:
                return None, popen.call_count

    def test_crashed_server_is_restarted_and_the_question_answered(self):
        self.assertEqual(self._chat_after_crash(exit_code=1), ("hello", 1))

    def test_server_that_is_running_is_not_started_twice(self):
        self.assertEqual(self._chat_after_crash(exit_code=None), (None, 0))

    def test_a_server_that_keeps_crashing_is_left_alone_for_a_while(self):
        self._chat_after_crash(exit_code=1)
        self.assertEqual(self._chat_after_crash(exit_code=1), (None, 0))

    def test_nothing_is_started_while_auron_closes(self):
        with mock.patch.object(ollama_mod, "is_stopping", return_value=True):
            self.assertEqual(self._chat_after_crash(exit_code=1), (None, 0))

    def test_short_keep_alive_as_fallback(self):
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": CLOUD, "OLLAMA_KEEP_ALIVE": "30m"}):
            self.assertEqual(OllamaProvider().keep_alive(), "2m")
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": LOCAL, "OLLAMA_KEEP_ALIVE": "30m"}):
            self.assertEqual(OllamaProvider().keep_alive(), "30m")

    def test_llama_server_not_launched_behind_cloud_models(self):
        import requests
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": CLOUD}), \
                mock.patch("core.providers.local_gguf.requests.get",
                           side_effect=requests.RequestException), \
                mock.patch("core.providers.local_gguf.subprocess.Popen") as popen:
            self.assertFalse(LocalGGUFProvider().available())
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
