import contextlib
import functools
import io
import os
import plistlib
from pathlib import Path
from unittest import mock

from inreach_usb import cli, launchd, notify, sync
from inreach_usb.i18n import t
from tests.helpers import DeviceCase, activity

A, B = "2023-11-14-22-13-20", "2023-12-01-08-00-00"
DENSE = list(range(0, 100, 5))


def snapshot(folder: Path) -> dict:
    return {
        str(p): (p.stat().st_mtime_ns, p.stat().st_mode, p.read_bytes() if p.is_file() else None)
        for p in sorted(folder.rglob("*"))
    }


class Sync(DeviceCase):
    def setUp(self):
        super().setUp()
        self.sent, self.shown = [], True
        self.opened = []
        for name, stub in {
            "send": lambda *said: self.sent.append(said) or self.shown,
            "reveal": lambda path: self.opened.append(path.name) or True,
        }.items():
            patch = mock.patch.object(notify, name, stub)
            patch.start()
            self.addCleanup(patch.stop)

    def run_tool(self, *args: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = cli.main(list(args) or ["run", "--quiet"], self.cfg)
        self.out = out.getvalue()
        return code

    def files(self) -> list[str]:
        return sorted(str(p.relative_to(self.cfg.tracks)) for p in self.cfg.tracks.rglob("*") if p.is_file())

    def test_no_device_leaves_nothing_behind(self):
        self.assertEqual(self.run_tool(), 0)
        self.connect({}, volume="OTHER")
        self.assertEqual(self.run_tool(), 0)
        self.assertEqual((self.out, self.sent, list(self.cfg.home.iterdir())), ("", [], []))

    def test_new_tracks_then_nothing_twice(self):
        device = self.connect({f"{A}.fit": activity(DENSE, metres=2110), "._x.fit": b"x", "notes.txt": b"x"})
        self.assertEqual(self.run_tool(), 0)
        self.assertEqual(self.files(), [f"{A}.gpx", f"fit/{A}.fit"])
        self.assertEqual(self.sent, [("inReach: new tracks: 1", "2023-11-14 22:13 — 2.1 km")])
        self.assertEqual((self.cfg.originals / f"{A}.fit").read_bytes(), (device / f"{A}.fit").read_bytes())
        before = snapshot(self.cfg.tracks)
        # the same connection, another disk mounted: silence
        self.run_tool()
        self.assertEqual(len(self.sent), 1)
        # connected again: one line, no files
        os.utime(self.cfg.volumes / "GARMIN", (1, 1))
        self.run_tool()
        self.run_tool()
        self.assertEqual(self.sent[1:], [("inReach: no new tracks", "Everything is already in ~/inReach-tracks")])
        self.assertEqual(snapshot(self.cfg.tracks), before)

    def test_folder_opens_on_the_newest_new_track_and_only_then(self):
        self.connect({f"{A}.fit": activity(DENSE), f"{B}.fit": activity(DENSE)})
        self.run_tool()
        self.assertEqual(self.opened, [f"{max(A, B)}.gpx"])
        os.utime(self.cfg.volumes / "GARMIN", (1, 1))
        self.run_tool()  # nothing new
        self.connect({f"{A}.fit": activity([*DENSE, 100, 105])})
        self.run_tool()  # an old recording has grown
        self.assertEqual(len(self.opened), 1)

    def test_folder_that_did_not_open_does_not_silence_the_notification(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(notify, "reveal", lambda path: False):
            self.run_tool()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("the folder with the tracks did not open", self.out)

    def test_device_is_only_read(self):
        self.connect({f"{A}.fit": activity(DENSE), f"{B}.fit": b"broken"})
        before = snapshot(self.cfg.volumes)
        self.run_tool()
        self.assertEqual(snapshot(self.cfg.volumes), before)

    def test_longer_recording_replaces_the_copy_and_keeps_the_old_one(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.run_tool()
        self.connect({f"{A}.fit": activity([*DENSE, 100, 105])})
        self.run_tool()
        self.assertEqual(self.sent[-1][0], "inReach: updated: 1")
        self.assertEqual((self.cfg.tracks / f"{A}.gpx").read_text().count("<trkpt"), len(DENSE) + 2)
        old = list((self.cfg.originals / "replaced").iterdir())
        self.assertEqual([p.read_bytes() for p in old], [activity(DENSE)])

    def test_damaged_file_never_replaces_a_good_copy(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.run_tool()
        before = snapshot(self.cfg.tracks)
        self.connect({f"{A}.fit": activity(DENSE)[:-20]})
        self.assertEqual(self.run_tool(), 1)
        self.assertEqual(snapshot(self.cfg.tracks), before)
        self.assertIn("the earlier copy is kept", self.sent[-1][1])

    def test_copy_that_differs_is_thrown_away(self):
        device = self.connect({f"{A}.fit": activity(DENSE)})
        real, reads = Path.read_bytes, []

        def unstable(path):
            if path.parent == device:
                reads.append(path)
                return real(path) + b"x" * len(reads)
            return real(path)

        with mock.patch.object(Path, "read_bytes", unstable):
            self.assertEqual(self.run_tool(), 1)
        self.assertEqual(self.files(), [])
        self.assertIn("did not match", self.sent[0][1])

    def test_cable_pulled_out_halfway(self):
        device = self.connect({f"{A}.fit": activity(DENSE), f"{B}.fit": activity(DENSE)})
        real = Path.read_bytes

        def gone(path):
            if path == device / f"{B}.fit":
                raise OSError(6, "Device not configured")
            return real(path)

        with mock.patch.object(Path, "read_bytes", gone):
            self.assertEqual(self.run_tool(), 1)
        self.assertEqual(self.files(), [f"{A}.gpx", f"fit/{A}.fit"])
        title, text = self.sent[0]
        self.assertEqual(title, "inReach: new tracks: 1")
        self.assertIn("copying was interrupted", text)
        # the next connection brings the rest
        self.assertEqual(self.run_tool(), 0)
        self.assertIn(f"{B}.gpx", self.files())

    def test_no_permission_says_where_to_allow(self):
        device = self.connect({f"{A}.fit": activity(DENSE)})
        real = {"listdir": os.listdir, "stat": os.stat}
        for closed in (("listdir",), ("listdir", "stat")):

            def refuse(path, *args, name, **kw):
                if path == device:
                    raise PermissionError(1, "no")
                return real[name](path, *args, **kw)

            with self.subTest(closed), contextlib.ExitStack() as patches:
                for name in closed:
                    patches.enter_context(mock.patch.object(sync.os, name, functools.partial(refuse, name=name)))
                self.assertEqual(self.run_tool(), 1)
        self.assertEqual(self.sent[0], ("inReach: could not copy the tracks", f"⚠️ {t('no_access')}"))

    def test_refusal_on_the_second_volume_name_is_said_at_every_connection(self):
        device = self.connect({f"{A}.fit": activity(DENSE)}, volume="GARMIN 1")
        real = {"listdir": os.listdir, "stat": os.stat}

        def refuse(path, *args, name, **kw):
            if path == device or (blind and path == device.parent.parent):
                raise PermissionError(1, "no")
            return real[name](path, *args, **kw)

        with contextlib.ExitStack() as patches:
            for name in real:
                patches.enter_context(mock.patch.object(sync.os, name, functools.partial(refuse, name=name)))
            blind = False
            self.run_tool()
            self.run_tool()
            self.assertEqual(len(self.sent), 1)
            os.utime(self.cfg.volumes / "GARMIN 1", (1, 1))
            self.run_tool()
            self.assertEqual(len(self.sent), 2)
            blind = True  # the connection cannot be told apart: better twice than never
            self.run_tool()
            self.run_tool()
        self.assertEqual(self.sent, [("inReach: could not copy the tracks", f"⚠️ {t('no_access')}")] * 4)

    def test_broken_recording_is_said_once_and_stays_in_status(self):
        self.connect({f"{A}.fit": activity(DENSE)[:-20], f"{B}.fit": b"not a track"})
        self.assertEqual(self.run_tool(), 1)
        self.run_tool()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("cut short", self.sent[0][1])
        with mock.patch.object(launchd, "loaded", lambda: True):
            self.run_tool("status")
        self.assertIn("cut short", self.out)
        self.assertIn("cannot be read", self.out)

    def test_notification_that_failed_is_repeated(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.shown = False
        self.run_tool()
        self.shown = True
        self.run_tool()
        self.run_tool()
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[0], self.sent[1])

    def test_run_stopped_while_the_notification_is_shown(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(notify, "send", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_tool()
        self.run_tool()
        self.assertEqual(self.sent[0][0], "inReach: new tracks: 1")

    def test_full_disk_does_not_silence_the_notification(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(cli.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.run_tool(), 1)
        self.assertIn("copying was interrupted", self.sent[0][1])
        with mock.patch.object(cli, "save_state", lambda *a: False):
            self.assertEqual(self.run_tool(), 1)
        self.assertEqual(self.sent[1][0], "inReach: new tracks: 1")
        self.assertIn("the state was not saved", self.sent[1][1])

    def test_log_that_cannot_be_written_does_not_silence_the_notification(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch("builtins.print", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.run_tool(), 0)
        self.assertEqual(self.sent[0][0], "inReach: new tracks: 1")

    def test_run_stopped_by_hand_does_not_clear_the_last_refusal(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(sync, "pull", side_effect=PermissionError(1, "no")):
            self.run_tool()
        before = cli.load_state(self.cfg)
        with mock.patch.object(sync, "pull", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_tool()
        self.assertEqual(cli.load_state(self.cfg)["problems"], [t("no_access")])
        self.assertEqual(cli.load_state(self.cfg)["last_run"], before["last_run"])

    def test_refusal_is_in_status_until_it_is_gone(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.shown = False  # even when the notification did not come up
        real = os.listdir

        def refuse(path):
            if path == self.cfg.volumes / "GARMIN/GARMIN/Activities":
                raise PermissionError(1, "no")
            return real(path)

        def status():
            with mock.patch.object(launchd, "loaded", lambda: True):
                self.run_tool("status")
            return self.out

        with mock.patch.object(sync.os, "listdir", refuse):
            self.run_tool()
            self.assertIn(t("no_access"), status())
            self.shown = True
            self.run_tool()
            # asked by hand again, with the refusal already announced: the reason, not "nothing new"
            self.run_tool("run")
            self.assertIn(t("no_access"), self.out)
            self.assertNotIn("no new tracks", self.out)
        self.run_tool()
        self.assertNotIn(t("no_access"), status())

    def test_gpx_that_was_not_written(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        with mock.patch.object(sync, "convert", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.run_tool(), 1)
        self.assertEqual(self.sent[0][0], "inReach: new tracks: 1")
        self.assertIn("the GPX was not written", self.sent[0][1])
        self.assertEqual(self.run_tool(), 0)
        self.assertIn(f"{A}.gpx", self.files())

    def test_missing_gpx_is_made_again(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.run_tool()
        (self.cfg.tracks / f"{A}.gpx").unlink()
        self.run_tool()
        self.assertIn(f"{A}.gpx", self.files())
        self.assertEqual(len(self.sent), 1)

    def test_second_volume_name(self):
        self.connect({f"{A}.fit": activity(DENSE)}, volume="GARMIN 1")
        self.run_tool()
        self.assertEqual(len(self.sent), 1)

    def test_sparse_track_is_a_line_of_its_own(self):
        self.connect({f"{A}.fit": activity(list(range(0, 12000, 600)))})
        self.run_tool()
        lines = self.sent[0][1].split("\n")
        self.assertEqual(lines[1], "⚠️ Sparse track: 100% of the way is straight lines between points")

    def test_many_tracks_fit_in_one_line(self):
        names = [f"2023-11-{d:02}-10-00-00.fit" for d in range(1, 6)]
        self.connect({n: activity(DENSE, metres=1000) for n in names})
        self.run_tool()
        self.assertEqual(self.sent[0], ("inReach: new tracks: 5", "2023-11-01 – 2023-11-05, 5.0 km in all"))

    def test_recording_without_positions(self):
        self.connect({f"{A}.fit": activity([])})
        self.run_tool()
        self.assertEqual(self.files(), [f"fit/{A}.fit"])
        self.assertIn("no positions", self.sent[0][1])

    def test_convert_and_status(self):
        self.connect({f"{A}.fit": activity([0, 5, 90000])})
        self.run_tool()
        (self.cfg.tracks / f"{A}.gpx").write_text("old")
        self.assertEqual(self.run_tool("convert"), 0)
        self.assertEqual((self.cfg.tracks / f"{A}.gpx").read_text().count("<trkseg>"), 2)
        with mock.patch.object(launchd, "loaded", lambda: False):
            self.assertEqual(self.run_tool("status"), 1)
        self.assertIn("not installed", self.out)
        self.assertIn("device:      connected", self.out)
        self.assertIn("parts 2", self.out)

    def test_output_holds_no_position(self):
        self.connect({f"{A}.fit": activity(DENSE)})
        self.run_tool()
        printed = self.out + (self.cfg.state_dir / "state.json").read_text()
        for secret in ("-40.0", "-39.9", "-120"):
            self.assertNotIn(secret, printed)


class Agent(DeviceCase):
    def test_install_and_uninstall(self):
        calls = []

        def launchctl(*args):
            calls.append(args[0])
            return mock.Mock(returncode=0, stderr="")

        with mock.patch.object(launchd, "_launchctl", launchctl):
            launchd.install(self.cfg)
            launchd.install(self.cfg)
            with launchd.plist_path(self.cfg).open("rb") as fh:
                plist = plistlib.load(fh)
            self.assertTrue(plist["StartOnMount"])
            self.assertEqual(plist["ProgramArguments"], [str(launchd.SCRIPT), "run", "--quiet"])
            self.assertEqual(launchd.link_path(self.cfg).resolve(), launchd.SCRIPT.resolve())
            self.assertTrue(launchd.uninstall(self.cfg))
            self.assertFalse(launchd.uninstall(self.cfg))
        self.assertFalse(launchd.plist_path(self.cfg).exists())
        self.assertFalse(launchd.link_path(self.cfg).is_symlink())
        self.assertEqual(calls[:4], ["bootout", "bootstrap", "bootout", "bootstrap"])

    def install(self, refusals):
        """install() with a launchctl that refuses the first bootstraps; no real sleep."""
        self.calls = []

        def launchctl(*args):
            self.calls.append(args[0])
            refused = args[0] == "bootstrap" and self.calls.count("bootstrap") <= refusals
            return mock.Mock(returncode=5 if refused else 0, stderr="Bootstrap failed: 5\n" if refused else "")

        with (
            mock.patch.object(launchd, "_launchctl", launchctl),
            mock.patch.object(launchd.time, "sleep") as sleep,
        ):
            try:
                launchd.install(self.cfg)
            finally:
                self.slept = sleep.call_args_list

    def test_install_tries_again_while_the_old_job_is_going(self):
        self.install(refusals=2)
        self.assertEqual(self.calls, ["bootout", "bootstrap", "bootstrap", "bootstrap"])
        self.assertEqual(self.slept, [mock.call(0.5)] * 2)

    def test_install_fails_with_the_reason_when_launchd_never_takes_the_job(self):
        with self.assertRaises(SystemExit) as failed:
            self.install(refusals=99)
        self.assertEqual(self.calls.count("bootstrap"), 20)
        self.assertIn("Bootstrap failed: 5", str(failed.exception))

    def test_folder_opens_with_the_track_selected_or_without_it(self):
        self.cfg.tracks.mkdir()
        made = self.cfg.tracks / f"{A}.gpx"
        with mock.patch.object(notify.subprocess, "run") as run:
            run.return_value.returncode = 0
            notify.reveal(made)  # the GPX could not be made
            made.touch()
            self.assertTrue(notify.reveal(made))
        folder, selected = (call.args[0] for call in run.call_args_list)
        self.assertEqual(folder, ["/usr/bin/open", str(self.cfg.tracks)])
        self.assertEqual(selected, ["/usr/bin/open", "-R", str(made)])

    def test_notification_text_is_an_argument_not_a_script(self):
        with mock.patch.object(notify.subprocess, "run") as run:
            run.return_value.returncode = 0
            notify.send("t", 'x" & do shell script "id')
        command = run.call_args.args[0]
        self.assertEqual(command[2], notify.SCRIPT)
        self.assertEqual(command[3], 'x" & do shell script "id')
