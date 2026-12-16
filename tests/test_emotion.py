import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from holo.emotion import TagStripper, normalize, strip_tags


def stream(pieces):
    s = TagStripper()
    text, emos = "", []
    for p in pieces:
        t, e = s.feed(p)
        text += t
        emos += e
    return text + s.flush(), emos


class EmotionTests(unittest.TestCase):
    def test_leading_tag(self):
        self.assertEqual(strip_tags("[happy] Oh hey, you're here."), ("Oh hey, you're here.", ["happy"]))

    def test_tag_split_across_pieces(self):
        self.assertEqual(stream(["[ha", "ppy", "] Oh ", "hey."]), ("Oh hey.", ["happy"]))

    def test_tag_char_by_char(self):
        text = "[shy] um, thanks."
        self.assertEqual(stream(list(text)), ("um, thanks.", ["shy"]))

    def test_mid_reply_tag_no_double_space(self):
        self.assertEqual(strip_tags("[neutral] I was calm. [excited] But then it happened!"),
                         ("I was calm. But then it happened!", ["neutral", "excited"]))

    def test_alias_and_unknown(self):
        self.assertEqual(normalize("Blush"), "shy")
        self.assertIsNone(normalize("interrupted"))
        # tag nggak dikenal tetap dibuang dari teks, tapi nggak jadi emosi
        self.assertEqual(strip_tags("[giggles] hi there"), ("hi there", []))

    def test_non_tag_brackets_kept(self):
        self.assertEqual(strip_tags("[happy] see ref [1] and [a+b]")[0], "see ref [1] and [a+b]")

    def test_dangling_tag_dropped(self):
        t, e = stream(["[happy] ok", " bye [ha"]); self.assertEqual((t.rstrip(), e), ("ok bye", ["happy"]))

    def test_no_tag_passthrough(self):
        self.assertEqual(strip_tags("just text. 98.5 percent"), ("just text. 98.5 percent", []))

    def test_japanese(self):
        self.assertEqual(strip_tags("[caring] そっか、おつかれさま。"), ("そっか、おつかれさま。", ["caring"]))

    def test_tag_only(self):
        self.assertEqual(strip_tags("[happy]"), ("", ["happy"]))


if __name__ == "__main__":
    unittest.main()