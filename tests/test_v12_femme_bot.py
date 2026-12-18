import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from services.femme_bot_service import FemmeBotService


class TestV12FemmeBotConsole(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.makedirs(os.path.join(self.tmp.name, "bots", "pandemonium_bot"), exist_ok=True)
        self.svc = FemmeBotService(repo_root=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_config_masks_secrets_and_persists_runtime_settings(self):
        res = self.svc.save_config(
            {
                "env": {
                    "DISCORD_BOT_TOKEN": "fake_discord_secret_token_123",
                    "AI_PROVIDER": "auto",
                    "OLLAMA_MODEL": "qwen3:8b",
                    "GEMINI_API_KEY": "fake_gemini_key",
                },
                "runtime": {
                    "call_user_as": "學長",
                    "yandere_level": 5,
                    "reply_length": "long",
                    "custom_prompt": "喜歡討論資工與威士忌",
                    "temperature": 0.95,
                    "cooldown_sec": 4.0,
                },
            }
        )
        self.assertEqual(res["status"], "ok")
        ov = res["overview"]
        # Secrets must be masked on read
        self.assertEqual(ov["env"]["DISCORD_BOT_TOKEN"], "********")
        self.assertTrue(ov["env"]["DISCORD_BOT_TOKEN_SET"])
        self.assertEqual(ov["env"]["GEMINI_API_KEY"], "********")
        self.assertEqual(ov["env"]["OLLAMA_MODEL"], "qwen3:8b")

        # Updating other fields with masked placeholder must NOT overwrite actual secret
        self.svc.save_config(
            {
                "env": {
                    "DISCORD_BOT_TOKEN": "********",
                    "OLLAMA_MODEL": "qwen2.5:14b",
                },
                "runtime": {"yandere_level": 2},
            }
        )
        raw = self.svc._read_env_raw()
        self.assertEqual(raw["DISCORD_BOT_TOKEN"], "fake_discord_secret_token_123")
        self.assertEqual(raw["OLLAMA_MODEL"], "qwen2.5:14b")
        rt = self.svc.get_runtime_settings()
        self.assertEqual(rt["call_user_as"], "學長")
        self.assertEqual(rt["yandere_level"], 2)

    def test_control_service_rejects_invalid_action(self):
        with self.assertRaises(ValueError):
            self.svc.control_service("rm -rf /")


if __name__ == "__main__":
    unittest.main()
