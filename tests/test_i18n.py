import contextlib
import io
import re
import string
import unittest
from unittest import mock

from inreach_usb import cli, i18n, launchd, notify
from tests.helpers import DeviceCase, activity

CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def fields(text: str) -> set:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class Texts(unittest.TestCase):
    def test_both_languages_say_the_same_things(self):
        for key, (en, ru) in i18n.TEXTS.items():
            with self.subTest(key):
                self.assertEqual(fields(en), fields(ru))
                self.assertIsNone(CYRILLIC.search(en))
                self.assertIsNotNone(CYRILLIC.search(ru))


class Choice(DeviceCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.use, "en")
        self.sent = []
        for target, name, stub in (
            (notify, "send", lambda *said: self.sent.append(said) or True),
            (notify, "reveal", lambda path: True),
            (launchd, "install", lambda cfg: None),
            (launchd, "loaded", lambda: True),
        ):
            patch = mock.patch.object(target, name, stub)
            patch.start()
            self.addCleanup(patch.stop)

    def tool(self, *args: str) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(list(args), self.cfg)
        return out.getvalue()

    def test_english_without_a_choice_and_with_a_word_nobody_knows(self):
        self.assertIsNone(CYRILLIC.search(self.tool("status")))
        i18n.save(self.cfg, "uz")
        self.assertIsNone(CYRILLIC.search(self.tool("status")))

    def test_russian_is_kept_by_a_later_install_and_can_be_taken_back(self):
        self.assertIn("агент поставлен", self.tool("install", "--lang", "ru"))
        self.assertIn("агент поставлен", self.tool("install"))
        self.connect({"2023-11-14-22-13-20.fit": activity(list(range(0, 100, 5)), metres=2110)})
        self.tool("run", "--quiet")
        self.assertEqual(self.sent, [("inReach: новых треков — 1", "14.11.2023 22:13 — 2,1 км")])
        self.assertIn("агент:    ", self.tool("status"))
        self.assertIn("agent installed", self.tool("install", "--lang", "en"))

    def test_a_problem_said_in_one_language_is_known_in_the_other(self):
        device = self.connect({"2023-11-14-22-13-20.fit": activity([0, 5, 10])})
        real = cli.sync.os.listdir

        def refuse(path):
            if path == device:
                raise PermissionError(1, "no")
            return real(path)

        with mock.patch.object(cli.sync.os, "listdir", refuse):
            self.tool("run", "--quiet")
            self.tool("install", "--lang", "ru")
            self.assertIn("Нет доступа к диску прибора", self.tool("status"))
            self.tool("run", "--quiet")
        self.assertEqual(len(self.sent), 1)

    def test_every_kept_problem_is_retold_both_ways(self):
        values = {"name": "2023-11-14-22-13-20", "why": "No space left on device"}
        for key in i18n.PROBLEMS:
            with self.subTest(key):
                en, ru = (text.format(**values) for text in i18n.TEXTS[key])
                i18n.use("ru")
                self.assertEqual((i18n.retell(en), i18n.retell(ru)), (ru, ru))
                i18n.use("en")
                self.assertEqual((i18n.retell(en), i18n.retell(ru)), (en, en))
        self.assertEqual(i18n.retell("something else"), "something else")

    def test_a_file_that_is_no_recording_is_named_in_russian(self):
        i18n.save(self.cfg, "ru")
        self.connect({"2023-11-14-22-13-20.fit": b"not a track"})
        self.tool("run", "--quiet")
        self.assertIn("не читается: не файл FIT", self.tool("status"))

    def test_russian_sums_up_many_tracks_as_before(self):
        i18n.save(self.cfg, "ru")
        self.connect(
            {f"2023-11-{d:02}-10-00-00.fit": activity(list(range(0, 12000, 600)), metres=1000) for d in range(1, 6)}
        )
        self.tool("run", "--quiet")
        title, text = self.sent[0]
        self.assertEqual(title, "inReach: новых треков — 5")
        self.assertEqual(
            text.split("\n"),
            ["01.11.2023 – 05.11.2023, всего 5,0 км", "⚠️ Редкие треки: 01.11, 02.11, 03.11, 04.11, 05.11"],
        )
