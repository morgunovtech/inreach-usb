"""Telegram here is a server on this machine: what reaches it is what would have gone out."""

import contextlib
import email
import fcntl
import io
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from inreach_usb import cli, i18n, launchd, notify, telegram
from tests.helpers import DeviceCase, activity

A, B = "2023-11-14-22-13-20", "2023-12-01-08-00-00"
DENSE = list(range(0, 100, 5))
TOKEN = "123456:AAmade-up_token_of_the_right_length_0"
CHAT = 111


class Server(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        kind = self.headers["Content-Type"]
        parts = []
        if kind.startswith("multipart/"):
            if b"Content-Disposition" not in body:  # as the real one does with a form without fields
                self.send_response(400)
                self.end_headers()
                return
            parts = email.message_from_bytes(f"Content-Type: {kind}\r\n\r\n".encode() + body).get_payload()
        fields = {x.get_param("name", header="content-disposition"): x for x in parts}
        told = {k: x.get_payload(decode=True).decode() for k, x in fields.items()}
        token, method = self.path.removeprefix("/bot").rsplit("/", 1)
        name = fields["document"].get_filename() if "document" in fields else None
        self.server.calls.append((token, method, told, name))
        answers = self.server.answers.get(method, [])
        status, answer = (
            answers.pop(0) if answers else (200, {"ok": True, "result": self.server.results.get(method, {})})
        )
        self.send_response(status)
        self.end_headers()
        self.wfile.write(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

    def log_message(self, *_):
        pass


class Sending(DeviceCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.use, "en")
        self.server = HTTPServer(("127.0.0.1", 0), Server)
        self.server.calls, self.server.answers = [], {}
        self.server.results = {"getMe": {"username": "made_up_bot"}, "getChat": {"id": CHAT, "type": "private"}}
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.said, self.agents = [], []
        for target, name, stub in (
            (telegram, "API", f"http://127.0.0.1:{self.server.server_port}"),
            (notify, "send", lambda *said: self.said.append(said) or True),
            (notify, "reveal", lambda path: True),
            (launchd, "install", lambda cfg: self.agents.append(launchd.build(cfg))),
            (launchd, "loaded", lambda: True),
        ):
            patch = mock.patch.object(target, name, stub)
            patch.start()
            self.addCleanup(patch.stop)

    def tool(self, *args: str, typed: str = "") -> int:
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            mock.patch("sys.stdin", io.StringIO(typed)),
        ):
            code = cli.main(list(args) or ["run", "--quiet"], self.cfg)
        self.out = out.getvalue()
        return code

    def on(self) -> None:
        self.assertEqual(self.tool("telegram", "on", "--chat", str(CHAT), typed=f"{TOKEN}\n"), 0)
        self.server.calls.clear()

    def files(self) -> list[tuple[str, str]]:
        return [(name, told["caption"]) for _, method, told, name in self.server.calls if method == "sendDocument"]

    def test_off_until_it_is_turned_on(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.assertEqual(self.tool(), 0)
        self.assertEqual(self.server.calls, [])
        self.assertNotIn("unsent", cli.load_state(self.cfg))
        self.tool("status")
        self.assertIn("telegram:    off", self.out)

    def test_tracks_from_before_stay_here_a_new_one_goes_once(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.tool()
        self.on()
        self.tool()
        self.assertEqual(self.files(), [])
        self.connect({f"{B}.fit": activity(DENSE, metres=14300)})
        self.assertEqual(self.tool(), 0)
        self.tool()
        [(token, method, told, name)] = self.server.calls
        self.assertEqual((token, method, name, told["chat_id"]), (TOKEN, "sendDocument", f"{B}.gpx", str(CHAT)))
        self.assertEqual(told["document"], (self.cfg.tracks / f"{B}.gpx").read_text())
        self.assertRegex(told["caption"], r"^🥾 Detailed track 2023-11-1\d, \d\d:\d\d–\d\d:\d\d · 14\.3 km$")

    def test_the_caption_in_russian_and_a_sparse_track(self):
        self.on()
        i18n.save(self.cfg, "ru")
        self.connect({f"{A}.fit": activity(list(range(0, 12000, 600)), metres=2110)})
        self.tool()
        [(_, caption)] = self.files()
        first, second = caption.split("\n")
        self.assertRegex(first, r"^🥾 Подробный маршрут .*2023.* · 2,1 км$")
        self.assertEqual(second, "⚠️ Редкий трек: 100% пути — прямые линии между точками")

    def test_a_recording_that_has_grown_is_sent_again_as_updated(self):
        self.on()
        self.connect({f"{A}.fit": activity(DENSE)})
        self.tool()
        self.connect({f"{A}.fit": activity([*DENSE, 100, 105])})
        self.tool()
        first, second = (caption for _, caption in self.files())
        self.assertNotIn("Updated", first)
        self.assertEqual(second.split("\n")[1:], ["Updated: the recording on the device has changed"])

    def test_no_internet_the_track_goes_later_without_the_device(self):
        self.on()
        device = self.connect({f"{A}.fit": activity(DENSE), f"{B}.fit": activity(DENSE)})
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.assertEqual(self.tool(), 0)
        self.assertEqual([title for title, _ in self.said], ["inReach: new tracks: 2"])
        self.tool("status")
        self.assertIn(f"not sent:    {A}, {B}", self.out)
        device.parent.parent.rename(self.cfg.home / "away")
        self.tool()
        self.tool()
        self.assertEqual([name for name, _ in self.files()], [f"{A}.gpx", f"{B}.gpx"])

    def test_telegram_is_busy_or_answers_with_a_web_page_what_went_out_is_not_repeated(self):
        self.on()
        busy = (429, {"ok": False, "description": "Too Many Requests"})
        self.server.answers["sendDocument"] = [
            (200, {"ok": True, "result": {}}),
            busy,
            (502, b"<html>"),
            (200, b"<html>"),
        ]
        self.connect({f"{A}.fit": activity(DENSE), f"{B}.fit": activity(DENSE)})
        for _ in range(5):
            self.assertEqual(self.tool(), 0)
        self.assertEqual([name for name, _ in self.files()], [f"{A}.gpx"] + [f"{B}.gpx"] * 4)
        self.assertEqual(len(self.said), 1)

    def test_a_refusal_is_told_once_and_the_track_waits(self):
        self.on()
        refused = (401, {"ok": False, "description": "Unauthorized"})
        self.server.answers["sendDocument"] = [refused, refused]
        self.connect({f"{A}.fit": activity(DENSE)})
        self.assertEqual(self.tool(), 1)
        self.assertEqual(self.tool(), 1)
        self.assertEqual(self.said[1:], [("inReach: Telegram did not take the track", "⚠️ Unauthorized")])
        self.tool("status")
        self.assertIn("Unauthorized", self.out)
        self.on()
        self.tool()
        self.tool("status")
        self.assertNotIn("Unauthorized", self.out)
        self.assertEqual(len(self.files()), 1)

    def test_a_refusal_that_was_not_shown_is_told_again(self):
        self.on()
        self.server.answers["sendDocument"] = [(403, {"ok": False, "description": "Forbidden"})] * 3
        self.connect({f"{A}.fit": activity(DENSE)})
        self.tool()
        state = cli.load_state(self.cfg)
        state["refused"]["told"] = False  # as after a notification macOS did not show
        cli.save_state(self.cfg, state)
        self.tool()
        self.tool()
        self.assertEqual(len([title for title, _ in self.said if "Telegram" in title]), 2)

    def test_the_token_is_gone_from_the_keychain(self):
        self.on()
        self.keychain.token = None
        self.connect({f"{A}.fit": activity(DENSE)})
        self.assertEqual(self.tool(), 1)
        self.assertIn("inreach-usb telegram on", self.said[1][1])
        self.assertEqual(self.server.calls, [])

    def test_a_locked_keychain_is_a_reason_to_wait(self):
        self.on()
        self.keychain.broken = True
        self.connect({f"{A}.fit": activity(DENSE)})
        self.assertEqual(self.tool(), 0)
        self.assertEqual(len(self.said), 1)
        self.keychain.broken = False
        self.tool()
        self.assertEqual(len(self.files()), 1)

    def test_nothing_to_send_in_a_recording_without_positions_a_wrong_one_or_a_removed_one(self):
        self.on()
        device = self.connect({f"{A}.fit": activity([]), f"{B}.fit": b"not a track", "gone.fit": activity(DENSE)})
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.tool()
        device.parent.parent.rename(self.cfg.home / "away")
        (self.cfg.originals / "gone.fit").unlink()
        self.tool()
        self.assertEqual(self.files(), [])
        self.assertEqual(cli.load_state(self.cfg)["unsent"], {})

    def test_a_full_disk_does_not_make_the_same_track_go_out_again_and_again(self):
        self.on()
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.tool()
        with mock.patch.object(cli, "save_state", lambda cfg, state: False):
            self.assertEqual(self.tool(), 1)
            self.assertEqual(self.tool(), 1)
        self.assertEqual(self.files(), [])

    def test_a_track_that_could_not_be_queued_is_not_copied_yet_and_goes_next_time(self):
        self.on()
        self.connect({f"{A}.fit": activity(DENSE), f"{B}.fit": activity(DENSE)})
        with mock.patch.object(cli, "save_state", lambda cfg, state: False):
            self.assertEqual(self.tool(), 1)
        self.assertEqual(list(self.cfg.originals.iterdir()), [])
        self.assertEqual(self.said[0][1].count("free space"), 1)
        self.assertEqual(self.tool(), 0)
        self.assertEqual([name for name, _ in self.files()], [f"{A}.gpx", f"{B}.gpx"])

    def test_the_queue_is_on_the_disk_before_the_copy_is_in_its_place(self):
        self.on()
        self.connect({f"{A}.fit": activity(DENSE)})
        real, seen = cli.sync.os.replace, []

        def replace(source, target):
            if str(target).endswith(f"{A}.fit"):  # a run killed here or later has lost nothing
                seen.append(cli.load_state(self.cfg).get("unsent"))
            real(source, target)

        with mock.patch.object(cli.sync.os, "replace", replace):
            self.tool()
        [queue] = seen
        self.assertEqual((list(queue), queue[A]["kind"]), ([A], "new"))

    def test_a_replacement_that_failed_does_not_send_the_old_recording(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.tool()
        self.on()
        self.connect({f"{A}.fit": activity([*DENSE, 100, 105], metres=9900)})
        with mock.patch.object(cli.sync, "_keep", side_effect=OSError(13, "Permission denied")):
            self.tool()
        self.tool("status")
        self.assertIn(f"not sent:    {A}", self.out)
        self.assertEqual(self.files(), [])
        self.tool()
        [(_, caption)] = self.files()
        self.assertIn("9.9 km", caption)

    def test_a_failed_replacement_does_not_hold_back_the_version_that_waited(self):
        self.on()
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.tool()
        self.connect({f"{A}.fit": activity([*DENSE, 100, 105], metres=9900)})
        with mock.patch.object(cli.sync, "_keep", side_effect=OSError(13, "Permission denied")):
            self.tool()
        [(_, first)] = self.files()
        self.assertNotIn("9.9 km", first)
        self.tool()
        self.assertIn("9.9 km", self.files()[1][1])
        self.tool()
        self.assertEqual(len(self.files()), 2)

    def test_a_copy_that_cannot_be_read_now_waits(self):
        self.on()
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.tool()
        real = cli.Path.read_bytes

        def refuse(path):
            if path.parent == self.cfg.originals:
                raise PermissionError(13, "Permission denied")
            return real(path)

        (self.cfg.volumes / "GARMIN").rename(self.cfg.home / "away")
        with mock.patch.object(cli.Path, "read_bytes", refuse):
            self.assertEqual(self.tool(), 1)
        self.assertEqual(self.files(), [])
        self.tool()
        self.assertEqual(len(self.files()), 1)

    def test_a_copy_is_made_with_a_full_disk_while_sending_is_off(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(cli, "save_state", lambda cfg, state: False):
            self.tool()
        self.assertTrue((self.cfg.originals / f"{A}.fit").exists())

    def test_a_token_that_stays_in_the_keychain_is_said_so(self):
        for command in (["telegram", "off"], ["uninstall"]):
            with self.subTest(command), mock.patch.object(launchd, "uninstall", lambda cfg: True):
                self.on()
                self.keychain.broken = True
                self.assertEqual(self.tool(*command), 1)
                self.assertIn("still in the Keychain", self.out)
                self.assertFalse(self.cfg.telegram_file.exists())
                self.keychain.broken = False

    def test_uninstall_removes_a_token_left_without_a_chat(self):
        self.on()
        self.cfg.telegram_file.unlink()
        with mock.patch.object(launchd, "uninstall", lambda cfg: True):
            self.assertEqual(self.tool("uninstall"), 0)
        self.assertIsNone(self.keychain.token)

    def test_the_schedule_changes_only_between_runs(self):
        launchd.plist_path(self.cfg).parent.mkdir(parents=True)
        launchd.plist_path(self.cfg).write_bytes(b"")
        held = []

        def install(cfg):
            with (cfg.state_dir / "lock").open("w") as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.append(True)

        with mock.patch.object(launchd, "install", install):
            self.on()
            self.tool("telegram", "off")
        self.assertEqual(held, [True, True])

    def test_a_second_turning_on_that_fails_changes_nothing_and_says_so(self):
        self.on()
        self.server.results["getChat"] = {"type": "group"}
        self.assertEqual(self.tool("telegram", "on", "--chat", "-5", typed=TOKEN), 1)
        self.assertIn("go on to the same chat as before", self.out)
        self.assertEqual(telegram.chat(self.cfg), CHAT)
        self.assertEqual(self.keychain.token, TOKEN)

    def test_a_chat_that_cannot_be_written_leaves_sending_off_and_no_token(self):
        with mock.patch.object(telegram.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.tool("telegram", "on", "--chat", str(CHAT), typed=TOKEN), 1)
        self.assertIn("free space", self.out)
        self.assertIsNone(self.keychain.token)
        self.assertIsNone(telegram.chat(self.cfg))

    def test_a_second_turning_on_that_cannot_be_written_gives_the_first_token_back(self):
        self.on()
        other = TOKEN.replace("123456", "654321")
        for name in ("write_text", "replace"):
            target = cli.Path if name == "write_text" else telegram.os
            with self.subTest(name), mock.patch.object(target, name, side_effect=OSError(28, "No space left")):
                self.assertEqual(self.tool("telegram", "on", "--chat", "222", typed=other), 1)
            self.assertIn("go on to the same chat as before", self.out)
            self.assertEqual((self.keychain.token, telegram.chat(self.cfg)), (TOKEN, CHAT))

    def test_a_keychain_that_fails_halfway_leaves_the_token_as_it_was(self):
        other = TOKEN.replace("123456", "654321")
        for before in (None, TOKEN):
            if before:
                self.on()
            real, written = self.keychain, []

            def security(*args, typed="", real=real, written=written):
                if args[0] == "-i":
                    written.append(True)
                elif args[0] == "find-generic-password" and len(written) == 1:
                    return subprocess.CompletedProcess(args, 36, "", "User interaction is not allowed.")
                return real(*args, typed=typed)

            with self.subTest(before), mock.patch.object(telegram, "_security", security):
                self.assertEqual(self.tool("telegram", "on", "--chat", "222", typed=other), 1)
            self.assertEqual(self.keychain.token, before)
            self.assertEqual(telegram.chat(self.cfg), CHAT if before else None)

    def test_a_token_that_cannot_be_read_is_not_taken_for_none(self):
        self.on()
        other = TOKEN.replace("123456", "654321")

        def security(*args, typed=""):
            if args[0] == "find-generic-password":
                return subprocess.CompletedProcess(args, 36, "", "User interaction is not allowed.")
            return self.keychain(*args, typed=typed)

        with mock.patch.object(telegram, "_security", security):
            self.assertEqual(self.tool("telegram", "on", "--chat", "222", typed=other), 1)
        self.assertEqual((self.keychain.token, telegram.chat(self.cfg)), (TOKEN, CHAT))

    def test_what_was_done_is_said_even_when_launchd_refuses(self):
        launchd.plist_path(self.cfg).parent.mkdir(parents=True)
        launchd.plist_path(self.cfg).write_bytes(b"")
        for switch, said in ((("on", "--chat", str(CHAT)), "@made_up_bot"), (("off",), "sending is off")):
            out = io.StringIO()
            with (
                self.subTest(switch),
                mock.patch.object(launchd, "install", side_effect=SystemExit("launchctl bootstrap: no")),
                mock.patch("sys.stdin", io.StringIO(TOKEN)),
                contextlib.redirect_stdout(out),
                self.assertRaises(SystemExit),
            ):
                cli.main(["telegram", *switch], self.cfg)
            self.assertIn(said, out.getvalue())

    def test_a_queue_left_by_a_full_disk_does_not_go_after_the_next_turning_on(self):
        self.on()
        device = self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.tool()
        device.parent.parent.rename(self.cfg.home / "away")
        with mock.patch.object(cli, "save_state", lambda cfg, state: False):
            self.assertEqual(self.tool("telegram", "off"), 0)
            self.assertEqual(self.tool("telegram", "on", "--chat", str(CHAT), typed=TOKEN), 1)
        self.tool("status")
        self.assertNotIn(A + "\n", self.out.split("telegram:")[1])
        self.on()
        self.tool()
        self.assertEqual(self.files(), [])

    def test_turning_on_keeps_the_token_in_the_keychain_only(self):
        self.on()
        self.assertEqual(self.keychain.token, TOKEN)
        self.assertNotIn(TOKEN, " ".join(a for args in self.keychain.arguments for a in args))
        kept = "".join(p.read_text() for p in self.cfg.state_dir.iterdir())
        self.assertNotIn(TOKEN, kept + self.out)
        self.tool("status")
        self.assertIn("telegram:    on", self.out)

    def test_the_agent_looks_in_every_half_hour_only_while_sending_is_on(self):
        launchd.plist_path(self.cfg).parent.mkdir(parents=True)
        launchd.plist_path(self.cfg).write_bytes(b"")
        self.on()
        self.tool("telegram", "off")
        self.assertEqual([a.get("StartInterval") for a in self.agents], [1800, None])

    def test_turning_on_refuses_a_group_a_wrong_token_and_a_word_that_is_no_token(self):
        for results, answers, typed in (
            ({"getChat": {"type": "supergroup"}}, {}, TOKEN),
            ({}, {"getMe": [(401, {"ok": False, "description": "Unauthorized"})]}, TOKEN),
            ({}, {}, "hello -w world"),
            ({}, {}, ""),
        ):
            with self.subTest(typed=typed, results=results):
                self.server.results |= results
                self.server.answers = answers
                self.assertEqual(self.tool("telegram", "on", "--chat", str(CHAT), typed=typed), 1)
                self.assertIsNone(self.keychain.token)
                self.assertFalse(self.cfg.telegram_file.exists())
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
            self.assertEqual(self.tool("telegram", "on", "--chat", str(CHAT), typed=TOKEN), 1)
        self.assertNotIn(TOKEN, self.out)

    def test_turning_on_without_a_chat_is_a_mistake_in_the_command(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.tool("telegram", "on", typed=TOKEN)

    def test_a_keychain_that_refuses_leaves_sending_off(self):
        self.keychain.broken = True
        self.assertEqual(self.tool("telegram", "on", "--chat", str(CHAT), typed=TOKEN), 1)
        self.assertFalse(self.cfg.telegram_file.exists())

    def test_turning_off_or_uninstalling_leaves_neither_a_token_nor_a_queue(self):
        for command in (["telegram", "off"], ["uninstall"]):
            with self.subTest(command), mock.patch.object(launchd, "uninstall", lambda cfg: True):
                self.on()
                self.connect({f"{A if command[0] == 'uninstall' else B}.fit": activity(DENSE)})
                with mock.patch.object(telegram, "API", "http://127.0.0.1:1"):
                    self.tool()
                self.assertTrue(cli.load_state(self.cfg)["unsent"])
                self.assertEqual(self.tool(*command), 0)
                self.assertIsNone(self.keychain.token)
                self.assertFalse(self.cfg.telegram_file.exists())
                self.assertNotIn("unsent", cli.load_state(self.cfg))
                self.tool()
                self.assertEqual(self.files(), [])

    def test_no_error_holds_the_token(self):
        self.on()
        self.server.answers["sendDocument"] = [(400, {"ok": False, "description": "Bad Request"}), (500, b"")]
        for address in (telegram.API, telegram.API, "http://127.0.0.1:1", "nonsense"):
            with self.subTest(address), mock.patch.object(telegram, "API", address):
                with self.assertRaises((telegram.Refused, telegram.Offline)) as caught:
                    telegram.send(TOKEN, CHAT, "a.gpx", b"x", "")
                self.assertNotIn(TOKEN, f"{caught.exception!r}")
                self.assertTrue(caught.exception.__suppress_context__ or not caught.exception.__context__)
