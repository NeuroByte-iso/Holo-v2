"""Unit & API smoke tests untuk Holo-share (tanpa menyentuh data/ asli maupun network)."""
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from holo import brain, brain_server, discord_bot, live_chat


class BrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig_mem_file = brain.MEMORY_FILE
        self._orig_mem_dir = brain.MEM_DIR
        self._orig_mems = dict(brain._mems)
        brain.MEMORY_FILE = os.path.join(self.tmp.name, "memory.json")
        brain.MEM_DIR = os.path.join(self.tmp.name, "memories")
        brain._mems.clear()

    def tearDown(self):
        brain.MEMORY_FILE = self._orig_mem_file
        brain.MEM_DIR = self._orig_mem_dir
        brain._mems.clear()
        brain._mems.update(self._orig_mems)
        self.tmp.cleanup()

    def test_clean_reply_strips_emojis_keeps_newlines(self):
        cleaned = brain.clean_reply("Halo 😊\nBaris dua 🎉  keren!")
        self.assertEqual(cleaned, "Halo\nBaris dua keren!")

    def test_summarize_updates_profile_and_summary_from_json(self):
        mem = {
            "profile": "CS student",
            "summary": "",
            "messages": [{"role": "user", "content": f"msg {i}"} for i in range(10)],
        }
        fake_json = '{"profile": "CS student, suka osu", "summary": "- Bahas game"}'
        with patch.object(brain, "chat_once", return_value=fake_json):
            brain.summarize(mem)
        self.assertEqual(mem["profile"], "CS student, suka osu")
        self.assertEqual(mem["summary"], "- Bahas game")
        self.assertEqual(len(mem["messages"]), brain.KEEP_RECENT)

    def test_generate_reply_cancel_marks_interrupted(self):
        cancel = threading.Event()

        def fake_stream(_msgs):
            yield "Kalimat pertama 😊. "
            cancel.set()
            yield "Kalimat kedua yang batal."

        with patch.object(brain, "chat_stream", side_effect=fake_stream), \
             patch.object(brain.longmem, "search", return_value=[]), \
             patch.object(brain.longmem, "save_async") as save_mock:
            reply = brain.generate_reply("hai holo", user_id="owner", cancel_event=cancel)

        self.assertEqual(reply, "Kalimat pertama.")
        self.assertEqual(brain.get_mem("owner")["messages"][-1]["content"], "Kalimat pertama. [interrupted]")
        save_mock.assert_not_called()

    def test_live_chat_prompt_isolated_from_owner(self):
        mem = {"profile": "", "summary": "", "messages": [{"role": "user", "content": "hi holo"}]}
        with patch.object(brain.longmem, "search", return_value=[]):
            msgs = brain.build_messages(mem, uid=brain.LIVE_CHAT_KEY, name="chatter1")
        sys_prompt = msgs[0]["content"]
        self.assertIn("livestream chat", sys_prompt)
        self.assertIn("Never share anything", sys_prompt)


class BrainServerTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(brain_server.app)

    def test_health_state_and_overlay(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])

        s = self.client.post("/state", json={"status": "speaking", "text": "test halo"})
        self.assertEqual(s.status_code, 200)
        self.assertEqual(s.json()["status"], "speaking")
        self.assertEqual(s.json()["text"], "test halo")

        ov = self.client.get("/overlay")
        self.assertEqual(ov.status_code, 200)
        self.assertIn("Holo Overlay", ov.text)

    def test_idle_empty_body_and_watch_body(self):
        with patch.object(brain, "generate_idle", return_value="lagi main nih") as idle_mock:
            r1 = self.client.post("/idle")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.json()["reply"], "lagi main nih")
            idle_mock.assert_called_with(kind="idle", images=[])

            r2 = self.client.post("/idle", json={"kind": "watch", "images": ["abc"]})
            self.assertEqual(r2.status_code, 200)
            idle_mock.assert_called_with(kind="watch", images=["abc"])


class LiveChatTests(unittest.TestCase):
    def test_parse_filter_and_priority(self):
        self.assertEqual(
            live_chat.parse_privmsg(":viewer1!v@v.tmi.twitch.tv PRIVMSG #chan :holo kamu main apa?"),
            ("viewer1", "holo kamu main apa?"),
        )
        self.assertFalse(live_chat.is_safe_message("!join"))
        self.assertFalse(live_chat.is_safe_message("cek https://spam.invalid"))
        self.assertTrue(live_chat.is_safe_message("holo coba main osu dong?"))

        reader = live_chat.TwitchChatReader("chan")
        reader.push_message("a", "halo semuanya")
        reader.push_message("b", "holo kamu suka snack apa?")
        self.assertEqual(reader.pop_best("Holo"), ("b", "holo kamu suka snack apa?"))
        self.assertIsNone(reader.pop_best("Holo"))


class DiscordMultiSpeakerTests(unittest.TestCase):
    def setUp(self):
        self._orig_allowed = set(discord_bot.ALLOWED)
        self._orig_owner = discord_bot.OWNER_ID
        discord_bot.OWNER_ID = 100
        discord_bot.ALLOWED.clear()
        discord_bot.ALLOWED.update({100, 200})
        discord_bot.mic.reset()
        discord_bot.mic.state = "idle"
        discord_bot.mic.mute_until = 0.0

    def tearDown(self):
        discord_bot.OWNER_ID = self._orig_owner
        discord_bot.ALLOWED.clear()
        discord_bot.ALLOWED.update(self._orig_allowed)
        discord_bot.mic.reset()

    def test_multi_speaker_buffers_isolated(self):
        pcm = np.zeros(1920, dtype=np.int16).tobytes()
        data = SimpleNamespace(pcm=pcm)
        discord_bot.on_audio(SimpleNamespace(id=100, display_name="Mauri"), data)
        discord_bot.on_audio(SimpleNamespace(id=200, display_name="Temen"), data)
        discord_bot.on_audio(SimpleNamespace(id=999, display_name="Stranger"), data)

        self.assertIn(100, discord_bot.mic.buffers)
        self.assertIn(200, discord_bot.mic.buffers)
        self.assertNotIn(999, discord_bot.mic.buffers)

        with patch.object(discord_bot, "get_speech_timestamps", return_value=[{"start": 0, "end": 100}]):
            discord_bot.mic.buffers[200]["last_packet"] -= 2.0
            utt = discord_bot.take_utterance()
        self.assertIsNotNone(utt)
        self.assertEqual(utt[0], 200)
        self.assertEqual(utt[1], "Temen")
        self.assertNotIn(200, discord_bot.mic.buffers)
        self.assertIn(100, discord_bot.mic.buffers)


if __name__ == "__main__":
    unittest.main()
