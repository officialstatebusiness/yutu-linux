"""Talk to type (tea/bin/yutu-talk): the switch, the model check, where words go, and that nothing is kept."""
import hashlib
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "bin", "yutu-talk")
loader = importlib.machinery.SourceFileLoader("yutu_talk", TOOL)
spec = importlib.util.spec_from_loader("yutu_talk", loader)
T = importlib.util.module_from_spec(spec)
loader.exec_module(T)
HYPR = os.path.join(HERE, "..", "..", "desktop", "full-moon", "skel", ".config", "hypr")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.env = {"HOME": t, "XDG_CONFIG_HOME": os.path.join(t, "c"), "XDG_DATA_HOME": os.path.join(t, "d"),
                    "XDG_RUNTIME_DIR": os.path.join(t, "r")}

    def tearDown(self):
        self.tmp.cleanup()


class Switch(Base):
    def test_off_by_default_and_start_refuses(self):
        self.assertFalse(T.is_on(self.env))
        notes = []
        T.note = lambda text, **kw: notes.append(text)
        self.assertEqual(T.cmd_start(self.env), 1)
        self.assertIn("off", notes[0])
        self.assertFalse(os.path.exists(os.path.join(self.env["XDG_RUNTIME_DIR"], "yutu-talk", "pid")))

    def test_off_leaves_no_file(self):
        T.set_on(self.env, True)
        self.assertTrue(T.is_on(self.env))
        T.set_on(self.env, False)
        self.assertFalse(os.path.exists(T.config_path(self.env)))


class Model(Base):
    def test_kept_only_when_the_checksum_matches(self):
        def bad(url, dest):
            self.assertTrue(url.startswith("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"))
            with open(dest, "wb") as fh:
                fh.write(b"not the model")
            return True
        self.assertFalse(T.fetch_model(self.env, bad))
        self.assertFalse(os.path.exists(T.model_path(self.env)))
        self.assertFalse(os.path.exists(T.model_path(self.env) + ".part"), "a bad download is deleted")

    def test_a_matching_file_is_kept(self):
        body = b"pretend model"
        old = T.MODEL_SHA256
        T.MODEL_SHA256 = hashlib.sha256(body).hexdigest()
        try:
            def good(url, dest):
                with open(dest, "wb") as fh:
                    fh.write(body)
                return True
            self.assertTrue(T.fetch_model(self.env, good))
            self.assertTrue(T.model_ready(self.env))
            self.assertTrue(T.fetch_model(self.env, lambda *_a: self.fail("fetched twice")))
        finally:
            T.MODEL_SHA256 = old

    def test_the_recorded_source(self):
        self.assertEqual(len(T.MODEL_SHA256), 64)
        self.assertTrue(T.MODEL_URL.endswith("/" + T.MODEL_FILE))
        self.assertTrue(T.MODEL_URL.startswith("https://"))


class Yes(Base):
    def test_size_and_source_are_shown_and_no_answer_is_no(self):
        seen = []
        self.assertFalse(T.agree(self.env, ask=lambda text: seen.append(text) or False))
        self.assertIn("60 MB", seen[0])
        self.assertIn("huggingface.co/ggerganov/whisper.cpp", seen[0])
        self.assertTrue(T.agree(self.env, ask=lambda text: True))
        self.assertTrue(T.agree(self.env, assume_yes=True))

    def test_a_no_downloads_nothing_and_stays_off(self):
        T.agree = (lambda real: (lambda env, assume_yes=False, **kw: False))(T.agree)
        try:
            T.fetch_model = lambda *a, **k: self.fail("downloaded without a yes")
            self.assertEqual(T.cmd_switch(self.env, "on"), 1)
            self.assertFalse(T.is_on(self.env))
        finally:
            loader.exec_module(T)


class WhereWordsGo(unittest.TestCase):
    def test_never_into_secrets(self):
        self.assertEqual(T.where_words_go("kitty", "password"), "refuse")
        self.assertEqual(T.where_words_go("org.gnome.texteditor", "password"), "refuse")
        for cls in ("pinentry-qt", "polkit-gnome-authentication-agent-1", "hyprlock", "gcr-prompter"):
            self.assertEqual(T.where_words_go(cls, "text"), "refuse", cls)

    def test_typed_only_where_the_field_says_text(self):
        self.assertEqual(T.where_words_go("org.gnome.texteditor", "text"), "type")
        self.assertEqual(T.where_words_go("kitty", None), "clipboard", "a terminal may be asking for a password")
        self.assertEqual(T.where_words_go("", None), "clipboard")

    def test_window_class(self):
        self.assertEqual(T.window_class('{"class": "Kitty"}'), "kitty")
        self.assertEqual(T.window_class("junk"), "")
        self.assertEqual(T.window_class(None), "")


class Words(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(T.clean_words(" Hello there.\n[BLANK_AUDIO]\n (wind blowing)\n  How are you? \n"),
                         "Hello there. How are you?")
        self.assertEqual(T.clean_words("[00:00:00.000 --> 00:00:02.000]  Tea time."), "Tea time.")
        self.assertEqual(T.clean_words(""), "")

    def test_speech_argv(self):
        argv = T.speech_argv("whisper-cli", "/m.bin", "/r/w.wav", 4)
        self.assertEqual(argv[:5], ["whisper-cli", "-m", "/m.bin", "-f", "/r/w.wav"])
        self.assertIn("-nt", argv)


class NothingKept(Base):
    def test_cancel_deletes_the_sound(self):
        rd = T.run_dir(self.env)
        os.makedirs(rd)
        wav = os.path.join(rd, "words.wav")
        open(wav, "wb").close()
        T.note = lambda *a, **k: None
        T.cmd_cancel(self.env)
        self.assertFalse(os.path.exists(wav))

    def test_sound_lives_in_memory_only(self):
        self.assertTrue(T.run_dir(self.env).startswith(self.env["XDG_RUNTIME_DIR"]))
        self.assertIsNone(T.run_dir({"HOME": "/home/x"}), "no runtime folder: no recording at all")

    def test_the_name_on_screen(self):
        text = open(TOOL, encoding="utf-8").read()
        self.assertEqual(T.NAME, "Talk to type")
        self.assertNotIn("Whisper", T.NAME)
        self.assertIn("Listening", text)


class Key(unittest.TestCase):
    def test_hold_and_let_go(self):
        with open(os.path.join(HYPR, "yutu-talk.lua"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('hl.bind("SUPER + T", hl.dsp.exec_cmd("yutu-talk start")', text)
        self.assertIn("release = true", text)
        with open(os.path.join(HYPR, "hyprland.lua"), encoding="utf-8") as fh:
            self.assertIn("yutu-talk.lua", fh.read())


if __name__ == "__main__":
    unittest.main()
