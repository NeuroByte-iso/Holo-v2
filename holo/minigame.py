"""Mini-game interaktif yang dimainkan Holo bareng owner & teman.

Mode:
- !play sambung  : Sambung Kata (word chain cepat)
- !play tebak    : Tebak Kata (20 Questions / tebak benda)
- !play trivia   : Kuis Trivia (anime, game, CS, umum)
- !play score    : Lihat papan skor
- !play stop     : Akhiri game
"""
import json
import random
import re

WORD_BANK = [
    "apel", "lampu", "ular", "rumah", "hujan", "nasi", "ikan", "nanas", "semangka", "angin",
    "naga", "awan", "nyamuk", "kucing", "gajah", "harimau", "udang", "gitar", "roti", "intan",
    "kopi", "bintang", "gunung", "laptop", "piano", "obat", "topi", "kamera", "sepatu", "teh",
    "anime", "ember", "rusa", "akustik", "kertas", "susu", "uang", "gelas", "sendok", "kasur",
    "coklat", "cangkir", "cermin", "daun", "domba", "foto", "film", "jam", "jeruk", "meja",
    "mobil", "pintu", "pulpen", "vas", "wajan", "warna", "yoyo", "zebra",
]

SECRET_ITEMS = [
    ("indomie", "makanan"),
    ("osu", "game"),
    ("keyboard", "benda / hardware"),
    ("kucing", "hewan"),
    ("minecraft", "game"),
    ("ramen", "makanan"),
    ("headphone", "benda"),
    ("pikachu", "karakter anime/game"),
    ("kopi", "minuman"),
    ("laptop", "benda"),
]

FALLBACK_TRIVIA = [
    {"q": "Di osu!, berapa nilai skor maksimal untuk satu hit lingkaran biasa (tanpa multiplier combo)?", "a": "300", "alt": ["300"]},
    {"q": "Struktur data yang memakai prinsip LIFO (Last In, First Out) namanya apa?", "a": "stack", "alt": ["tumpukan"]},
    {"q": "Kompleksitas waktu rata-rata pencarian pada hash table adalah O berapa?", "a": "O(1)", "alt": ["1", "o(1)", "konstan", "constant"]},
    {"q": "Siapa nama kreator Neuro-sama?", "a": "Vedal", "alt": ["vedal987", "vedal"]},
    {"q": "Di Python, keyword apa yang dipakai untuk membuat generator?", "a": "yield", "alt": ["yield"]},
    {"q": "Anime mana yang punya karakter bernama Holo si serigala bijak?", "a": "Spice and Wolf", "alt": ["ookami to koushinryou", "spice and wolf"]},
]


class MiniGameManager:
    def __init__(self, llm_fn=None):
        self._llm = llm_fn
        self.mode = None          # None | "sambung" | "tebak" | "trivia"
        self.channel_id = None
        self.scores = {}
        self.state = {}

    def active(self, channel_id=None):
        if self.mode is None:
            return False
        if channel_id is not None and self.channel_id is not None:
            return self.channel_id == channel_id
        return True

    def _ask_json(self, prompt):
        if self._llm is None:
            from holo.brain import chat_once
            self._llm = chat_once
        raw = self._llm([{"role": "user", "content": prompt}], json_mode=True, temperature=0.7)
        return json.loads(raw)

    def _ask_text(self, prompt):
        if self._llm is None:
            from holo.brain import chat_once
            self._llm = chat_once
        return self._llm([{"role": "user", "content": prompt}], temperature=0.8).strip()

    def _add_score(self, player, pts=1):
        self.scores[player] = self.scores.get(player, 0) + pts

    def score_text(self):
        if not self.scores:
            return "Belum ada skor nih. Ayo main dulu!"
        rows = sorted(self.scores.items(), key=lambda kv: (-kv[1], kv[0]))
        return "Skor sekarang: " + ", ".join(f"{name} {pts}" for name, pts in rows)

    def stop(self):
        if not self.mode:
            return "Lagi nggak ada game yang jalan."
        summary = self.score_text()
        self.mode = None
        self.channel_id = None
        self.state = {}
        return f"Game selesai! {summary}"

    # ---------------- START ----------------
    def start(self, kind, channel_id=None):
        k = kind.strip().lower()
        if k in ("stop", "end", "off"):
            return self.stop()
        if k in ("score", "skor"):
            return self.score_text()
        if k in ("sambung", "chain", "wordchain"):
            return self._start_sambung(channel_id)
        if k in ("tebak", "20q", "guess"):
            return self._start_tebak(channel_id)
        if k in ("trivia", "quiz", "kuis"):
            return self._start_trivia(channel_id)
        return "Pilih game: `!play sambung`, `!play tebak`, `!play trivia`, `!play score`, atau `!play stop`."

    def _start_sambung(self, channel_id):
        word = random.choice(WORD_BANK)
        self.mode = "sambung"
        self.channel_id = channel_id
        self.state = {"used": {word}, "need": word[-1], "turn": 0}
        return f"Oke, main Sambung Kata! Aku mulai dari: {word}. Giliran kamu, cari kata dari huruf '{word[-1].upper()}'!"

    def _start_tebak(self, channel_id):
        secret, cat = random.choice(SECRET_ITEMS)
        self.mode = "tebak"
        self.channel_id = channel_id
        self.state = {"secret": secret.lower(), "category": cat, "tries": 0, "max_tries": 12}
        return (f"Oke, main Tebak Kata! Aku udah mikirin sesuatu di kategori {cat}. "
                "Tanya pertanyaan ya/tidak atau langsung tebak, maksimal 12 giliran!")

    def _start_trivia(self, channel_id):
        self.mode = "trivia"
        self.channel_id = channel_id
        self.state = {"asked": set(), "current": None}
        return "Oke, kuis Trivia mulai! " + self._next_trivia()

    def _next_trivia(self):
        item = None
        try:
            asked_list = list(self.state.get("asked", set()))[-5:]
            data = self._ask_json(
                "Create one short, fun trivia question (gaming, anime, computer science, or general knowledge) "
                "in casual Indonesian. Avoid repeating: " + ", ".join(asked_list) + ". "
                'Reply ONLY with JSON: {"q": "question", "a": "short exact answer", "alt": ["synonym1"]}.'
            )
            if isinstance(data, dict) and data.get("q") and data.get("a"):
                item = {
                    "q": str(data["q"]).strip(),
                    "a": str(data["a"]).strip(),
                    "alt": [str(x).strip().lower() for x in (data.get("alt") or []) if str(x).strip()],
                }
        except Exception:
            pass
        if item is None:
            pool = [x for x in FALLBACK_TRIVIA if x["q"] not in self.state.get("asked", set())]
            item = random.choice(pool or FALLBACK_TRIVIA)
        self.state.setdefault("asked", set()).add(item["q"])
        self.state["current"] = item
        return item["q"]

    # ---------------- PLAY TURN ----------------
    def handle_turn(self, player, text):
        t = text.strip()
        if not t or not self.mode:
            return None
        low = t.lower()
        if low in ("!skip", "skip", "nyerah"):
            return self._skip()
        if self.mode == "sambung":
            return self._turn_sambung(player, t)
        if self.mode == "tebak":
            return self._turn_tebak(player, t)
        if self.mode == "trivia":
            return self._turn_trivia(player, t)
        return None

    def _skip(self):
        if self.mode == "tebak":
            ans = self.state["secret"]
            msg = self._start_tebak(self.channel_id)
            return f"Yah nyerah! Jawabannya tadi {ans}. {msg}"
        if self.mode == "trivia":
            ans = (self.state.get("current") or {}).get("a", "?")
            return f"Jawabannya tadi {ans}. Soal berikutnya: {self._next_trivia()}"
        if self.mode == "sambung":
            return self._start_sambung(self.channel_id)
        return None

    def _turn_sambung(self, player, text):
        words = re.findall(r"[a-zA-Z]+", text.lower())
        if len(words) != 1 or len(words[0]) < 2:
            return None     # biarkan obrolan biasa lewat kalau bukan 1 kata? Tidak, kasih petunjuk singkat
        w = words[0]
        need = self.state["need"]
        if w[0] != need:
            return f"Harus diawali huruf '{need.upper()}' dong, bukan '{w[0].upper()}'!"
        if w in self.state["used"]:
            return f"Kata '{w}' udah kepake! Cari yang lain dari huruf '{need.upper()}'."

        self.state["used"].add(w)
        self._add_score(player, 1)
        last_ch = w[-1]

        candidates = [x for x in WORD_BANK if x.startswith(last_ch) and x not in self.state["used"]]
        bot_word = random.choice(candidates) if candidates else ""
        if not bot_word:
            try:
                guess = self._ask_text(
                    f"Reply with ONLY ONE lowercase Indonesian or English noun starting with '{last_ch}', "
                    f"not in {sorted(self.state['used'])}. Just the single word."
                )
                m = re.findall(r"[a-zA-Z]+", guess.lower())
                if m and m[0].startswith(last_ch) and m[0] not in self.state["used"]:
                    bot_word = m[0]
            except Exception:
                pass

        if not bot_word:
            self._add_score(player, 2)
            nxt = self._start_sambung(self.channel_id)
            return f"Eh aku buntu huruf '{last_ch.upper()}', kamu menang ronde ini (+2)! {nxt}"

        self.state["used"].add(bot_word)
        self.state["need"] = bot_word[-1]
        return f"Nice, '{w}' diterima! Punyaku: {bot_word}. Lanjut huruf '{bot_word[-1].upper()}'!"

    def _turn_tebak(self, player, text):
        secret = self.state["secret"]
        low = text.lower().strip(".,!? ")
        if re.search(rf"\b{re.escape(secret)}\b", low):
            self._add_score(player, 3)
            return f"Bener! Jawabannya memang {secret}! (+3 poin buat {player}). Ketik `!play tebak` buat ronde baru atau `!play stop`."

        self.state["tries"] += 1
        left = self.state["max_tries"] - self.state["tries"]
        if left <= 0:
            return f"Kesempatan habis! Jawabannya tadi {secret}. Ketik `!play tebak` buat main lagi."

        try:
            ans = self._ask_text(
                f"You are Holo playing 20 Questions. The secret word is '{secret}' (category: {self.state['category']}). "
                f"The player asked or guessed: '{text}'. Answer in 1 short casual Indonesian sentence (yes/no/almost, "
                f"never reveal the word '{secret}'!). Mention there are {left} tries left."
            )
            if secret not in ans.lower():
                return ans
        except Exception:
            pass
        return f"Bukan itu sih, coba tanya lagi ya. Sisa {left} kesempatan."

    def _turn_trivia(self, player, text):
        cur = self.state.get("current")
        if not cur:
            return self._next_trivia()
        low = text.lower().strip(".,!? ")
        ans = cur["a"].lower()
        alts = [ans] + [a.lower() for a in cur.get("alt", [])]
        correct = any(a and (a == low or re.search(rf"\b{re.escape(a)}\b", low)) for a in alts)
        if correct:
            self._add_score(player, 1)
            nxt = self._next_trivia()
            return f"Betul, {player} dapat +1 poin! Jawabannya {cur['a']}. Soal berikutnya: {nxt}"
        return f"Belum tepat nih! Coba lagi atau ketik `skip` buat lanjut."
