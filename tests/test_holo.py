"""Unit & API smoke tests untuk Holo-share (tanpa menyentuh data/ asli maupun network)."""
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from holo import brain, brain_server, discord_bot, live_chat, minigame, osu, safety, schedule, screen_eye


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

    def test_osu_idle_hides_private_memory_and_schedule(self):
        mem = brain.get_mem("owner")
        mem["profile"] = "RAHASIA_PROFIL"
        mem["summary"] = "RAHASIA_RINGKASAN"
        seen_msgs = []

        def fake_stream(msgs):
            seen_msgs.extend(msgs)
            yield "[excited] Semangat!"

        with patch.object(brain, "format_for_prompt", return_value="- UTS Rahasia"), \
             patch.object(brain, "chat_stream", side_effect=fake_stream):
            reply = brain.generate_idle(kind="osu", text="The user started playing map X.")

        self.assertEqual(reply, "Semangat!")
        sys_prompt = seen_msgs[0]["content"]
        self.assertNotIn("RAHASIA_PROFIL", sys_prompt)
        self.assertNotIn("RAHASIA_RINGKASAN", sys_prompt)
        self.assertNotIn("UTS Rahasia", sys_prompt)

    def test_game_context_injected_in_generate_reply(self):
        seen_msgs = []

        def fake_stream(msgs):
            seen_msgs.extend(msgs)
            yield "[happy] Keren mapnya!"

        with patch.object(brain, "chat_stream", side_effect=fake_stream), \
             patch.object(brain.longmem, "search", return_value=[]), \
             patch.object(brain.longmem, "save_async"):
            reply = brain.generate_reply("susah ga?", user_id="owner", game_context="Playing osu!: Freedom Dive")

        self.assertEqual(reply, "Keren mapnya!")
        self.assertIn("Freedom Dive", seen_msgs[-1]["content"])

    def test_screen_context_injected_in_generate_reply(self):
        seen_msgs = []

        def fake_stream(msgs):
            seen_msgs.extend(msgs)
            yield "[happy] Lagi ngoding Python nih."

        with patch.object(brain, "chat_stream", side_effect=fake_stream), \
             patch.object(brain.longmem, "search", return_value=[]), \
             patch.object(brain.longmem, "save_async"):
            reply = brain.generate_reply("ini ngapain?", user_id="owner",
                                         screen_context="Current active window: Visual Studio Code")

        self.assertEqual(reply, "Lagi ngoding Python nih.")
        self.assertIn("Visual Studio Code", seen_msgs[-1]["content"])

    def test_neuro_vibe_toggle_and_prompt(self):
        self.assertEqual(brain.get_vibe(), "cozy")
        msg = brain.handle_command("/vibe neuro")
        self.assertIn("neuro mode ON", msg)
        self.assertEqual(brain.get_vibe(), "neuro")

        mem = brain.get_mem("owner")
        with patch.object(brain, "format_for_prompt", return_value=""), \
             patch.object(brain.longmem, "search", return_value=[]):
            msgs = brain.build_messages(mem, uid="owner")
        self.assertIn("NEURO MODE", msgs[0]["content"])

    def test_watch_idle_does_not_leak_private_messages(self):
        mem = brain.get_mem("owner")
        mem["messages"] = [{"role": "user", "content": "RAHASIA_DM_KU"}]
        seen_msgs = []

        def fake_stream(msgs):
            seen_msgs.extend(msgs)
            yield "[happy] Wah seru tuh!"

        with patch.object(brain.tools, "describe_images", return_value="Playing a game"), \
             patch.object(brain, "chat_stream", side_effect=fake_stream):
            reply = brain.generate_idle(kind="watch", images=["img"])

        self.assertEqual(reply, "Wah seru tuh!")
        joined = "\n".join(m["content"] for m in seen_msgs)
        self.assertNotIn("RAHASIA_DM_KU", joined)


class BrainServerTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(brain_server.app)
        brain_server._set_state(status="idle", text="", speaker="", emotion="neutral")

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
            self.assertEqual(idle_mock.call_args.kwargs["kind"], "idle")
            self.assertEqual(idle_mock.call_args.kwargs["images"], [])
            # idle pribadi tidak boleh bocor ke overlay
            self.assertEqual(self.client.get("/state").json()["text"], "")

            r2 = self.client.post("/idle", json={"kind": "watch", "images": ["abc"]})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(idle_mock.call_args.kwargs["kind"], "watch")
            self.assertEqual(idle_mock.call_args.kwargs["images"], ["abc"])
            self.assertEqual(self.client.get("/state").json()["text"], "lagi main nih")

    def test_private_chat_does_not_update_overlay(self):
        with patch.object(brain, "generate_reply", return_value="rahasia dm"):
            r = self.client.post("/chat", json={"text": "halo", "show_overlay": False})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["reply"], "rahasia dm")
            self.assertEqual(self.client.get("/state").json()["text"], "")

            r2 = self.client.post("/chat", json={"text": "halo stream", "show_overlay": True})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(self.client.get("/state").json()["text"], "rahasia dm")


class ScheduleNotionTests(unittest.TestCase):
    def setUp(self):
        self._orig_use = schedule.USE_NOTION
        self._orig_src = schedule.NOTION_SOURCE
        self._orig_kind = schedule.NOTION_KIND_COL
        self._orig_cache = dict(schedule._cache)
        schedule.USE_NOTION = True
        schedule.NOTION_SOURCE = "ds-123"
        schedule.NOTION_KIND_COL = ""
        schedule._cache = {"at": None, "events": []}

    def tearDown(self):
        schedule.USE_NOTION = self._orig_use
        schedule.NOTION_SOURCE = self._orig_src
        schedule.NOTION_KIND_COL = self._orig_kind
        schedule._cache = self._orig_cache

    def test_tasks_schema_without_kind_column(self):
        calls = []

        def fake_notion(method, path, body):
            calls.append((method, path, body))
            if path.endswith("/query"):
                return {
                    "has_more": False,
                    "results": [{
                        "id": "page-1",
                        "properties": {
                            "Name": {"title": [{"plain_text": "Ujian Kalkulus"}]},
                            "Date": {"date": {"start": "2026-12-20"}},
                            "Done": {"checkbox": False},
                        },
                    }],
                }
            return {"id": "page-new"}

        with patch.object(schedule, "_notion", side_effect=fake_notion):
            schedule.add_event("2026-12-20", "Ujian Kalkulus", "exam")
            evs = schedule.load_events()
            schedule.mark_done(0)

        post_props = calls[0][2]["properties"]
        self.assertIn("Name", post_props)
        self.assertIn("Date", post_props)
        self.assertIn("Done", post_props)
        self.assertNotIn("Kind", post_props)
        self.assertEqual(evs[0]["title"], "Ujian Kalkulus")
        self.assertEqual(evs[0]["kind"], "exam")
        self.assertEqual(calls[2][0], "PATCH")


class OsuWatcherTests(unittest.TestCase):
    def test_osu_events_and_live_context(self):
        events = []
        w = osu.OsuWatcher(lambda k, t: events.append((k, t)))
        w._last = -999.0

        def frame(state, combo=0, hits300=0, miss=0, hp=200, mods="HDHR", acc=99.2, rank="S"):
            return {
                "state": {"name": state},
                "beatmap": {
                    "artist": "xi",
                    "title": "Blue Zenith",
                    "version": "FOUR DIMENSIONS",
                    "stats": {"stars": {"live": 7.25}},
                },
                "play": {
                    "combo": {"current": combo, "max": max(combo, 210)},
                    "accuracy": acc,
                    "hits": {"300": hits300, "100": 0, "50": 0, "0": miss},
                    "hp": {"normal": hp},
                    "mods": {"name": mods},
                    "rank": {"current": rank},
                    "pp": {"current": 420},
                },
            }

        w._handle(frame("play", combo=0, hp=200))
        self.assertEqual(events[-1][0], "start")
        self.assertIn("+HDHR", events[-1][1])

        w._last = -999.0
        w._handle(frame("play", combo=105, hits300=80, hp=180))
        self.assertEqual(events[-1][0], "milestone")

        w._last = -999.0
        w._handle(frame("play", combo=110, hits300=85, hp=25))
        self.assertEqual(events[-1][0], "low_hp")

        w._last = -999.0
        w._handle(frame("play", combo=0, hits300=85, miss=1, hp=80))
        self.assertEqual(events[-1][0], "combo_break")
        self.assertIn("110 combo", events[-1][1])
        self.assertIn("Playing osu!", w.context())

        w._handle(frame("resultScreen", combo=0, hits300=500, miss=1, rank="S"))
        self.assertEqual(events[-1][0], "result")
        self.assertIn("1-miss choke", events[-1][1])
        self.assertIn("result screen", w.context())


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


class SafeJsonTests(unittest.TestCase):
    def test_atomic_write_and_corrupt_recovery(self):
        import tempfile
        from holo.config import read_json, write_json
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.json")
            self.assertEqual(read_json(p, []), [])               # belum ada -> default
            write_json(p, {"a": 1})
            self.assertEqual(read_json(p, None), {"a": 1})
            self.assertEqual([f for f in os.listdir(d) if f.endswith(".tmp")], [])
            with open(p, "w") as f:
                f.write("{rusak")
            self.assertEqual(read_json(p, []), [])               # rusak -> default, bukan crash
            self.assertTrue(os.path.exists(p + ".bad"))


class SafetyTests(unittest.TestCase):
    def test_blocks_secrets_and_slurs(self):
        out, hit = safety.check_output("tokenku adalah sk-abcdefghijklmnopqrstuvwxyz1234")
        self.assertTrue(hit)
        self.assertEqual(out, "Filtered.")

        out2, hit2 = safety.check_output("Halo, lagi santai aja nih.")
        self.assertFalse(hit2)
        self.assertEqual(out2, "Halo, lagi santai aja nih.")


class MiniGameTests(unittest.TestCase):
    def test_sambung_and_trivia_and_tebak(self):
        gm = minigame.MiniGameManager(llm_fn=lambda *a, **kw: '{"q": "2+2?", "a": "4", "alt": ["empat"]}')

        start = gm.start("sambung", channel_id=1)
        self.assertIn("Sambung Kata", start)
        need = gm.state["need"]
        # beri kata valid dimulai huruf 'need' dan diakhiri 'a'
        word = need + "ika"
        res = gm.handle_turn("Mauri", word)
        self.assertIn("diterima", res)
        self.assertGreaterEqual(gm.scores["Mauri"], 1)

        gm.start("trivia", channel_id=1)
        self.assertIn("2+2?", gm.state["current"]["q"])
        ok_msg = gm.handle_turn("Mauri", "jawabannya 4")
        self.assertIn("Betul", ok_msg)

        gm.start("tebak", channel_id=1)
        secret = gm.state["secret"]
        win = gm.handle_turn("Temen", secret)
        self.assertIn("Bener!", win)
        self.assertEqual(gm.scores["Temen"], 3)


class ScreenEyeTests(unittest.TestCase):
    def test_tracks_window_skips_private_and_triggers_on_diff(self):
        triggered = []
        state = {"title": "Visual Studio Code", "val": 10}

        eye = screen_eye.ScreenEye(
            on_event=lambda t, img: triggered.append((t, img)),
            grab_thumb_fn=lambda: np.full((10, 10), state["val"], dtype=np.int16),
            grab_full_fn=lambda: f"img_{state['val']}",
            window_fn=lambda: state["title"],
        )
        eye.enabled = True
        eye.vision_auto = True
        eye.cooldown_sec = 10

        # Frame pertama -> catat window, diff=0 (belum ada frame pembanding)
        self.assertFalse(eye.step(now=100.0))
        self.assertIn("Visual Studio Code", eye.context())

        # Layar berubah drastis -> panggil on_event
        state["val"] = 80
        self.assertTrue(eye.step(now=101.0))
        self.assertEqual(triggered, [("Visual Studio Code", "img_80")])

        # Perubahan masih dalam cooldown -> jangan spam vision
        state["val"] = 150
        self.assertFalse(eye.step(now=105.0))

        # Window sensitif -> sembunyikan dari context & jangan screenshot
        state["title"] = "Editing .env - Notepad"
        state["val"] = 200
        self.assertFalse(eye.step(now=120.0))
        self.assertIn("private", eye.context().lower())
        self.assertEqual(len(triggered), 1)

        # Kembali ke window normal & catat vision
        state["title"] = "YouTube"
        eye.step(now=125.0)
        eye.record_vision("YouTube", "Watching VTuber clip")
        self.assertIn("Watching VTuber clip", eye.context())


if __name__ == "__main__":
    unittest.main()
