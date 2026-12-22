import datetime as dt
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
from urllib import request as urllib_request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Never touch the real user folder (%APPDATA%\ChurchRadio Studio) from the tests.
os.environ["CHURCHRADIO_DATA_DIR"] = tempfile.mkdtemp(prefix="churchradio-test-data-")

import audio  # noqa: E402
import numpy as np  # noqa: E402
import parakeet  # noqa: E402
import paths  # noqa: E402
import builder  # noqa: E402
import catalog  # noqa: E402
import churchyear as cy  # noqa: E402
import picker  # noqa: E402
import prelude  # noqa: E402
import servicecal as sc  # noqa: E402

D = dt.date


class ChurchYear(unittest.TestCase):
    def test_easter(self):
        self.assertEqual(cy.easter(2026), D(2026, 4, 5))
        self.assertEqual(cy.easter(2027), D(2027, 3, 28))
        self.assertEqual(cy.easter(2025), D(2025, 4, 20))

    def test_advent_start(self):
        self.assertEqual(cy.advent_start(2026), D(2026, 11, 29))
        self.assertEqual(cy.advent_start(2027), D(2027, 11, 28))
        self.assertEqual(cy.advent_start(2022), D(2022, 11, 27))  # Christmas on Sunday

    def test_seasons(self):
        cases = {
            D(2026, 11, 22): "pentecost", D(2026, 11, 29): "advent", D(2026, 12, 24): "advent",
            D(2026, 12, 25): "christmas", D(2027, 1, 5): "christmas", D(2027, 1, 6): "epiphany",
            D(2027, 2, 9): "epiphany", D(2027, 2, 10): "lent", D(2027, 3, 21): "holyweek",
            D(2027, 3, 28): "easter", D(2027, 5, 16): "pentecost", D(2026, 10, 11): "pentecost",
        }
        for date, want in cases.items():
            self.assertEqual(cy.season(date), want, date)

    def test_date_from_filename(self):
        self.assertEqual(sc.date_from_filename("BLCTrad10.11.2026 08-10.mkv"), D(2026, 10, 11))
        self.assertEqual(sc.date_from_filename("x 2026-12-06.mkv"), D(2026, 12, 6))
        self.assertIsNone(sc.date_from_filename("service.mkv"))

    def test_guess(self):
        self.assertEqual(sc.guess_seasons(r"C:\Church Songs #1\O Come O Come Emmanuel (Advent).mp3"), {"advent"})
        self.assertEqual(sc.guess_seasons("Christmas/Joy to the World.mp3"), {"christmas"})
        self.assertEqual(sc.guess_seasons("A Mighty Fortress.mp3"), set())
        self.assertEqual(sc.guess_seasons("Christmas - Silent Night.mp3"), {"christmas"})
        self.assertEqual(sc.guess_seasons("Lent_Beautiful Savior.mp3"), {"lent"})

    def test_patriotic_weekends(self):
        yes = {
            D(2026, 5, 24): "memorial", D(2026, 5, 25): "memorial",  # Memorial Day is 5/25
            D(2026, 7, 5): "independence",                          # July 4 is a Saturday
            D(2026, 11, 8): "veterans",                             # 11/11 is a Wednesday
            D(2027, 11, 14): "veterans",                            # 11/11 is a Thursday
        }
        for date, want in yes.items():
            self.assertEqual(cy.patriotic_holiday(date), want, date)
        for date in (D(2026, 5, 17), D(2026, 5, 31), D(2026, 11, 15), D(2026, 10, 11)):
            self.assertIsNone(cy.patriotic_holiday(date), date)
        self.assertIsNone(cy.patriotic_holiday(D(2026, 9, 6)))
        self.assertEqual(cy.patriotic_holiday(D(2026, 9, 6), ["labor"]), "labor")


class Catalog(unittest.TestCase):
    def test_filter(self):
        rows = {
            "a": {"file": "a", "duration": "200", "seasons": "advent", "enabled": "yes"},
            "l": {"file": "l", "duration": "200", "seasons": "lent", "enabled": "yes"},
            "g": {"file": "g", "duration": "200", "seasons": "", "enabled": "yes"},
            "off": {"file": "off", "duration": "200", "seasons": "", "enabled": "no"},
        }
        self.assertEqual({s["path"] for s in catalog.songs_for(rows, "advent")}, {"a", "g"})
        self.assertEqual({s["path"] for s in catalog.songs_for(rows, "holyweek")}, {"l", "g"})

    def test_patriotic_only_on_holiday(self):
        rows = {
            "p": {"file": "p", "duration": "200", "seasons": "patriotic", "enabled": "yes"},
            "g": {"file": "g", "duration": "200", "seasons": "", "enabled": "yes"},
        }
        self.assertEqual({s["path"] for s in catalog.songs_for(rows, "pentecost")}, {"g"})
        pool = {s["path"]: s for s in catalog.songs_for(rows, "pentecost", patriotic=True)}
        self.assertEqual(set(pool), {"p", "g"})
        self.assertTrue(pool["p"]["seasonal"])
        self.assertEqual({s["path"] for s in catalog.songs_for(rows, "pentecost")}, {"g"})

    def test_update_keeps_edits(self):
        with tempfile.TemporaryDirectory() as d:
            songs = os.path.join(d, "songs")
            os.makedirs(songs)
            for n in ("Advent Hymn.mp3", "Hymn.mp3", "notes.txt"):
                open(os.path.join(songs, n), "w").close()
            csvp = os.path.join(d, "songs.csv")
            rows = catalog.update(csvp, [songs], lambda f: 180.0, log=lambda m: None)
            self.assertEqual(len(rows), 2)
            hymn = os.path.join(songs, "Hymn.mp3")
            rows[hymn]["seasons"] = "lent"
            catalog.save(csvp, rows)
            rows = catalog.update(csvp, [songs], lambda f: 1 / 0, log=lambda m: None)
            self.assertEqual(rows[hymn]["seasons"], "lent")
            self.assertEqual(rows[hymn]["duration"], "180.0")


class SongWords(unittest.TestCase):
    """Songs with no words (instrumentals) are found once and turned off."""

    def _catalog(self, d):
        files = {}
        for name in ("Sung.mp3", "Organ.mp3", "Kept on.mp3"):
            files[name] = os.path.join(d, name)
            open(files[name], "w").close()
        rows = {f: {"file": f, "title": "", "duration": "200", "seasons": "", "enabled": "yes", "words": ""}
                for f in files.values()}
        rows[files["Kept on.mp3"]]["words"] = "0"  # checked before, turned back on by hand
        return files, rows

    def test_no_words_turned_off_once(self):
        with tempfile.TemporaryDirectory() as d:
            files, rows = self._catalog(d)
            csvp = os.path.join(d, "songs.csv")
            heard = {files["Sung.mp3"]: 40, files["Organ.mp3"]: 2}
            asked = []
            off = catalog.check_words(csvp, rows, lambda f, dur: asked.append(f) or heard[f], log=lambda m: None)
            self.assertEqual([r["file"] for r in off], [files["Organ.mp3"]])
            self.assertEqual(rows[files["Organ.mp3"]]["enabled"], "no")
            self.assertEqual(rows[files["Organ.mp3"]]["words"], "2")
            self.assertEqual(rows[files["Sung.mp3"]]["enabled"], "yes")
            self.assertEqual(rows[files["Kept on.mp3"]]["enabled"], "yes")  # never checked again
            self.assertNotIn(files["Kept on.mp3"], asked)
            saved = catalog.load(csvp)
            self.assertEqual(saved[files["Organ.mp3"]]["enabled"], "no")
            # Turned back on by hand: the next check leaves it on.
            rows[files["Organ.mp3"]]["enabled"] = "yes"
            self.assertEqual(catalog.check_words(csvp, rows, lambda f, dur: 1 / 0, log=lambda m: None), [])
            self.assertEqual(rows[files["Organ.mp3"]]["enabled"], "yes")

    def test_check_error_is_tried_again_later(self):
        with tempfile.TemporaryDirectory() as d:
            files, rows = self._catalog(d)
            lines = []
            catalog.check_words(os.path.join(d, "songs.csv"), rows, lambda f, dur: 1 / 0, log=lines.append)
            self.assertEqual(rows[files["Organ.mp3"]]["words"], "")
            self.assertEqual(rows[files["Organ.mp3"]]["enabled"], "yes")
            self.assertTrue(any("Cannot check words" in l for l in lines))

    def test_count_words_listens_in_three_places(self):
        W = lambda t, p: types.SimpleNamespace(word=t, probability=p)
        seg = types.SimpleNamespace(words=[W(" Amazing", 0.9), W(" grace", 0.8), W(" ...", 0.9), W(" la", 0.1)])
        model = mock.Mock()
        model.transcribe.side_effect = lambda *a, **k: ([seg], None)
        with mock.patch.object(prelude, "_read_audio", return_value=[0.0]) as read, \
                mock.patch.object(prelude, "_get_model", return_value=model):
            self.assertEqual(prelude.count_words("s.mp3", 240.0), 6)  # 2 sure words x 3 places
            self.assertEqual([c.args[1:] for c in read.call_args_list], [(45.0, 30.0), (105.0, 30.0), (165.0, 30.0)])
            read.reset_mock()
            prelude.count_words("short.mp3", 60.0)  # a short song is heard whole
            self.assertEqual([c.args[1:] for c in read.call_args_list], [(0.0, None)])


def _tone(path, parts):
    """Write an MP3 of (kind, seconds) parts: 'tone' or 'quiet' (digital silence)."""
    ff = audio.find_tool("ffmpeg")
    ins, labels = [], []
    for i, (kind, sec) in enumerate(parts):
        src = f"sine=f=440:d={sec}" if kind == "tone" else f"anullsrc=r=44100:cl=mono:d={sec}"
        ins += ["-f", "lavfi", "-i", src]
        labels.append(f"[{i}]")
    import subprocess
    subprocess.run([ff, "-v", "error", "-y"] + ins + ["-filter_complex",
                    "".join(labels) + f"concat=n={len(parts)}:v=0:a=1", path], check=True)


def _has_ffmpeg():
    try:
        audio.find_tool("ffmpeg")
        return True
    except RuntimeError:
        return False


class SongSilence(unittest.TestCase):
    """The silence at the start and end of songs is cut, so there is no gap between parts."""

    def test_edges_from(self):
        both = ("silence_start: 0\nsilence_end: 1.5 | silence_duration: 1.5\n"
                "silence_start: 50.2\nsilence_end: 51\nsilence_start: 118\nsilence_end: 120 | x\n")
        self.assertEqual(audio.edges_from(both, 120.0), (1.5, 2.0))
        no_eof_line = "silence_start: 0\nsilence_end: 1.5\nsilence_start: 117.5\n"  # older ffmpeg
        self.assertEqual(audio.edges_from(no_eof_line, 120.0), (1.5, 2.5))
        self.assertEqual(audio.edges_from("silence_start: 50\nsilence_end: 52\n", 120.0), (0.0, 0.0))
        self.assertEqual(audio.edges_from("", 120.0), (0.0, 0.0))
        self.assertEqual(audio.edges_from("silence_start: 0\n", 120.0), (0.0, 0.0))  # all silent

    def test_songs_for_plays_without_the_silence(self):
        rows = {"s": {"file": "s", "duration": "200", "seasons": "", "enabled": "yes",
                      "start_silence": "1.50", "end_silence": "3.00"},
                "new": {"file": "new", "duration": "100", "seasons": "", "enabled": "yes"}}
        pool = {p["path"]: p for p in catalog.songs_for(rows, "pentecost")}
        self.assertEqual((pool["s"]["duration"], pool["s"]["start"], pool["s"]["end"]), (195.5, 1.5, 197.0))
        self.assertEqual((pool["new"]["duration"], pool["new"]["start"], pool["new"]["end"]), (100.0, 0.0, None))
        raw = {p["path"]: p for p in catalog.songs_for(rows, "pentecost", trim=False)}
        self.assertEqual((raw["s"]["duration"], raw["s"]["start"], raw["s"]["end"]), (200.0, 0.0, None))

    def test_update_measures_silence_once(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "A.mp3"), "w").close()
            p, calls = os.path.join(d, "songs.csv"), []
            edges = lambda f: calls.append(f) or (0.25, 1.0)
            rows = catalog.update(p, [d], lambda f: 100.0, log=lambda m: None, get_edges=edges)
            row = rows[os.path.join(d, "A.mp3")]
            self.assertEqual((row["start_silence"], row["end_silence"]), ("0.25", "1.00"))
            catalog.update(p, [d], lambda f: 100.0, log=lambda m: None, get_edges=edges)
            self.assertEqual(len(calls), 1)

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_loudness_outline_of_a_real_file(self):
        """Quiet, tone, quiet: the numbers drawn in the window are low, high, low."""
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.mp3")
            _tone(f, [("quiet", 2), ("tone", 4), ("quiet", 2)])
            levels = audio.loudness_outline(f, buckets=80)
            self.assertEqual(len(levels), 80)
            self.assertTrue(all(0.0 <= v <= 1.0 for v in levels))
            self.assertLess(max(levels[:15] + levels[-15:]), 0.1)
            self.assertGreater(min(levels[25:55]), 0.8)
            self.assertRaises(RuntimeError, audio.loudness_outline, os.path.join(d, "missing.mp3"))
            outline, detail = audio.loudness_picture(f, buckets=80, per_second=20)  # the picture, zoomed in
            self.assertEqual(outline, levels)
            self.assertAlmostEqual(len(detail), 8 * 20, delta=4)
            self.assertLess(max(detail[:30]), 0.1)
            self.assertGreater(min(detail[50:110]), 0.8)

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_real_files_join_back_to_back(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.mp3"), os.path.join(d, "b.mp3")
            _tone(a, [("quiet", 2), ("tone", 4), ("quiet", 3)])
            _tone(b, [("quiet", 1.5), ("tone", 5), ("quiet", 2)])
            la, ta = audio.edge_silence(a)
            lb, tb = audio.edge_silence(b)
            self.assertAlmostEqual(la, 2.0, delta=0.15)
            self.assertAlmostEqual(ta, 3.0, delta=0.15)
            self.assertAlmostEqual(lb, 1.5, delta=0.15)
            self.assertAlmostEqual(tb, 2.0, delta=0.15)
            out = os.path.join(d, "out.mp3")
            length = audio.join_to_mp3([(a, la, audio.duration(a) - ta), (b, lb, audio.duration(b) - tb)],
                                       out, compression={"enabled": False})
            self.assertAlmostEqual(length, 9.0, delta=0.3)  # 4 s + 5 s, no gaps
            import subprocess
            p = subprocess.run([audio.find_tool("ffmpeg"), "-hide_banner", "-nostats", "-i", out, "-af",
                                "silencedetect=noise=-50dB:d=0.3", "-f", "null", "-"], capture_output=True, text=True)
            self.assertNotIn("silence_start", p.stderr)


class CatalogFile(unittest.TestCase):
    def test_excel_friendly_and_reads_windows_encoding(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "songs.csv")
            catalog.save(p, {"x": {"file": "x", "title": "Lo, How a Rose E\u2019er Blooming", "enabled": "yes"}})
            with open(p, "rb") as fh:
                self.assertTrue(fh.read().startswith(b"\xef\xbb\xbf"))  # Excel sees UTF-8
            self.assertEqual(catalog.load(p)["x"]["title"], "Lo, How a Rose E\u2019er Blooming")
            with open(p, "w", encoding="cp1252", newline="") as fh:  # as Excel saves it
                fh.write("file,title,duration,seasons,enabled\r\nx,Caf\u00e9 Hymn,10,,no\r\n")
            row = catalog.load(p)["x"]
            self.assertEqual(row["title"], "Caf\u00e9 Hymn")
            self.assertFalse(catalog.is_on(row))

    def test_missing_folder_keeps_its_songs(self):
        with tempfile.TemporaryDirectory() as d:
            here, gone = os.path.join(d, "here"), os.path.join(d, "unplugged")
            os.makedirs(here)
            open(os.path.join(here, "A.mp3"), "w").close()
            p = os.path.join(d, "songs.csv")
            catalog.save(p, {
                os.path.join(gone, "B.mp3"): {"file": os.path.join(gone, "B.mp3"), "title": "Kept", "duration": "9"},
                os.path.join(here, "Old.mp3"): {"file": os.path.join(here, "Old.mp3"), "duration": "9"},
            })
            rows = catalog.update(p, [here, gone], lambda f: 100.0, log=lambda m: None)
            self.assertIn(os.path.join(gone, "B.mp3"), rows)        # folder not reachable: kept
            self.assertNotIn(os.path.join(here, "Old.mp3"), rows)   # folder there, file deleted: removed
            self.assertIn(os.path.join(here, "A.mp3"), rows)


class Picker(unittest.TestCase):
    def songs(self, durs, seasonal=False):
        return [{"path": f"{'s' if seasonal else 'g'}{i}", "duration": d, "seasonal": seasonal}
                for i, d in enumerate(durs)]

    def test_fit(self):
        pool = self.songs([181, 243, 199, 305, 162, 221, 278, 190])
        chosen, total = picker.pick_songs(pool, 700, 30, seed=1)
        self.assertLessEqual(abs(total - 700), 30)

    def test_never_over(self):
        chosen, total = picker.pick_songs(self.songs([400, 500]), 300, 30, seed=1)
        self.assertEqual(chosen, [])

    def test_prefers_seasonal(self):
        pool = self.songs([200, 200, 200]) + self.songs([200, 200, 200], seasonal=True)
        chosen, _ = picker.pick_songs(pool, 600, 30, seed=3)
        self.assertTrue(all(s["seasonal"] for s in chosen))

    def test_avoids_recent(self):
        pool = self.songs([200, 200, 200, 200])
        chosen, _ = picker.pick_songs(pool, 400, 10, seed=2, recent={"g0", "g1"})
        self.assertEqual({s["path"] for s in chosen}, {"g2", "g3"})

    def test_nothing_needed(self):
        self.assertEqual(picker.pick_songs(self.songs([200]), -5), ([], 0.0))


class Overlong(unittest.TestCase):
    def test_fits_no_warning(self):
        self.assertIsNone(builder.overlong_warning(124, 3500))
        self.assertIsNone(builder.overlong_warning(124, 3476 + 30))

    def test_overlong_suggests_audacity(self):
        msg = builder.overlong_warning(124, 3590)  # 3/15/2026: 61:54
        self.assertIn("Audacity", msg)
        self.assertNotIn("service alone", msg)

    def test_service_alone_over(self):
        self.assertIn("service alone", builder.overlong_warning(124, 3700))


class Silence(unittest.TestCase):
    def test_parse_and_ranges(self):
        err = ("[silencedetect] silence_start: 10.0\n[silencedetect] silence_end: 18.0 | silence_duration: 8\n"
               "[silencedetect] silence_start: 30\n[silencedetect] silence_end: 33 | silence_duration: 3\n")
        sil = audio.parse_silences(err)
        self.assertEqual(sil, [(10.0, 18.0), (30.0, 33.0)])
        self.assertEqual(audio.keep_ranges(60, sil, 5), [(0.0, 10.5), (17.5, 60)])


class Compression(unittest.TestCase):
    def test_default_filter(self):
        f = audio.compression_filter()
        self.assertIn("acompressor=threshold=0.125893:ratio=4:", f)  # -18 dB, 4:1
        self.assertIn("makeup=1.9953", f)                             # +6 dB
        self.assertIn("alimiter=limit=0.8913", f)                     # -1 dB
        self.assertIn("level=0", f)                                   # no auto gain

    def test_settings_and_off(self):
        self.assertIn("ratio=3:", audio.compression_filter({"ratio": 3}))
        self.assertEqual(audio.compression_filter({"enabled": False}), "")


def _level_tone(path, seconds, db, freq=440):
    """Write a sine tone of seconds at db (dB on lavfi's sine, which is about -21 LUFS at 0)."""
    import subprocess
    subprocess.run([audio.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=f={freq}:d={seconds}", "-af", f"volume={db}dB", "-ac", "2", path], check=True)


class Loudness(unittest.TestCase):
    SUMMARY = """[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:         -19.4 LUFS
    Threshold: -29.6 LUFS

  Loudness range:
    LRA:         3.1 LU
"""

    def test_read_the_summary(self):
        self.assertEqual(audio.integrated_loudness(self.SUMMARY), -19.4)
        self.assertIsNone(audio.integrated_loudness(self.SUMMARY.replace("-19.4", "-70.0")))  # silence
        self.assertIsNone(audio.integrated_loudness(self.SUMMARY.replace("-19.4", "-inf")))
        self.assertIsNone(audio.integrated_loudness("no summary"))

    def test_gain_has_limits(self):
        self.assertEqual(audio.level_gain(-26.0), 6.0)
        self.assertEqual(audio.level_gain(-8.5), -11.5)
        self.assertEqual(audio.level_gain(-50.0), audio.MAX_BOOST_DB)   # a quiet part is not turned up too far
        self.assertEqual(audio.level_gain(10.0), -audio.MAX_CUT_DB)
        self.assertEqual(audio.level_gain(None), 0.0)                     # silence is left as it is

    def test_target_from_the_settings(self):
        self.assertEqual(builder.loudness_target({}), builder.LOUDNESS_LUFS)  # on unless turned off
        self.assertEqual(builder.loudness_target({"loudness_lufs": -23}), -23)
        self.assertIsNone(builder.loudness_target({"loudness_lufs": None}))
        self.assertIsNone(builder.loudness_target({"loudness_lufs": False}))
        for bad in ("loud", 0, -99, [1]):
            self.assertEqual(builder.loudness_target({"loudness_lufs": bad}), builder.LOUDNESS_LUFS)

    def test_the_filter_graph(self):
        parts = ["a.wav", ("b.wav", 1.0, 5.0)]
        old = audio._graph(parts, None, {**audio.COMPRESSION}, None, -1)
        self.assertNotIn("volume", old)
        self.assertEqual(old.count("alimiter"), 1)  # as before 1.6.0
        new = audio._graph(parts, [3.0, -2.5], {**audio.COMPRESSION}, 1.5, -1)
        self.assertIn("[0:a:0]volume=+3.00dB,", new)
        self.assertIn("asetpts=PTS-STARTPTS,volume=-2.50dB,", new)
        self.assertRegex(new, r"acompressor=[^,]+,volume=\+1\.50dB,alimiter=")
        off = audio._graph(parts, [0.0, 0.0], {**audio.COMPRESSION, "enabled": False}, 0.0, -1)
        self.assertNotIn("acompressor", off)
        self.assertIn("alimiter", off)  # the limiter stays when the compressor is off
        self.assertTrue(audio._graph(parts, None, None, None, None, measure=True).endswith("ebur128=framelog=quiet[out]"))

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_parts_come_out_equally_loud_at_the_target(self):
        with tempfile.TemporaryDirectory() as d:
            loud, quiet = os.path.join(d, "loud.wav"), os.path.join(d, "quiet.wav")
            _level_tone(loud, 20, 6)
            _level_tone(quiet, 20, -6, freq=330)
            self.assertGreater(audio.loudness(loud) - audio.loudness(quiet), 11)
            self.assertAlmostEqual(audio.loudness(loud, 5, 10), audio.loudness(loud), delta=0.5)
            for comp in ({**audio.COMPRESSION}, {**audio.COMPRESSION, "enabled": False}):
                gains = [audio.level_gain(audio.loudness(p)) for p in (loud, quiet)]
                final = -16 - audio.measure_joined([loud, quiet], gains, comp)
                out = os.path.join(d, "out.mp3")
                audio.join_to_mp3([loud, quiet], out, compression=comp, gains=gains, final_db=final)
                self.assertAlmostEqual(audio.loudness(out), -16, delta=1.0)
                self.assertAlmostEqual(audio.loudness(out, 0, 20), audio.loudness(out, 20, 40), delta=1.0)

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_build_evens_out_and_remembers_the_songs(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}):
            songs = os.path.join(d, "songs")
            os.makedirs(songs)
            svc = os.path.join(d, "service.wav")
            _level_tone(svc, 20, -9, freq=220)  # a quiet sermon
            for i, db in enumerate((6, 0, 3)):  # loud songs
                _level_tone(os.path.join(songs, f"song{i}.wav"), 95, db, freq=500 + 100 * i)
            cfg = {"intro": "", "song_folders": [songs], "output_folder": d, "target_minutes": 5,
                   "broadcast_name": "Test", "check_song_words": False, "trim_song_silence": False,
                   "loudness_lufs": -18}
            lines = []
            out = builder.build(svc, cfg=cfg, date=D(2026, 11, 15), log=lines.append,
                                start_mode="Keep start", cut_end=False)
            self.assertAlmostEqual(audio.loudness(out), -18, delta=1.0)
            self.assertAlmostEqual(audio.loudness(out, 0, 19), audio.loudness(out, 25, 110), delta=1.5)
            self.assertTrue(any("Evening out the loudness (to -18 LUFS)" in line for line in lines))
            with open(os.path.join(d, "loudness.json"), encoding="utf-8") as fh:
                self.assertEqual(len(json.load(fh)), 3)  # the songs, not the service (a temporary file)
            with mock.patch.object(audio, "loudness", wraps=audio.loudness) as measured:
                builder.build(svc, cfg=cfg, date=D(2026, 11, 15), log=lambda m: None,
                              start_mode="Keep start", cut_end=False)
            self.assertEqual(measured.call_count, 1)  # only the service: the songs were remembered


class RememberedCuts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        env = mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name})
        env.start()
        self.addCleanup(env.stop)
        self.rec = os.path.join(self.dir.name, "2026-11-15 10-28-41.mkv")
        with open(self.rec, "wb") as fh:
            fh.write(b"x" * 100)

    def test_the_same_recording_is_known_again(self):
        key = builder.recording_key(self.rec)
        moved = os.path.join(self.dir.name, "sub")
        os.makedirs(moved)
        os.replace(self.rec, os.path.join(moved, os.path.basename(self.rec)))
        self.assertEqual(builder.recording_key(os.path.join(moved, os.path.basename(self.rec))), key)  # moved
        with open(self.rec, "wb") as fh:
            fh.write(b"y" * 200)  # another recording under the same name
        self.assertNotEqual(builder.recording_key(self.rec), key)

    def test_app_cuts_only_with_the_same_settings_hand_cuts_always(self):
        cfg = {"start_phrase": "Good morning", "end_phrase": "Go now in peace", "target_minutes": 60}
        auto = builder.cut_settings(cfg, "Auto", True)
        self.assertIsNone(builder.remembered_cuts(self.rec, auto))
        self.assertTrue(builder.remember_cuts(self.rec, 542.0, 4095.5, "app", auto))
        self.assertEqual(builder.remembered_cuts(self.rec, auto)["start"], 542.0)
        self.assertEqual(builder.cut_settings({**cfg, "target_minutes": 30}, "Auto", True), auto)  # not a cut setting
        for other in (builder.cut_settings(cfg, "Keep start", True), builder.cut_settings(cfg, "Auto", False),
                      builder.cut_settings({**cfg, "end_phrase": "Go in peace"}, "Auto", True)):
            self.assertIsNone(builder.remembered_cuts(self.rec, other))  # the app would listen differently
        builder.remember_cuts(self.rec, 530.0, None, "hand")
        for settings in (auto, builder.cut_settings(cfg, "Keep start", False)):
            found = builder.remembered_cuts(self.rec, settings)
            self.assertEqual((found["start"], found["end"], found["by"]), (530.0, None, "hand"))
        self.assertIn("moved by hand", builder.remembered_text(found))

    def test_old_ones_go_and_a_spoilt_file_is_ignored(self):
        other = os.path.join(self.dir.name, "old.mkv")
        open(other, "wb").close()
        builder.remember_cuts(other, 10.0, None, "hand", today=D(2026, 6, 1))
        builder.remember_cuts(self.rec, 20.0, None, "hand", today=D(2026, 11, 15))
        self.assertIsNone(builder.remembered_cuts(other, ""))  # more than CUTS_KEEP_DAYS before
        self.assertEqual(builder.remembered_cuts(self.rec, "")["start"], 20.0)
        with open(os.path.join(self.dir.name, "cuts.json"), "w") as fh:
            fh.write("{not json")
        self.assertIsNone(builder.remembered_cuts(self.rec, ""))
        self.assertTrue(builder.remember_cuts(self.rec, 30.0, 90.0, "hand"))
        self.assertEqual(builder.remembered_cuts(self.rec, "")["end"], 90.0)
        self.assertIsNone(builder.remembered_cuts(os.path.join(self.dir.name, "gone.mkv"), ""))

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_build_does_not_listen_again(self):
        svc = os.path.join(self.dir.name, "service.wav")
        _tone(svc, [("tone", 20)])
        cfg = {"intro": "", "song_folders": [], "output_folder": self.dir.name, "target_minutes": 5,
               "broadcast_name": "Test", "loudness_lufs": None, "compression": {"enabled": False}}
        kw = {"cfg": cfg, "date": D(2026, 11, 15), "log": lambda m: None, "start_mode": "Auto", "cut_end": True}
        with mock.patch.object(builder, "find_service_start", return_value=4.0) as start, \
                mock.patch.object(builder, "find_service_end", return_value=16.0):
            out = builder.build(svc, **kw)
            self.assertAlmostEqual(audio.duration(out), 12.0, delta=0.3)
            told, lines = [], []
            builder.build(svc, **{**kw, "log": lines.append}, tell=lambda what, v: told.append(what))
            self.assertEqual(start.call_count, 1)  # the second time: the cuts from the first
            self.assertIn("remembered", told)
            self.assertTrue(any("Cuts from last time (found by listening" in line for line in lines))
            builder.build(svc, **kw, listen_again=True)
            self.assertEqual(start.call_count, 2)
            builder.remember_cuts(svc, 2.0, 18.0, "hand")  # moved in the window
            out = builder.build(svc, **{**kw, "start_mode": "Keep start"})
            self.assertEqual(start.call_count, 2)
            self.assertAlmostEqual(audio.duration(out), 16.0, delta=0.3)


class CueSheet(unittest.TestCase):
    def test_times(self):
        self.assertEqual([builder.cue_time(x) for x in (0, 59.6, 61, 3725.2, -3)],
                         ["0:00:00", "0:01:00", "0:01:01", "1:02:05", "0:00:00"])
        self.assertEqual(builder.cue_sheet_path(os.path.join("x", "St. John Radio 2026-11-15.mp3")),
                         os.path.join("x", "St. John Radio 2026-11-15 cue sheet.csv"))

    def test_lines(self):
        chosen = [{"path": "/s/Amazing Grace.mp3", "title": "Amazing Grace", "duration": 229.4},
                  {"path": "/s/In Christ Alone.mp3", "title": "", "duration": 226.0},
                  {"path": "/s/new.mp3", "title": "", "duration": 100.0}]
        rows = {"/s/Amazing Grace.mp3": {"public_domain": "yes", "pd_note": "Published 1779."},
                "/s/In Christ Alone.mp3": {"title": "In Christ Alone", "public_domain": "no",
                                           "permission": "CCLI Streaming License 123456"}}
        lines = builder.cue_rows("/r/Intro.mp3", 30.0, "/r/Service.mkv", 2862.0, chosen, rows)
        self.assertEqual([(x["Part"], x["Title"], x["Starts at"], x["Ends at"]) for x in lines],
                         [("Intro", "Intro", "0:00:00", "0:00:30"),
                          ("Service", "The service", "0:00:30", "0:48:12"),
                          ("Song", "Amazing Grace", "0:48:12", "0:52:01"),
                          ("Song", "In Christ Alone", "0:52:01", "0:55:47"),
                          ("Song", "new", "0:55:47", "0:57:27")])
        self.assertEqual([x["May broadcast"] for x in lines], ["", "", "Public domain", "Allowed", "Not looked up"])
        self.assertEqual((lines[3]["Permission"], lines[2]["Note"], lines[2]["File"]),
                         ("CCLI Streaming License 123456", "Published 1779.", "Amazing Grace.mp3"))
        no_intro = builder.cue_rows("", 0.0, "/r/Service.mkv", 60.0, [], {})
        self.assertEqual([x["Part"] for x in no_intro], ["Service"])

    def test_saved_for_excel(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x cue sheet.csv")
            lines = builder.cue_rows("", 0.0, "Service.wav", 60.0,
                                     [{"path": "Café.mp3", "title": "Café – Hymn", "duration": 10.0}], {})
            builder.write_cue_sheet(path, lines)
            with open(path, "rb") as fh:
                self.assertTrue(fh.read().startswith(b"\xef\xbb\xbf"))  # Excel reads it as UTF-8
            import csv as _csv
            with open(path, newline="", encoding="utf-8-sig") as fh:
                back = list(_csv.DictReader(fh))
            self.assertEqual((back[1]["Title"], list(back[0])), ("Café – Hymn", builder.CUE_FIELDS))
            self.assertEqual(sorted(os.listdir(d)), ["x cue sheet.csv"])

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_build_saves_it_unless_turned_off(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}):
            songs = os.path.join(d, "songs")
            os.makedirs(songs)
            svc = os.path.join(d, "service.wav")
            _level_tone(svc, 20, 0)
            for i in range(3):
                _level_tone(os.path.join(songs, f"song{i}.wav"), 95, 0, freq=500 + 100 * i)
            cfg = {"intro": "", "song_folders": [songs], "output_folder": d, "target_minutes": 5,
                   "broadcast_name": "Test", "check_song_words": False, "trim_song_silence": False,
                   "loudness_lufs": None, "compression": {"enabled": False}}
            out = builder.build(svc, cfg=cfg, date=D(2026, 11, 15), log=lambda m: None,
                                start_mode="Keep start", cut_end=False)
            import csv as _csv
            with open(builder.cue_sheet_path(out), newline="", encoding="utf-8-sig") as fh:
                lines = list(_csv.DictReader(fh))
            self.assertEqual([x["Part"] for x in lines], ["Service", "Song", "Song", "Song"])
            self.assertEqual((lines[0]["File"], lines[1]["Starts at"], lines[-1]["May broadcast"]),
                             ("service.wav", "0:00:20", "Not looked up"))
            self.assertAlmostEqual(audio.duration(out), 305, delta=1)
            self.assertEqual(lines[-1]["Ends at"], "0:05:05")  # the times match the MP3
            os.remove(builder.cue_sheet_path(out))
            builder.build(svc, cfg={**cfg, "cue_sheet": False}, date=D(2026, 11, 15), log=lambda m: None,
                          start_mode="Keep start", cut_end=False)
            self.assertFalse(os.path.exists(builder.cue_sheet_path(out)))


class Prelude(unittest.TestCase):
    def test_phrase(self):
        words = [("Look", 1.0), (" Good", 330.0), (" morning,", 330.1), ("good", 400.0), ("morning", 400.2)]
        self.assertEqual(prelude.match_phrase(words, "Good morning"), 330.0)
        self.assertEqual(prelude.match_phrase([("so", 1.0), ("Goodmorning.", 2.0)], "Good morning"), 2.0)
        self.assertIsNone(prelude.match_phrase([("good", 1.0), ("job", 1.2)], "Good morning"))

    def _analyse(self, words, **kw):
        W = lambda t, a, p: types.SimpleNamespace(word=t, start=a, end=a + 0.4, probability=p)
        segs = [types.SimpleNamespace(words=[W(*w) for w in words])]
        model = mock.Mock()
        model.transcribe.return_value = (iter(segs), None)
        lines = []
        with mock.patch.object(prelude, "_read_audio", return_value=[0.0]), \
                mock.patch.object(prelude, "_get_model", return_value=model):
            gm, _, before = prelude.analyse("x.mkv", "Good morning", log=lines.append, **kw)
        return gm, before, [l for l in lines if "heard #" in l], lines

    def test_analyse_skips_unsure_chatter_and_uses_the_pastor(self):
        # 11/1/2026: chatter + bells at 5:09 were heard as "Good morning"; the pastor's is at 5:22.
        gm, before, hits, _ = self._analyse([(" Good", 309.0, 0.5), (" morning", 309.4, 0.5), (" Welcome", 312.0, 0.9),
                                             (" Good", 322.0, 0.95), (" morning", 322.4, 0.95),
                                             (" Later", 900.0, 0.9)])
        self.assertEqual(gm, 322.0)
        self.assertEqual([w[0] for w in before], [" Good", " morning", " Welcome"])
        self.assertEqual(len(hits), 2)
        self.assertIn("#1 at 5:09 (sure 50%, skipped, less than 75% sure)", hits[0])
        self.assertIn("#2 at 5:22 (sure 95%, USED)", hits[1])

    def test_analyse_sure_first_hit_is_used(self):
        gm, _, hits, _ = self._analyse([(" Good", 309.0, 0.9), (" morning", 309.4, 0.9),
                                        (" Good", 322.0, 0.95), (" morning", 322.4, 0.95)])
        self.assertEqual(gm, 309.0)
        self.assertIn("USED", hits[0])
        self.assertIn("not used", hits[1])

    def test_analyse_never_jumps_past_the_skip_window(self):
        # An unsure first hit, then a sure one 10 min later (children's sermon): keep the first.
        gm, _, _, lines = self._analyse([(" Good", 309.0, 0.5), (" morning", 309.4, 0.5),
                                         (" Good", 909.0, 0.95), (" morning", 909.4, 0.95)])
        self.assertEqual(gm, 309.0)
        self.assertTrue(any("used the surest one" in l for l in lines))

    def test_analyse_none_sure_uses_the_surest(self):
        gm, _, _, _ = self._analyse([(" Good", 309.0, 0.4), (" morning", 309.4, 0.4),
                                     (" Good", 322.0, 0.6), (" morning", 322.4, 0.6)])
        self.assertEqual(gm, 322.0)

    def _analyse_parts(self, parts, **kw):
        """analyse with each list of words in parts as one segment; also how many were heard."""
        W = lambda t, a, p: types.SimpleNamespace(word=t, start=a, end=a + 0.4, probability=p)
        pulled = []

        def segs():
            for words in parts:
                pulled.append(words)
                yield types.SimpleNamespace(words=[W(*w) for w in words])
        model = mock.Mock()
        model.transcribe.return_value = (segs(), None)
        lines = []
        with mock.patch.object(prelude, "_read_audio", return_value=prelude.np.zeros(1800 * prelude.RATE)), \
                mock.patch.object(prelude, "_get_model", return_value=model):
            gm = prelude.analyse("x.mkv", "Good morning", log=lines.append, **kw)[0]
        return gm, len(pulled), lines

    def test_analyse_stops_once_a_sure_hit_is_heard(self):
        # the first "Good morning" is sure: what follows cannot change the cut, so it is not heard
        parts = [[(" Organ", 10.0, 0.3)], [(" Good", 309.0, 0.9), (" morning", 309.4, 0.9)],
                 [(" Welcome", 320.0, 0.9)], [(" Good", 330.0, 0.95), (" morning", 330.4, 0.95)]]
        gm, pulled, lines = self._analyse_parts(parts)
        self.assertEqual((gm, pulled), (309.0, 2))
        self.assertIn("Listened to the first 5:10 of the recording.", lines)  # to the end of "morning"

    def test_analyse_unsure_hit_listens_on_until_a_sure_one(self):
        parts = [[(" Good", 309.0, 0.5), (" morning", 309.4, 0.5)], [(" Welcome", 312.0, 0.9)],
                 [(" Good", 322.0, 0.95), (" morning", 322.4, 0.95)], [(" Later", 400.0, 0.9)]]
        gm, pulled, _ = self._analyse_parts(parts)
        self.assertEqual((gm, pulled), (322.0, 3))
        # none sure: it listens the whole skip window, as before, and takes the surest
        parts = [[(" Good", 309.0, 0.4), (" morning", 309.4, 0.4)], [(" Good", 322.0, 0.6), (" morning", 322.4, 0.6)],
                 [(" More", 500.0, 0.9)], [(" Past", 700.0, 0.9)], [(" Never", 900.0, 0.9)]]
        gm, pulled, _ = self._analyse_parts(parts)
        self.assertEqual((gm, pulled), (322.0, 4))

    def test_analyse_writes_the_words_heard(self):
        with tempfile.TemporaryDirectory() as d:
            wf = os.path.join(d, "start_words.txt")
            gm, _, lines = self._analyse_parts([[(" Hello", 10.0, 0.42)]], words_file=wf)
            with open(wf, encoding="utf-8") as fh:
                text = fh.read()
        self.assertIsNone(gm)
        self.assertIn("Words heard from 0:00 to 30:00:", text)   # not found: all of it was heard
        self.assertIn("0:10  Hello  (sure 42%)", text)
        self.assertIn("Listened to the first 30:00 of the recording.", lines)

    def test_analyse_not_found(self):
        gm, before, hits, _ = self._analyse([(" Hello", 10.0, 0.9)])
        self.assertIsNone(gm)
        self.assertEqual(hits, [])

    def test_choose_hit(self):
        self.assertIsNone(prelude.choose_hit([]))
        hits = [(10.0, 11.0, 0.5), (20.0, 21.0, 0.8), (30.0, 31.0, 0.99)]
        self.assertEqual(prelude.choose_hit(hits), hits[1])          # first sure one, not the surest
        self.assertEqual(prelude.choose_hit(hits, min_sure=0.0), hits[0])  # 0 = old rule: first hit
        self.assertEqual(prelude.choose_hit(hits, skip_sec=5), hits[0])   # only the first is near

    def test_model_loaded_line_once(self):
        lines = []
        with mock.patch.object(prelude, "_models", {"m": object()}), \
                mock.patch.object(prelude, "_logged_models", set()), \
                mock.patch.object(prelude, "_model_path", return_value="/p"):
            for _ in range(3):
                prelude._get_model("", "m", log=lines.append)
        self.assertEqual(lines, ["Model m: loaded from /p"])

    def test_organ_cut_at_phrase(self):
        start, _ = prelude.choose_start(330.0, [(300.0, 302.0)], [("amen", 100.0, 0.9)])
        self.assertAlmostEqual(start, 329.7)

    def test_choir_kept(self):
        words = [("hmm", 50.0, 0.9)] + [("la", 205.0 + 113.0 * i / 60, 0.9) for i in range(60)]
        start, note = prelude.choose_start(325.0, [(200.0, 203.0), (320.0, 322.0)], words)
        self.assertAlmostEqual(start, 202.7)
        self.assertIn("Choir", note)

    def test_talk_over_organ_is_not_choir(self):
        # 3/15/2026: people talk near the microphone during the organ prelude (one short burst)
        talk = [("w", 61.5 + 0.5 * i, 0.9) for i in range(40)] + [("w", 284.0 + 0.5 * i, 0.9) for i in range(12)]
        gaps = [(26.7, 30.6), (196.5, 198.6), (199.9, 203.8), (297.4, 303.9), (304.0, 326.5)]
        start, note = prelude.choose_start(342.9, gaps, talk)
        self.assertAlmostEqual(start, 342.6)
        self.assertIn("No choir", note)

    def test_keep_start(self):
        self.assertEqual(prelude.find_start("x.mkv", mode="Keep start")[1], 0.0)

    def test_end_phrase_last_match(self):
        # "Thanks be to God" after a reading, then after "Go in peace, serve the Lord"
        words = [("Thanks", 100.0, 100.3), ("be", 100.3, 100.4), ("to", 100.4, 100.5), ("God.", 100.5, 100.9),
                 ("Lord.", 3400.0, 3400.6), ("Thanks", 3402.0, 3402.3), (" be", 3402.3, 3402.4),
                 (" to", 3402.4, 3402.5), (" God!", 3402.5, 3403.0), ("organ", 3410.0, 3410.5)]
        self.assertEqual(prelude.phrase_matches(words, "Thanks be to God"), [(100.0, 100.9), (3402.0, 3403.0)])
        self.assertEqual(prelude.phrase_matches([("thanks", 1.0, 1.2), ("god", 1.5, 1.8)], "Thanks be to God"), [])
        heard = ["Thank", "be", "to", "God."]
        words = [(w, 10.0 + i, 10.5 + i) for i, w in enumerate(heard)]
        self.assertEqual(prelude.phrase_matches(words, "Thanks be to God"), [(10.0, 13.5)])

    def test_choose_end(self):
        # fallback (old rule): the last "Thanks be to God" after "Serve the Lord"
        thanks = [(100.0, 100.9), (3402.0, 3403.0)]
        serve = [(3399.0, 3400.0)]
        self.assertEqual(prelude._choose_end_old(thanks, serve)[0], 3403.0)
        self.assertEqual(prelude._choose_end_old(thanks[:1], serve)[0], 3400.0 + prelude.ANSWER_SEC)
        self.assertIsNone(prelude._choose_end_old([], [])[0])

    def test_choose_end_first_answer(self):
        # a later "Thanks be to God" heard in the music after the service is not used
        serve = [(4256.0, 4257.0)]
        thanks = [(4257.2, 4259.0), (4286.0, 4287.0)]
        self.assertEqual(prelude._choose_end_old(thanks, serve)[0], 4259.0)

    def test_choose_end_talk_goes_on(self):
        # "Serve the Lord with gladness. The Lord bless you ...": not the dismissal, nothing cut
        serve = [(6406.0, 6407.0)]
        words = [("Serve", 6406.0, 6406.3), ("the", 6406.3, 6406.6), ("Lord", 6406.6, 6407.0),
                 ("with", 6407.1, 6407.4), ("gladness.", 6407.4, 6408.0)]
        self.assertIsNone(prelude._choose_end_old([], serve, words)[0])
        # the pastor stops after "Serve the Lord.": cut a little after it
        self.assertEqual(prelude._choose_end_old([], serve, words[:3])[0], 6407.0 + prelude.ANSWER_SEC)

    def test_choose_end_peace_then_blessing(self):
        # "Go in peace, serve the Lord with gladness. The Lord bless you ...": cut a few seconds after it
        peace = [(6403.0, 6404.0)]
        serve = [(6406.0, 6407.0)]
        words = [("Serve", 6406.0, 6406.3), ("the", 6406.3, 6406.6), ("Lord", 6406.6, 6407.0),
                 ("with", 6407.1, 6407.4), ("gladness.", 6407.4, 6408.0), ("The", 6410.5, 6411.3)]
        self.assertEqual(prelude._choose_end_old([], sorted(peace + serve), words, peace)[0], 6411.3)

    def test_snappy_cut(self):
        words = [("word", 100.0, 100.3), ("long", 100.3, 100.8)]
        self.assertEqual(prelude.snappy_cut(100.5, words), 100.8)   # not in the middle of a word
        self.assertEqual(prelude.snappy_cut(101.0, words), 101.0)   # between words: leave it

    def test_choose_end_and_we_will(self):
        # "Go now in peace" then the congregation's "and we will": cut right after it (not the 5 s rule)
        go = [(3400.0, 3402.0)]
        alt = [(3402.5, 3403.8)]
        words = [("and", 3402.5, 3403.2), ("we", 3403.2, 3403.5), ("will", 3403.5, 3403.8)]
        self.assertEqual(prelude.choose_end(go, words=words, alt=alt)[0], 3403.8 + prelude.END_ALT_PAD)

    def test_choose_end_and_we_will_not_mid_word(self):
        # "and we will" ends on a word; the 0.5 s pad lands inside a later word -> cut at that word's end
        go = [(3400.0, 3402.0)]
        words = [("and", 3402.5, 3403.2), ("we", 3403.2, 3403.5), ("will", 3403.5, 3403.8),
                 ("amen", 3404.0, 3404.6)]
        alt = [(3402.5, 3403.8)]
        cut = prelude.choose_end(go, words=words, alt=alt)[0]
        self.assertGreater(cut, 3403.8 + prelude.END_ALT_PAD)   # moved past the pad point (3404.3)
        self.assertEqual(cut, 3404.6)                            # to the end of the word

    def test_choose_end_go_only(self):
        # "Go now in peace" only (no "and we will"): cut 5 s after it
        go = [(3400.0, 3402.0)]
        self.assertEqual(prelude.choose_end(go)[0], 3402.0 + prelude.END_AFTER_SEC)

    def test_choose_end_thanks_be_to_god_is_the_end(self):
        # "Go now in peace" -> "Thanks be to God" -> "and we will": the congregation's
        # "Thanks be to God" is the real end; the cut is right after it
        go = [(3400.0, 3402.0)]
        thanks = [(3402.5, 3403.9)]
        alt = [(3404.5, 3405.9)]
        cut, note = prelude.choose_end(go, alt=alt, answer=thanks)
        self.assertEqual(cut, 3403.9 + prelude.END_ANSWER_PAD)
        self.assertIn("Thanks be to God", note)

    def test_choose_end_thanks_not_mid_word(self):
        go = [(3400.0, 3402.0)]
        words = [("Thanks", 3402.5, 3402.9), ("be", 3402.9, 3403.1), ("to", 3403.1, 3403.3), ("God", 3403.3, 3403.9),
                 ("and", 3404.2, 3404.8)]
        self.assertEqual(prelude.choose_end(go, words=words, answer=[(3402.5, 3403.9)])[0], 3404.8)

    def test_choose_end_thanks_outside_window_or_before_go_ignored(self):
        # a "Thanks be to God" after a reading, or long after the dismissal, is not the answer
        go = [(3400.0, 3402.0)]
        thanks = [(1000.0, 1001.0), (3402.0 + prelude.END_ANSWER_WINDOW + 5, 3402.0 + prelude.END_ANSWER_WINDOW + 6)]
        alt = [(3402.5, 3403.8)]
        cut, note = prelude.choose_end(go, alt=alt, answer=thanks)
        self.assertEqual(cut, 3403.8 + prelude.END_ALT_PAD)   # falls back to "and we will"
        self.assertIn("not heard", note)
        self.assertEqual(prelude.choose_end(go, answer=thanks)[0], 3402.0 + prelude.END_AFTER_SEC)

    def test_find_end_uses_thanks_and_logs_how_sure(self):
        heard = [(" Go", 3400.0, 3400.3, 0.9), (" now", 3400.3, 3400.6, 0.9), (" in", 3400.6, 3400.8, 0.9),
                 (" peace.", 3400.8, 3401.5, 0.9), (" Thanks", 3402.5, 3402.9, 0.6), (" be", 3402.9, 3403.1, 0.5),
                 (" to", 3403.1, 3403.3, 0.7), (" God.", 3403.3, 3403.9, 0.6), (" and", 3404.5, 3404.9, 0.4),
                 (" we", 3404.9, 3405.2, 0.4), (" will", 3405.2, 3405.9, 0.4)]
        lines = []
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(prelude, "_read_audio", return_value=[0.0]), \
                mock.patch.object(prelude, "_hear_in_pieces", return_value=heard):
            wf = os.path.join(d, "end_words.txt")
            found, end, note = prelude.find_end("x.mkv", 3600.0, words_file=wf, log=lines.append)
            with open(wf, encoding="utf-8") as fh:
                self.assertIn("God.  (sure 60%)", fh.read())
        self.assertEqual(end, 3403.9 + prelude.END_ANSWER_PAD)
        self.assertTrue(any("sure 60%" in l and "1.0 s after" in l for l in lines), lines)
        # answer phrase turned off in config.json: back to "and we will"
        with mock.patch.object(prelude, "_read_audio", return_value=[0.0]), \
                mock.patch.object(prelude, "_hear_in_pieces", return_value=heard):
            self.assertEqual(prelude.find_end("x.mkv", 3600.0, answer_phrase="")[1], 3405.9 + prelude.END_ALT_PAD)

    def test_choose_end_alt_not_after_go_is_ignored(self):
        # "and we will" heard in the sermon (not after "Go now in peace") is ignored: 5 s rule
        go = [(3400.0, 3402.0)]
        alt = [(1000.0, 1001.0)]
        self.assertEqual(prelude.choose_end(go, alt=alt)[0], 3402.0 + prelude.END_AFTER_SEC)

    def test_choose_end_alt_outside_window(self):
        # "and we will" heard more than the window after "Go now in peace" is not the answer
        go = [(3400.0, 3402.0)]
        alt = [(3402.0 + prelude.END_ALT_WINDOW + 5, 3402.0 + prelude.END_ALT_WINDOW + 6)]
        self.assertEqual(prelude.choose_end(go, alt=alt)[0], 3402.0 + prelude.END_AFTER_SEC)

    def test_choose_end_go_not_found_falls_back(self):
        # "Go now in peace" not heard: choose_end falls back to the old "Thanks be to God" rule
        thanks = [(100.0, 100.9), (3402.0, 3403.0)]
        serve = [(3399.0, 3400.0)]
        self.assertEqual(prelude.choose_end([], thanks=thanks, peace=serve)[0], 3403.0)

    def test_choose_end_never_in_middle_of_word(self):
        # the 5 s cut point lands inside a word: it moves to that word's end
        go = [(3400.0, 3402.0)]
        words = [("long", 3406.0, 3407.0), ("word", 3407.0, 3407.8)]
        cut = prelude.choose_end(go, words=words)[0]
        self.assertGreater(cut, 3402.0 + prelude.END_AFTER_SEC)   # moved past the cut point
        self.assertEqual(cut, 3407.8)                              # to the end of the word

    def test_end_point(self):
        self.assertEqual(prelude.end_point(None, 3600.0), 3600.0)
        # new rules: no pad -- the cut is right at the chosen words ("5 s" means 5 s after)
        self.assertAlmostEqual(prelude.end_point(3403.0, 3600.0), 3403.0)
        # the old fallback keeps the 1 s pad
        self.assertAlmostEqual(prelude.end_point(3403.0, 3600.0, pad=prelude.END_PAD_SEC), 3404.0)
        # never after the file end
        self.assertEqual(prelude.end_point(3605.0, 3600.0), 3600.0)
        self.assertEqual(prelude.end_point(3599.5, 3600.0, pad=prelude.END_PAD_SEC), 3600.0)

    def _fake_hearing(self, said, total):
        """A _transcribe that hears said [(text, start, end) in s of the audio] in each piece."""
        from types import SimpleNamespace as NS
        import numpy as np
        calls = []

        def transcribe(piece, *a, **k):
            self._opts.append(k)
            # the piece's start is found from its first sample (the audio holds its own times)
            a0 = round(float(piece[0]), 3)
            calls.append(a0)
            n = len(piece) / prelude.RATE
            ws = [NS(word=t, start=s0 - a0, end=e0 - a0, probability=0.9)
                  for t, s0, e0 in said if a0 <= s0 and e0 <= a0 + n]
            return [NS(words=ws)]
        audio = np.arange(int(total * prelude.RATE), dtype=np.float64) / prelude.RATE
        return transcribe, audio, calls

    def test_end_heard_backwards_stops_early_same_cut(self):
        said = [(" Go", 470.0, 470.3), (" now", 470.3, 470.6), (" in", 470.6, 470.8),
                (" peace.", 470.8, 471.5), (" Thanks", 472.5, 472.9), (" be", 472.9, 473.1),
                (" to", 473.1, 473.3), (" God.", 473.3, 473.9)]
        self._opts = seen_opts = []
        transcribe, audio, calls = self._fake_hearing(said, 600.0)
        starts = prelude._piece_starts(len(audio))
        with mock.patch.object(prelude, "_transcribe", side_effect=transcribe):
            everything = prelude._hear_in_pieces(audio, 3000.0)
            self.assertEqual(len(calls), len(starts))
            del calls[:]
            lines = []
            with mock.patch.object(prelude, "_read_audio", return_value=audio):
                found, end, note = prelude.find_end("x.mkv", 3600.0, log=lines.append)
        self.assertLess(len(calls), len(starts))          # the earlier pieces were not heard
        self.assertEqual(seen_opts[0].get("temperature"), 0.0)  # no re-try at higher temperatures
        self.assertEqual(calls, sorted(calls, reverse=True))
        self.assertTrue(any("the rest is not needed" in l for l in lines), lines)
        full_end = prelude.choose_end(prelude.phrase_matches(everything, prelude.END_PHRASE), everything,
                                      answer=prelude.phrase_matches(everything, prelude.END_ANSWER_PHRASE))[0]
        self.assertAlmostEqual(end, full_end)
        self.assertAlmostEqual(end, 3473.9 + prelude.END_ANSWER_PAD)

    def test_end_heard_backwards_no_dismissal_hears_all(self):
        said = [(" Thanks", 200.0, 200.4), (" be", 200.4, 200.6), (" to", 200.6, 200.8), (" God.", 200.8, 201.3)]
        self._opts = []
        transcribe, audio, calls = self._fake_hearing(said, 600.0)
        with mock.patch.object(prelude, "_transcribe", side_effect=transcribe), \
                mock.patch.object(prelude, "_read_audio", return_value=audio):
            found, end, note = prelude.find_end("x.mkv", 3600.0)
        self.assertEqual(len(calls), len(prelude._piece_starts(len(audio))))
        self.assertIn("old rule", note)

    def test_pieces_joined_as_before(self):
        # a word in the overlap is kept once, from the later piece
        self.assertEqual(prelude._piece_starts(0), [])
        self.assertEqual(prelude._piece_starts(int(30 * prelude.RATE)), [0.0])
        self.assertEqual(prelude._piece_starts(int(60 * prelude.RATE)), [0.0, 25.0, 50.0])
        heard = {0.0: (False, [("a", 1.0, 1.5, 0.9), ("b", 26.0, 26.5, 0.9)]),
                 25.0: (True, [("b", 1.0, 1.5, 0.9), ("c", 10.0, 10.5, 0.9)])}
        self.assertEqual([w[0] for w in prelude._join_pieces(heard, 100.0)], ["a", "b", "c"])
        self.assertEqual(prelude._join_pieces(heard, 100.0)[1][1], 126.0)

    def test_no_end_phrase(self):
        self.assertEqual(prelude.find_end("x.mkv", 3600.0, phrase=""), (None, 3600.0, ""))


class EndPhrase(unittest.TestCase):
    """The default end phrase "in peace" (December 2026), measured on five real services."""

    @staticmethod
    def _said(text, start=100.0):
        return [(w, start + i * 0.3, start + i * 0.3 + 0.25) for i, w in enumerate(text.split())]

    def test_every_dismissal_heard_on_real_services_matches(self):
        # how the recogniser heard the pastor on five Sundays: "Go now in peace" missed two of them,
        # "Go in peace" the third
        for heard in ("Go now in peace to love and serve", "Now go in peace, be, live as,",
                      "So go in peace, be to be and make disciples", "Though now in peace to be, to live as,",
                      "Go in peace, serve the Lord."):
            self.assertTrue(prelude.phrase_matches(self._said(heard), prelude.END_PHRASE), heard)

    def test_blessing_is_not_the_dismissal(self):
        # the benediction just before it: "...give you peace in the name of the Father"
        self.assertEqual(prelude.phrase_matches(self._said("look upon you and give you peace in the name of"),
                                                prelude.END_PHRASE), [])

    def test_the_note_names_the_phrases_searched_for(self):
        go = [(3400.0, 3402.0)]
        note = prelude.choose_end(go, alt=[(3403.0, 3403.8)], phrase="Go forth", answer_phrase="Amen",
                                  alt_phrase="we go")[1]
        self.assertIn('"Go forth"', note)
        self.assertIn('"Amen" not heard; "we go"', note)
        self.assertNotIn(prelude.END_PHRASE, note)


class SpeechThreads(unittest.TestCase):
    def _threads(self, physical, logical):
        with mock.patch.object(prelude, "physical_cores", return_value=physical), \
                mock.patch.object(prelude.os, "cpu_count", return_value=logical):
            return prelude.speech_threads()

    def test_one_thread_per_physical_core(self):
        self.assertEqual(self._threads(8, 16), 8)   # the measured PC: 8 beat 15
        self.assertEqual(self._threads(6, 12), 6)

    def test_never_more_than_all_threads_but_one(self):
        self.assertEqual(self._threads(4, 4), 3)    # no hyper-threading: as before
        self.assertEqual(self._threads(1, 1), 1)

    def test_unknown_cores_falls_back_as_before(self):
        self.assertEqual(self._threads(None, 16), 15)
        self.assertEqual(self._threads(None, None), 3)

    def test_physical_cores_on_this_computer(self):
        n = prelude.physical_cores()
        self.assertTrue(n is None or 1 <= n <= (os.cpu_count() or n))


class GpuPack(unittest.TestCase):
    """The NVIDIA speed-up pack (gpu.py), with a small made-up NVIDIA package (no internet)."""

    def setUp(self):
        import gpu
        import hashlib
        import zipfile
        self.gpu = gpu
        self.tmp = tempfile.mkdtemp()
        self.dir = os.path.join(self.tmp, "nvidia")
        files = {"a.dll": b"cublas" * 1000, "b.dll": b"cublasLt" * 1000}
        self.wheel = os.path.join(self.tmp, "fake.whl")
        with zipfile.ZipFile(self.wheel, "w") as z:
            for n, data in files.items():
                z.writestr("nvidia/cublas/bin/" + n, data)
            z.writestr("nvidia.dist-info/License.txt", "NVIDIA license text")
        sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
        with open(self.wheel, "rb") as fh:
            wheel = fh.read()
        self.url = "file:" + urllib_request.pathname2url(self.wheel)
        self.pack = gpu.Pack("NVIDIA's cuBLAS", "nvidia", "gpu_offer", 1, [gpu.Wheel(
            self.url, len(wheel), sha(wheel), {n: ("nvidia/cublas/bin/" + n, len(d), sha(d))
                                               for n, d in files.items()},
            license=("nvidia.dist-info/License.txt", "NVIDIA License.txt"))])
        self.patches = [mock.patch.dict(os.environ, {"CHURCHRADIO_GPU_DIR": self.dir}),
                        mock.patch.object(gpu, "WHISPER_PACK", self.pack),
                        mock.patch.dict(gpu._failed, clear=True),
                        mock.patch.object(gpu, "supported", return_value=True)]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patches)])

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_download_checks_and_puts_the_dlls_in_place(self):
        seen = []
        self.assertFalse(self.gpu.installed())
        self.gpu.download(lambda got, total: seen.append((got, total)))
        self.assertTrue(self.gpu.installed())
        self.assertEqual(sorted(os.listdir(self.dir)), ["NVIDIA License.txt", "a.dll", "b.dll"])  # no wheel left
        self.assertFalse(os.path.exists(self.dir + ".part"))
        self.assertEqual(seen[-1][0], seen[-1][1])

    def test_a_changed_download_is_not_used(self):
        with mock.patch.object(self.pack.wheels[0], "sha256", "0" * 64):
            with self.assertRaises(self.gpu.GpuError):
                self.gpu.download()
        self.assertFalse(os.path.exists(self.dir))
        self.assertFalse(os.path.exists(self.dir + ".part"))

    def test_a_changed_dll_is_not_used(self):
        files = dict(self.pack.wheels[0].files)
        files["b.dll"] = files["b.dll"][:2] + ("1" * 64,)
        with mock.patch.object(self.pack.wheels[0], "files", files):
            with self.assertRaises(self.gpu.GpuError):
                self.gpu.download()
        self.assertFalse(os.path.exists(self.dir))

    def test_only_the_pinned_address(self):
        with mock.patch.object(self.pack.wheels[0], "url", "https://example.com/fake.whl"):
            with self.assertRaises(self.gpu.GpuError):
                self.gpu.download()

    def test_cancel_leaves_nothing(self):
        import updates
        with self.assertRaises(updates.Cancelled):
            self.gpu.download(stopped=lambda: True)
        self.assertFalse(os.path.exists(self.dir + ".part"))

    def test_offered_once_per_version_when_a_card_is_here(self):
        due = self.gpu.offer_due
        self.assertFalse(due({}, cards=0))
        self.assertTrue(due({}, cards=1))
        self.assertTrue(due({"gpu_offer": "0.0.1"}, cards=1))  # answered "Not now" before an update
        self.assertFalse(due({"gpu_offer": paths.version()}, cards=1))
        self.assertFalse(due({"gpu_offer": "never"}, cards=1))
        self.assertFalse(due({"speech_device": "cpu"}, cards=1))
        self.gpu.download()
        self.assertFalse(due({}, cards=1))  # already here

    def test_the_card_failing_falls_back_to_the_cpu(self):
        prelude.set_speech_device("auto")
        loaded = []

        class Model:
            def __init__(self, path, device, **kw):
                loaded.append(device)

        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = Model
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}), \
                mock.patch.object(self.gpu, "ready", return_value=True), \
                mock.patch.object(self.gpu, "load", return_value=None) as load, \
                mock.patch.object(prelude, "_models_dir", return_value=self.tmp), \
                mock.patch.object(prelude, "_model_path", return_value=self.tmp), \
                mock.patch.dict(prelude._models, clear=True), mock.patch.dict(prelude._model_on, clear=True):
            lines = []
            prelude._get_model("", "base.en", log=lines.append)
            prelude._get_model("", "small.en", log=lines.append)
        self.assertEqual(load.call_count, 1)   # tried once; then the CPU for this run of the app
        self.assertEqual(loaded, ["cpu", "cpu"])
        self.assertTrue(all("the CPU" in l for l in lines), lines)
        prelude.set_speech_device("auto")

    def test_cpu_setting_never_tries_the_card(self):
        prelude.set_speech_device("cpu")
        with mock.patch.object(self.gpu, "card_count", side_effect=AssertionError("asked")):
            self.assertEqual(prelude._device(), "cpu")
        prelude.set_speech_device("auto")


class ParakeetPack(unittest.TestCase):
    """The NVIDIA pack for Parakeet: GPU onnxruntime and CUDA 13, made up small here (no internet)."""
    CFG = {"speech_engine": "parakeet"}

    def setUp(self):
        for p in (mock.patch.object(parakeet, "mlx_supported", return_value=False),  # also when run on a Mac
                  mock.patch.object(parakeet, "_mlx_failed", [])):
            p.start()
            self.addCleanup(p.stop)
        import gpu
        self.gpu = gpu
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        ort = self.wheel("ort.whl", {
            "onnxruntime/__init__.py": b"", "onnxruntime/capi/onnxruntime_providers_cuda.dll": b"cuda",
            "onnxruntime/capi/onnxruntime_providers_tensorrt.dll": b"rt", "onnxruntime/LICENSE": b"MIT",
            "ort.dist-info/METADATA": b"x"}, package="onnxruntime",
            leave_out=("onnxruntime_providers_tensorrt.dll",))
        blas = self.wheel("blas.whl", {"nvidia/cu13/bin/x86_64/cublas64_13.dll": b"blas", "nvidia/other.dll": b"no",
                                       "blas.dist-info/licenses/LICENSE": b"NVIDIA"},
                          files={"bin/cublas64_13.dll": ("nvidia/cu13/bin/x86_64/cublas64_13.dll", 4, None)},
                          license=("blas.dist-info/licenses/LICENSE", "blas License.txt"))
        self.pack = gpu.Pack("NVIDIA's libraries for Parakeet", "nvidia-parakeet", "gpu_offer_parakeet", 1,
                             [ort, blas], cuda=13000)
        self.real = gpu.PARAKEET_PACK
        self.driver = mock.Mock(return_value=(1, 13010))
        self.path = list(sys.path)
        for p in (mock.patch.dict(os.environ, {"CHURCHRADIO_GPU_DIR": os.path.join(self.tmp, "nvidia")}),
                  mock.patch.object(gpu, "PARAKEET_PACK", self.pack),
                  mock.patch.dict(gpu._failed, clear=True), mock.patch.object(gpu, "driver", self.driver),
                  mock.patch.object(gpu, "card_count", side_effect=AssertionError("ctranslate2 asked")),
                  mock.patch.object(gpu, "supported", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(prelude.set_speech, {})
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), self.path))
        self.dir = gpu.folder(self.pack)

    def wheel(self, name, inside, **kw):
        import gpu
        import hashlib
        import zipfile
        path = os.path.join(self.tmp, name)
        with zipfile.ZipFile(path, "w") as z:
            for n, data in inside.items():
                z.writestr(n, data)
        with open(path, "rb") as fh:
            data = fh.read()
        return gpu.Wheel("file:" + urllib_request.pathname2url(path), len(data),
                         hashlib.sha256(data).hexdigest(), **kw)

    def files(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.dir).replace(os.sep, "/")
                      for d, _s, fs in os.walk(self.dir) for f in fs)

    def test_parakeet_pack_downloads_every_wheel(self):
        seen = []
        self.assertFalse(self.gpu.installed(self.pack))
        self.gpu.download(lambda got, total: seen.append((got, total)), pack=self.pack)
        total = sum(w.size for w in self.pack.wheels)
        self.assertEqual(seen[-1], (total, total))
        self.assertEqual([g for g, _t in seen], sorted(g for g, _t in seen))
        self.assertEqual(self.files(), ["bin/cublas64_13.dll", "blas License.txt", "onnxruntime/LICENSE",
                                        "onnxruntime/__init__.py",
                                        "onnxruntime/capi/onnxruntime_providers_cuda.dll", "pack.json"])
        self.assertTrue(self.gpu.installed(self.pack))
        self.assertFalse(os.path.exists(self.dir + ".part"))

    def test_a_file_gone_or_another_version_is_not_installed(self):
        self.gpu.download(pack=self.pack)
        with mock.patch.object(self.pack.wheels[1], "sha256", "f" * 64):  # the app wants a newer pack
            self.assertFalse(self.gpu.installed(self.pack))
        os.remove(os.path.join(self.dir, "bin", "cublas64_13.dll"))
        self.assertFalse(self.gpu.installed(self.pack))

    def test_one_bad_wheel_leaves_nothing(self):
        with mock.patch.object(self.pack.wheels[-1], "sha256", "0" * 64):
            with self.assertRaisesRegex(self.gpu.GpuError, "checksum"):
                self.gpu.download(pack=self.pack)
        self.assertFalse(os.path.exists(self.dir))
        self.assertFalse(os.path.exists(self.dir + ".part"))

    def test_the_packs_do_not_touch_each_other(self):
        other = self.gpu.folder(self.gpu.WHISPER_PACK)
        self.assertNotEqual(other, self.dir)
        os.makedirs(other)
        self.gpu.download(pack=self.pack)
        self.gpu.remove(self.pack)
        self.assertFalse(os.path.exists(self.dir))
        self.assertTrue(os.path.exists(other))

    def test_offer_is_for_the_chosen_engine(self):
        self.assertIs(self.gpu.pack_for({}), self.gpu.WHISPER_PACK)
        self.assertIs(self.gpu.pack_for(self.CFG), self.pack)
        self.assertTrue(self.gpu.offer_due({**self.CFG, "gpu_offer": "never"}))  # that was about cuBLAS
        self.assertFalse(self.gpu.offer_due({**self.CFG, "gpu_offer_parakeet": "never"}))
        self.driver.return_value = (0, 0)
        self.assertFalse(self.gpu.offer_due(self.CFG))

    def test_old_driver_is_not_offered_the_parakeet_pack(self):
        self.gpu.download(pack=self.pack)
        self.driver.return_value = (1, 12080)
        self.assertFalse(self.gpu.ready(self.CFG))
        self.assertIn("update the NVIDIA driver", self.gpu.why_not(self.CFG))
        self.driver.return_value = (1, 13000)
        self.assertTrue(self.gpu.ready(self.CFG))
        self.gpu.remove(self.pack)
        self.assertTrue(self.gpu.offer_due(self.CFG))
        self.driver.return_value = (1, 12080)
        self.assertFalse(self.gpu.offer_due(self.CFG))

    def test_card_not_used_over_the_other_engine(self):
        self.gpu.download(pack=self.pack)
        for loaded in ("ctranslate2", "onnxruntime"):
            clean = {k: None for k in ("onnx_asr",)}  # importing it would fail
            with self.subTest(loaded=loaded), mock.patch.dict(sys.modules, clean):
                for name in ("ctranslate2", "onnxruntime"):
                    sys.modules.pop(name, None)
                sys.modules[loaded] = types.ModuleType(loaded)
                self.gpu._failed.clear()
                lines = []
                self.assertIsNone(self.gpu.load_parakeet("/p", lines.append))
                self.assertEqual(len(lines), 1)
                self.assertIn("start the app again", lines[0])
                self.assertEqual(sys.path, self.path)
                self.assertFalse(self.gpu.ready(self.CFG))  # not tried again in this run

    def fake_ort(self):
        """A pack whose onnxruntime can be imported, and onnx_asr that gives a model on `providers`."""
        self.gpu.download(pack=self.pack)
        model = mock.MagicMock()
        model.with_timestamps.return_value = model
        model.recognize.return_value = types.SimpleNamespace(tokens=[" Go"], timestamps=[0.1],
                                                             end_timestamps=[0.2], logprobs=[0.0])
        asr = types.ModuleType("onnx_asr")
        asr.load_model = mock.Mock(return_value=model)
        p = mock.patch.dict(sys.modules, {"onnx_asr": asr})
        p.start()
        self.addCleanup(p.stop)
        for name in [n for n in sys.modules if n.split(".")[0] in ("onnxruntime", "ctranslate2")]:
            del sys.modules[name]
        with open(os.path.join(self.dir, "onnxruntime", "__init__.py"), "w") as f:
            f.write("preloaded = []\ndef preload_dlls(directory=None): preloaded.append(directory)\n"
                    "class SessionOptions: pass\n")
        return model, asr

    def test_the_card_runs_the_onnxruntime_of_the_pack(self):
        model, asr = self.fake_ort()
        model.asr._encoder.get_providers.return_value = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        with mock.patch.dict(os.environ, {"PATH": os.environ["PATH"]}):
            got = self.gpu.load_parakeet("/fp16")
            self.assertIn(os.path.join(self.dir, "bin"), os.environ["PATH"])
        self.assertIsInstance(got, parakeet.Listener)
        self.assertTrue(sys.modules["onnxruntime"].__file__.startswith(self.dir))
        self.assertEqual(sys.modules["onnxruntime"].preloaded, [os.path.join(self.dir, "bin")])
        self.assertEqual(asr.load_model.call_args.kwargs["quantization"], "fp16")
        self.assertEqual(asr.load_model.call_args.kwargs["providers"], ["CUDAExecutionProvider"])
        self.assertEqual(len(model.recognize.call_args.args[0]), 16000)  # tried on a second of silence

    def test_onnxruntime_falling_back_silently_is_noticed(self):
        model, _asr = self.fake_ort()
        model.asr._encoder.get_providers.return_value = ["CPUExecutionProvider"]
        lines = []
        self.assertIsNone(self.gpu.load_parakeet("/fp16", lines.append))
        self.assertIn("could not be used", lines[0])
        self.assertIn("onnxruntime", sys.modules)  # kept: the processor's model runs on it now

    def test_a_pack_that_cannot_be_imported_makes_way_for_the_bundled_one(self):
        self.fake_ort()
        with open(os.path.join(self.dir, "onnxruntime", "__init__.py"), "w") as f:
            f.write("raise ImportError('a DLL is missing')")
        self.assertIsNone(self.gpu.load_parakeet("/fp16"))
        self.assertEqual(sys.path, self.path)
        import onnxruntime
        self.assertFalse(onnxruntime.__file__.startswith(self.dir))

    def with_models(self, load=None):
        """prelude with the pack in place and made-up models; returns the processor's load."""
        self.gpu.download(pack=self.pack)
        cpu = mock.Mock(return_value="on the processor")
        for p in (mock.patch.object(prelude, "_models_dir", return_value=self.tmp),
                  mock.patch.object(parakeet, "model_dir", side_effect=lambda f, k: os.path.join(f, k)),
                  mock.patch.object(parakeet, "load_cpu", cpu),
                  mock.patch.object(self.gpu, "load_parakeet", load), mock.patch.object(prelude, "_said", set()),
                  mock.patch.dict(prelude._models, clear=True), mock.patch.dict(prelude._model_on, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        return cpu

    def test_the_card_is_used_when_it_works(self):
        load = mock.Mock(return_value="on the card")
        cpu = self.with_models(load)
        prelude.set_speech(self.CFG)
        lines = []
        self.assertEqual(prelude._get_model("", "base.en", log=lines.append), "on the card")
        prelude.set_speech(self.CFG)
        self.assertEqual(prelude._get_model("", "small.en", log=lines.append), "on the card")
        load.assert_called_once()
        self.assertEqual(load.call_args.args[0], os.path.join(self.tmp, "fp16"))
        cpu.assert_not_called()
        self.assertEqual(len(lines), 1)
        self.assertIn("(runs on the NVIDIA card)", lines[0])

    def test_parakeet_card_fails_then_processor(self):
        def fails(path, log=None):
            self.gpu._failed["nvidia-parakeet"] = "no memory"
        load = mock.Mock(side_effect=fails)
        cpu = self.with_models(load)
        for _ in range(2):
            prelude.set_speech(self.CFG)
            self.assertEqual(prelude._get_model("", "base.en"), "on the processor")
        load.assert_called_once()
        cpu.assert_called_once()
        self.assertEqual(cpu.call_args.args[0], os.path.join(self.tmp, "int8"))

    def test_no_internet_for_the_cards_model_means_the_processor(self):
        load = mock.Mock()
        self.with_models(load)
        parakeet.model_dir.side_effect = lambda f, k: os.path.join(f, k) if k == "int8" else None
        prelude.set_speech(self.CFG)
        lines = []
        with mock.patch.object(parakeet, "download", side_effect=parakeet.ParakeetError("no internet")):
            self.assertEqual(prelude._get_model("", "base.en", log=lines.append), "on the processor")
        load.assert_not_called()
        self.assertIn("no internet", lines[0])

    def test_the_files_needed(self):
        self.assertEqual(prelude.engine_kinds(self.CFG), ["int8"])
        self.gpu.download(pack=self.pack)
        self.assertEqual(prelude.engine_kinds(self.CFG), ["int8", "fp16"])
        self.assertEqual(prelude.engine_kinds({**self.CFG, "speech_device": "cpu"}), ["int8"])

    def test_nvidia_setting_says_why(self):
        self.with_models(mock.Mock())
        self.gpu.remove(self.pack)
        for device, told in (("auto", 0), ("nvidia", 1)):
            prelude._models.clear()
            lines = []
            for _ in range(2):
                prelude.set_speech({**self.CFG, "speech_device": device})
                self.assertEqual(prelude._get_model("", "base.en", log=lines.append), "on the processor")
            self.assertEqual(sum("NVIDIA card is not used" in l for l in lines), told, lines)

    def test_whisper_is_not_put_on_the_card_after_parakeet(self):
        """The other way round: the pack's CUDA 13 libraries are in this run of the app already."""
        model, _asr = self.fake_ort()
        model.asr._encoder.get_providers.return_value = ["CUDAExecutionProvider"]
        self.assertTrue(self.gpu.load_parakeet("/fp16"))
        lines = []
        with mock.patch.dict(sys.modules, {"faster_whisper": None}):
            self.assertIsNone(self.gpu.load("/whisper", lines.append))
        self.assertIn("start the app again", lines[0])

    def test_nvidia_setting_says_why_for_whisper_too(self):
        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = mock.Mock()
        self.with_models(mock.Mock())
        prelude.set_speech({"speech_device": "nvidia"})
        lines = []
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}), \
                mock.patch.object(self.gpu, "installed", return_value=False), \
                mock.patch.object(prelude, "_model_path", return_value=self.tmp):
            prelude._get_model("", "base.en", log=lines.append)
            prelude._get_model("", "small.en", log=lines.append)
        self.assertEqual(sum("NVIDIA card is not used" in l for l in lines), 1, lines)

    def test_the_real_pack(self):
        pack = self.real
        self.assertEqual(pack.download_mb, 1168)
        self.assertEqual(len(pack.wheels), 6)
        for w in pack.wheels:
            self.assertTrue(w.url.startswith("https://files.pythonhosted.org/packages/"))
            self.assertRegex(w.sha256, "^[0-9a-f]{64}$")
        with open(os.path.join(os.path.dirname(self.gpu.__file__), "requirements.txt"), encoding="utf-8") as f:
            ort = next(l.strip() for l in f if l.startswith("onnxruntime=="))
        self.assertIn("onnxruntime_gpu-" + ort.split("==")[1] + "-cp312", pack.wheels[0].url)  # must move together


class Parakeet(unittest.TestCase):
    """The second speech engine (parakeet.py): its results look like faster-whisper's."""

    def test_tokens_become_words(self):
        w = parakeet.words_from_tokens([(" Good", 1.0, 1.2, 0.9), (" mor", 1.3, 1.4, 0.8),
                                        ("ning", 1.4, 1.6, 0.6), (",", 1.6, 1.6, 0.99)])
        self.assertEqual([(x.word, x.start, x.end, x.probability) for x in w],
                         [("Good", 1.0, 1.2, 0.9), ("morning,", 1.3, 1.6, 0.6)])  # the least sure part counts
        self.assertEqual(parakeet.words_from_tokens([]), [])
        self.assertEqual(parakeet.words_from_tokens([("\u2581Go", 0, 1, 1.0)])[0].word, "Go")

    def test_long_audio_is_heard_piece_by_piece_and_no_word_twice(self):
        calls = []

        def hear(piece):  # one word a second, named by its second in the whole recording
            at = int(piece[0])
            calls.append(at)
            return [(f" w{at + i}", float(i), i + 0.5, 1.0) for i in range(len(piece) // 16000)]

        audio = np.repeat(np.arange(70, dtype=np.float32), 16000)
        segs, info = parakeet.Listener(hear).transcribe(audio, language="en", beam_size=5)
        self.assertIsNone(info)
        self.assertEqual(calls, [])           # nothing is heard before it is asked for
        first = next(segs)
        self.assertEqual(calls, [0])          # an early stop hears no more
        words = first.words + [w for s in segs for w in s.words]
        self.assertEqual([w.word for w in words], [f"w{i}" for i in range(70)])
        self.assertEqual(words[40].start, 40.0)

    def test_short_or_wordless_audio(self):
        hear = mock.Mock(return_value=[])
        self.assertEqual(list(parakeet.Listener(hear).transcribe(np.zeros(100, np.float32))[0]), [])
        hear.assert_not_called()
        segs = list(parakeet.Listener(hear).transcribe(np.zeros(16000, np.float32))[0])
        self.assertEqual([w for s in segs for w in s.words], [])

    def test_a_piece_heard_as_empty_is_heard_again(self):
        """Now and then the model gives nothing for 30 s of clear speech; a little silence before it helps."""
        got = []

        def hear(piece):
            got.append(piece)
            return [(" peace", 1.0, 1.4, 0.9), (" yes", 0.1, 0.5, 0.9)] if len(got) == 2 else []
        audio = np.ones(int(5 * 16000), np.float32)
        words = [w for s in parakeet.Listener(hear).transcribe(audio)[0] for w in s.words]
        self.assertEqual([len(p) for p in got], [80000, 84800])
        self.assertEqual(got[1][:4800].any(), False)
        self.assertEqual([(w.word, round(w.start, 2), round(w.end, 2)) for w in words],
                         [("peace", 0.7, 1.1), ("yes", 0.0, 0.2)])
        got.clear()
        list(parakeet.Listener(lambda p: got.append(p) or []).transcribe(np.zeros(80000, np.float32))[0])
        self.assertEqual(len(got), 1)  # silence is not heard twice

    # ---- the model files ----
    def tiny(self, contents):
        """FILES with two tiny kinds; returns (folder, a snapshot_download that writes `contents`)."""
        import hashlib
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        good = {"config.json": b"{}", "encoder.onnx": b"model"}
        files = {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in good.items()}
        patch = mock.patch.dict(parakeet.FILES, {"int8": ("org/para", "rev1", files)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

        def snapshot(repo, revision, cache_dir, allow_patterns, tqdm_class=None):  # like the real one: a file there is kept
            d = os.path.join(cache_dir, "models--org--para", "snapshots", "rev1")
            os.makedirs(d, exist_ok=True)
            for name in allow_patterns:
                if name in contents and not os.path.exists(os.path.join(d, name)):
                    with open(os.path.join(d, name), "wb") as f:
                        f.write(contents[name])
            return d
        return tmp.name, snapshot, good

    def test_model_dir_needs_every_file_in_full(self):
        folder, snapshot, good = self.tiny({"config.json": b"{}", "encoder.onnx": b"mode"})
        self.assertIsNone(parakeet.model_dir(folder, "int8"))
        d = snapshot("org/para", "rev1", folder, list(good))
        self.assertIsNone(parakeet.model_dir(folder, "int8"))  # one byte short
        with open(os.path.join(d, "encoder.onnx"), "wb") as f:
            f.write(b"model")
        self.assertEqual(parakeet.model_dir(folder, "int8"), d)

    def test_download_is_pinned(self):
        folder, snapshot, good = self.tiny({"config.json": b"{}", "encoder.onnx": b"model"})
        lines = []
        with mock.patch("huggingface_hub.snapshot_download", side_effect=snapshot) as get:
            d = parakeet.download(folder, "int8", log=lines.append)
        get.assert_called_once_with("org/para", revision="rev1", cache_dir=folder, allow_patterns=list(good),
                                    tqdm_class=mock.ANY)
        self.assertEqual(d, parakeet.model_dir(folder, "int8"))
        self.assertIn("downloading", lines[0])

    def test_download_in_a_program_without_a_console(self):
        """The installed Windows program has no stdout and stderr: a progress bar would fail there."""
        folder, snapshot, _good = self.tiny({"config.json": b"{}", "encoder.onnx": b"model"})

        def with_a_bar(*args, tqdm_class, **kw):
            for _ in tqdm_class(range(2)):
                pass
            return snapshot(*args, tqdm_class=tqdm_class, **kw)
        with mock.patch("huggingface_hub.snapshot_download", side_effect=with_a_bar), \
                mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            d = parakeet.download(folder, "int8")
        self.assertTrue(d)

    def test_download_checks_the_files(self):
        folder, snapshot, _good = self.tiny({"config.json": b"{}", "encoder.onnx": b"wrong"})
        with mock.patch("huggingface_hub.snapshot_download", side_effect=snapshot):
            with self.assertRaisesRegex(parakeet.ParakeetError, "checksum"):
                parakeet.download(folder, "int8")
        self.assertIsNone(parakeet.model_dir(folder, "int8"))

    def test_a_half_file_is_downloaded_again(self):
        folder, broken, good = self.tiny({"config.json": b"{}", "encoder.onnx": b"mo"})
        broken("org/para", "rev1", folder, list(good))
        _f, whole, _g = self.tiny({"config.json": b"{}", "encoder.onnx": b"model"})
        with mock.patch("huggingface_hub.snapshot_download", side_effect=whole):
            self.assertTrue(parakeet.download(folder, "int8"))

    def test_download_without_internet_is_said_plainly(self):
        folder, snapshot, _good = self.tiny({"config.json": b"{}"})  # part of it was here already
        for fails in (OSError("no route"), snapshot):  # the hub may also give the part that is on disk
            with self.subTest(fails=fails), mock.patch("huggingface_hub.snapshot_download", side_effect=fails):
                with self.assertRaisesRegex(parakeet.ParakeetError, "Could not download Parakeet.*internet"):
                    parakeet.download(folder, "int8")

    def test_size(self):
        self.assertEqual(parakeet.size_mb(["int8"]), 646)
        self.assertEqual(parakeet.size_mb(["int8", "fp16"]), 2075)  # the shared files count once
        self.assertEqual(parakeet.size_mb(["int8", "mlx"]), 3118)

    def test_the_processor_model(self):
        """onnx-asr's results (natural logarithms, no probabilities) become words."""
        result = types.SimpleNamespace(tokens=[" Go", " in", " pea", "ce"], timestamps=[1.0, 1.2, 1.4, 1.6],
                                       end_timestamps=[1.1, 1.3, 1.6, 1.8], logprobs=[0.0, 0.0, 0.0, -0.6931472])
        fake = types.ModuleType("onnx_asr")
        fake.load_model = mock.MagicMock()
        fake.load_model.return_value.with_timestamps.return_value.recognize.return_value = result
        with mock.patch.dict(sys.modules, {"onnx_asr": fake}):
            segs = list(parakeet.load_cpu("/p", 3).transcribe(np.zeros(16000, np.float32))[0])
        self.assertEqual([w.word for w in segs[0].words], ["Go", "in", "peace"])
        self.assertAlmostEqual(segs[0].words[2].probability, 0.5, places=5)
        _a, kw = fake.load_model.call_args
        self.assertEqual((kw["quantization"], kw["providers"]), ("int8", ["CPUExecutionProvider"]))
        self.assertEqual(kw["sess_options"].intra_op_num_threads, 3)

    # ---- MLX (Mac) ----
    def mac(self, version="15.0", machine="arm64", system="Darwin"):
        for name, value in (("system", system), ("machine", machine), ("mac_ver", (version, ("",) * 3, machine))):
            p = mock.patch.object(parakeet.platform, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_mlx_only_on_macos_15_with_apple_silicon(self):
        for system, machine, version, want in (("Darwin", "arm64", "15.0", True), ("Darwin", "arm64", "26.1", True),
                                               ("Darwin", "arm64", "14.7", False), ("Darwin", "x86_64", "15.0", False),
                                               ("Windows", "AMD64", "", False), ("Linux", "aarch64", "", False)):
            with self.subTest(system=system, version=version):
                self.mac(version, machine, system)
                self.assertIs(parakeet.mlx_supported(), want)

    def fake_mlx(self, metal=True):
        """mlx and parakeet_mlx made up; returns the model that from_pretrained gives."""
        mx = types.ModuleType("mlx.core")
        mx.metal = types.SimpleNamespace(is_available=lambda: metal)
        mx.array = lambda a: a
        mlx = types.ModuleType("mlx")
        mlx.core = mx
        pm, sound = types.ModuleType("parakeet_mlx"), types.ModuleType("parakeet_mlx.audio")
        sound.get_logmel = lambda x, args: self.assertEqual(x.dtype, np.float32)  # it only works with that
        token = lambda t, a, b, c: types.SimpleNamespace(text=t, start=a, end=b, duration=b - a, confidence=c)  # noqa: E731
        model = mock.MagicMock()
        model.generate.return_value = [types.SimpleNamespace(tokens=[token(" in", 1.0, 1.2, 0.9),
                                                                     token(" peace", 1.2, 1.8, 0.7)])]
        pm.from_pretrained = mock.Mock(return_value=model)
        p = mock.patch.dict(sys.modules, {"mlx": mlx, "mlx.core": mx, "parakeet_mlx": pm, "parakeet_mlx.audio": sound})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(parakeet._mlx_failed.clear)
        return model, pm

    def test_mlx_words(self):
        model, pm = self.fake_mlx()
        segs = list(parakeet.load_mlx("/m").transcribe(np.zeros(16000, np.float32))[0])
        self.assertEqual(segs[0].words, [("in", 1.0, 1.2, 0.9), ("peace", 1.2, 1.8, 0.7)])
        pm.from_pretrained.assert_called_once_with("/m")
        model.transcribe.assert_not_called()  # it looks for ffmpeg on PATH

    def test_mlx_stays_in_one_thread(self):
        """The app searches in a new thread for each build; MLX wants the thread it was loaded in."""
        import threading
        model, pm = self.fake_mlx()
        seen, words = [], model.generate.return_value
        pm.from_pretrained.side_effect = lambda path: seen.append(threading.get_ident()) or model
        model.generate.side_effect = lambda mel: seen.append(threading.get_ident()) or words
        listener = parakeet.load_mlx("/m")
        t = threading.Thread(target=lambda: list(listener.transcribe(np.zeros(16000, np.float32))[0]))
        t.start()
        t.join()
        self.assertEqual(len(seen), 3)
        self.assertEqual(len(set(seen)), 1)

    def test_mlx_is_put_away_at_the_end_of_the_program(self):
        import threading
        # Without this MLX ends the program with an abort, and a finished --build looks failed.
        model, _pm = self.fake_mlx()
        seen = []
        generate = model.generate
        model.generate = lambda mel: (seen.append(threading.get_ident()), generate(mel))[1]
        sys.modules["mlx.core"].clear_streams = lambda: seen.append(("cleared", threading.get_ident()))
        with mock.patch.object(parakeet.atexit, "register") as at_exit:
            parakeet.load_mlx("/m")
        at_exit.call_args.args[0](*at_exit.call_args.args[1:])
        self.assertEqual(seen[-1], ("cleared", seen[0]))  # in the thread that did the work

    def test_mlx_failing_is_logged_once(self):
        model, _pm = self.fake_mlx()
        model.generate.side_effect = RuntimeError("no memory")  # the second of silence fails
        lines = []
        self.assertIsNone(parakeet.load_mlx("/m", lines.append))
        self.assertEqual(len(lines), 1)
        self.assertIn("no memory", lines[0])

    def test_no_metal_no_mlx(self):
        _model, pm = self.fake_mlx(metal=False)
        self.assertIsNone(parakeet.load_mlx("/m"))
        pm.from_pretrained.assert_not_called()


class SpeechEngine(unittest.TestCase):
    """speech_engine in config.json: Whisper or Parakeet behind prelude._get_model."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.whisper = object()
        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = mock.Mock(return_value=self.whisper)
        self.listener = parakeet.Listener(lambda piece: [])
        self.load_cpu = mock.Mock(return_value=self.listener)
        for p in (mock.patch.dict(sys.modules, {"faster_whisper": fake}),
                  mock.patch.object(prelude, "_models_dir", return_value=self.tmp),
                  mock.patch.object(prelude, "_model_path", return_value=self.tmp),
                  mock.patch.object(parakeet, "model_dir", side_effect=lambda f, k: os.path.join(f, k)),
                  mock.patch.object(parakeet, "load_cpu", self.load_cpu),
                  mock.patch.object(parakeet, "mlx_supported", return_value=False),  # also when run on a Mac
                  mock.patch.object(parakeet, "_mlx_failed", []),
                  mock.patch.dict(prelude._models, clear=True), mock.patch.dict(prelude._model_on, clear=True),
                  mock.patch.object(prelude, "_logged_models", set())):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(prelude.set_speech, {})

    def test_parakeet_is_one_model_for_both_searches(self):
        prelude.set_speech({"speech_engine": "parakeet"})
        lines = []
        with mock.patch.dict(sys.modules, {"faster_whisper": None, "ctranslate2": None}):  # importing them fails
            a = prelude._get_model("", "base.en", log=lines.append)
            b = prelude._get_model("", "small.en", log=lines.append)
        self.assertIs(a, self.listener)
        self.assertIs(b, a)
        self.load_cpu.assert_called_once_with(os.path.join(self.tmp, "int8"), prelude.speech_threads())
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"^Model Parakeet: loaded from .* \(runs on the CPU, \d+ threads\)$")

    def test_switching_the_engine_takes_effect_at_the_next_search(self):
        for engine, want in (("whisper", self.whisper), ("parakeet", self.listener), ("whisper", self.whisper)):
            prelude.set_speech({"speech_engine": engine})
            self.assertIs(prelude._get_model("", "base.en"), want)

    def test_unknown_engine_is_whisper(self):
        for cfg in ({}, {"speech_engine": "x"}, {"speech_engine": None}):
            prelude.set_speech(cfg)
            self.assertEqual(prelude.speech_engine(), "whisper")
        prelude.set_speech({"speech_engine": "Parakeet"})
        self.assertEqual(prelude.speech_engine(), "parakeet")

    def test_cut_settings_with_whisper_are_unchanged(self):
        cfg = {"end_phrase": "in peace", "speech_device": "auto"}
        before = json.dumps(["Auto", True, {"end_phrase": "in peace"}], sort_keys=True)  # as 1.7.0 saved it
        self.assertEqual(builder.cut_settings(cfg, "Auto", True), before)
        self.assertEqual(builder.cut_settings({**cfg, "speech_engine": "whisper"}, "Auto", True), before)
        para = builder.cut_settings({**cfg, "speech_engine": "parakeet"}, "Auto", True)
        self.assertNotEqual(para, before)
        self.assertEqual(builder.cut_settings({**cfg, "speech_engine": "parakeet", "speech_device": "cpu"},
                                              "Auto", True), para)

    def test_find_end_with_parakeet(self):
        said = [(" Go", 10.0, 10.2, 1.0), (" in", 10.2, 10.4, 1.0), (" peace.", 10.4, 10.8, 1.0),
                (" Thanks", 12.0, 12.3, 1.0), (" be", 12.3, 12.4, 1.0), (" to", 12.4, 12.5, 1.0),
                (" God.", 12.5, 13.0, 1.0)]
        self.load_cpu.return_value = parakeet.Listener(lambda piece: said)
        prelude.set_speech({"speech_engine": "parakeet"})
        with mock.patch.object(prelude, "_read_audio", return_value=np.zeros(20 * 16000, np.float32)):
            _found, end, _note = prelude.find_end("x.wav", 20.0)
        self.assertAlmostEqual(end, 13.5)

    def files_on_disk(self, have, fails=()):
        """parakeet.model_dir and download with only the kinds in `have` on disk; returns what is fetched."""
        have, fetched = set(have), []
        parakeet.model_dir.side_effect = lambda f, k: os.path.join(f, k) if k in have else None

        def download(folder, kind, log=None):
            fetched.append(kind)
            if kind in fails:
                raise parakeet.ParakeetError(f"no {kind}")
            have.add(kind)
            return os.path.join(folder, kind)
        p = mock.patch.object(parakeet, "download", side_effect=download)
        p.start()
        self.addCleanup(p.stop)
        return fetched

    def test_the_processors_model_is_fetched_too(self):
        """It is what a later build without internet needs if MLX or the card fails."""
        with mock.patch.object(parakeet, "mlx_supported", return_value=True), \
                mock.patch.object(parakeet, "load_mlx", return_value="with mlx"):
            fetched = self.files_on_disk([])
            prelude.set_speech({"speech_engine": "parakeet"})
            self.assertEqual(prelude._get_model(), "with mlx")
            self.assertEqual(sorted(fetched), ["int8", "mlx"])
            prelude._models.clear()
            fetched, lines = self.files_on_disk(["mlx"], fails=["int8"]), []
            self.assertEqual(prelude._get_model(log=lines.append), "with mlx")  # only told
            self.assertTrue([x for x in lines if "no int8" in x], lines)

    def test_a_download_does_not_hold_up_whisper(self):
        import threading
        go, started = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        parakeet.model_dir.side_effect = lambda f, k: None
        with mock.patch.object(parakeet, "download", side_effect=lambda *a, **k: (started.set(), go.wait(10))):
            t = threading.Thread(target=prelude.fetch_speech, args=({"speech_engine": "parakeet"},), daemon=True)
            t.start()
            self.assertTrue(started.wait(5))
            self.assertEqual(prelude.speech_engine(), "whisper")  # a download changes nothing for a build
            got = []
            b = threading.Thread(target=lambda: got.append(prelude._get_model("", "base.en")), daemon=True)
            b.start()
            b.join(3)
            self.assertEqual(got, [self.whisper])

            # A build with Parakeet needs those files: it waits, but Cancel ends the wait.
            prelude.set_speech({"speech_engine": "parakeet"})
            stopper = audio.Stopper()

            def build():
                try:
                    with audio.stoppable(stopper):
                        prelude._get_model()
                except audio.Stopped:
                    got.append("stopped")
            b = threading.Thread(target=build, daemon=True)
            b.start()
            time.sleep(0.2)
            stopper.stop()
            b.join(3)
            self.assertEqual(got[-1], "stopped")
            go.set()
            t.join(5)

    def test_no_model_for_a_card_that_cannot_be_used_now(self):
        import gpu
        fetched = self.files_on_disk(["int8"])
        with mock.patch.object(prelude, "_device", return_value="cuda"), \
                mock.patch.object(gpu, "must_start_again", return_value=True), mock.patch.dict(gpu._failed, clear=True):
            prelude.set_speech({"speech_engine": "parakeet"})
            lines = []
            self.assertIs(prelude._get_model(log=lines.append), self.listener)
        self.assertEqual(fetched, [])
        self.assertIn("start the app again", " ".join(lines).lower())

    def test_the_files_that_are_missing_are_fetched(self):
        cfg = {"speech_engine": "parakeet"}
        parakeet.model_dir.side_effect = lambda f, k: None
        self.assertFalse(prelude.speech_ready(cfg))
        with mock.patch.object(parakeet, "download") as get:
            prelude.fetch_speech(cfg)
        self.assertEqual([c.args[:2] for c in get.call_args_list], [(self.tmp, "int8")])
        parakeet.model_dir.side_effect = lambda f, k: f
        self.assertTrue(prelude.speech_ready(cfg))

    def test_whisper_files_are_fetched_as_before(self):
        self.assertTrue(prelude.speech_ready({}))
        with mock.patch.object(prelude, "_model_path", return_value=None):
            self.assertFalse(prelude.speech_ready({}))
        with mock.patch.object(prelude, "_get_model") as get:
            prelude.fetch_speech({"models_folder": "m"})
        self.assertEqual([c.args[:2] for c in get.call_args_list], [("m", "base.en"), ("m", "small.en")])

    def test_adding_songs_uses_the_engine_of_the_settings(self):
        if add_songs is None:
            self.skipTest("PySide6 not installed")
        used = []
        window = types.SimpleNamespace(items=["a.mp3"], stop=False, q=mock.Mock(), rows={}, keep=False,
                                       models_folder="", min_words=6, get_edges=None, check_pd=False)
        with mock.patch.object(builder, "load_config", return_value={"speech_engine": "parakeet"}), \
                mock.patch.object(add_songs, "analyse", side_effect=lambda *a, **k: used.append(
                    prelude.speech_engine()) or {}):
            add_songs.SongReview.work(window)
        self.assertEqual(used, ["parakeet"])

    def test_a_new_mac_listens_with_mlx(self):
        prelude.set_speech({"speech_engine": "parakeet"})
        lines = []
        with mock.patch.object(parakeet, "mlx_supported", return_value=True), \
                mock.patch.object(parakeet, "load_mlx", return_value="with mlx") as load:
            self.assertEqual(prelude._get_model("", "base.en", log=lines.append), "with mlx")
            prelude.set_speech({"speech_engine": "parakeet"})
            prelude._get_model("", "small.en", log=lines.append)
        self.assertEqual(load.call_args.args[0], os.path.join(self.tmp, "mlx"))
        load.assert_called_once()
        self.load_cpu.assert_not_called()
        self.assertIn("(runs on the Mac's graphics processor)", lines[0])

    def test_mlx_failing_means_the_processor(self):
        def fails(path, log=None):
            parakeet._mlx_failed.append("x")
        with mock.patch.object(parakeet, "mlx_supported", return_value=True), \
                mock.patch.object(parakeet, "load_mlx", side_effect=fails) as load:
            for _ in range(2):
                prelude.set_speech({"speech_engine": "parakeet"})
                self.assertIs(prelude._get_model("", "base.en"), self.listener)
        load.assert_called_once()

    def test_mlx_not_imported_on_14(self):
        prelude.set_speech({"speech_engine": "parakeet"})
        with mock.patch.object(parakeet, "mlx_supported", return_value=False), \
                mock.patch.dict(sys.modules, {"parakeet_mlx": None, "mlx": None}):
            self.assertIs(prelude._get_model("", "base.en"), self.listener)

    def test_kinds_on_a_new_mac(self):
        with mock.patch.object(parakeet, "mlx_supported", return_value=True):
            self.assertEqual(prelude.engine_kinds({"speech_engine": "parakeet"}), ["int8", "mlx"])
            self.assertEqual(prelude.engine_kinds({"speech_engine": "parakeet", "speech_device": "cpu"}), ["int8"])

    def selftest(self, *args, cfg=None):
        import app
        import contextlib
        import io
        out = io.StringIO()
        with mock.patch.object(builder, "load_config", return_value=cfg or {}), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit) as end:
            app._selftest(["app", "--selftest", *args])
        return end.exception.code, out.getvalue()

    def test_selftest_of_parakeet(self):
        code, out = self.selftest("parakeet")
        self.assertEqual(code, 0, out)
        self.assertIn("selftest: model Parakeet: PRESENT before load", out)
        self.assertIn("selftest: Parakeet: runs on the CPU", out)
        self.assertNotIn("base.en", out)
        self.load_cpu.side_effect = RuntimeError("broken")
        prelude._models.clear()
        code, out = self.selftest("parakeet")
        self.assertEqual(code, 1)
        self.assertIn("FAILED to load (broken)", out)

    def test_selftest_checks_the_engine_of_the_settings(self):
        _code, out = self.selftest()
        self.assertIn("selftest: model base.en: PRESENT before load", out)
        self.assertNotIn("Parakeet", out)
        _code, out = self.selftest(cfg={"speech_engine": "parakeet"})
        self.assertIn("selftest: Parakeet: runs on", out)

    def test_the_searches_use_the_engine_of_the_settings(self):
        cfg = {"speech_engine": "parakeet"}
        used = []
        with mock.patch.object(prelude, "find_start", side_effect=lambda *a, **k: used.append(
                prelude.speech_engine()) or (None, 0.0, "")):
            builder.find_service_start("x.wav", cfg, "Auto", log=lambda m: None)
        with mock.patch.object(prelude, "find_end", side_effect=lambda *a, **k: used.append(
                prelude.speech_engine()) or (None, 9.0, "")), \
                mock.patch.object(audio, "duration", return_value=9.0):
            builder.find_service_end("x.wav", cfg, 0.0, log=lambda m: None)
        self.assertEqual(used, ["parakeet", "parakeet"])


class CompareEngines(unittest.TestCase):
    """tools/compare_engines.py: both engines on the same recordings."""

    def setUp(self):
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.abspath(prelude.__file__)), "tools", "compare_engines.py")
        spec = importlib.util.spec_from_file_location("compare_engines", path)
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)

    def test_compare_engines(self):
        def find(path, engine, device):
            if path == "b.mkv" and engine == "whisper":
                raise RuntimeError("no sound")
            return {"start": 60.0 if engine == "whisper" else 61.5, "end": 3600.0, "seconds": 9.0, "note": "ok"}
        rows = self.tool.compare(["a.mkv", "b.mkv"], "cpu", find=find)
        self.assertEqual([(r["file"], r["engine"]) for r in rows],
                         [("a.mkv", "whisper"), ("a.mkv", "parakeet"), ("b.mkv", "whisper"), ("b.mkv", "parakeet")])
        self.assertIn("no sound", rows[2]["note"])
        self.assertIsNone(rows[2]["start"])
        text = self.tool.table(rows)
        self.assertIn("+1.5", text)
        self.assertIn("1:01.5", text)

    def test_one_run_leaves_the_users_files_alone(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as here:
            def start(path, cfg, mode, log):
                self.assertEqual((cfg["speech_engine"], cfg["speech_device"]), ("parakeet", "cpu"))
                with open(os.path.join(builder.data_dir(), "start_words.txt"), "w") as f:
                    f.write("0:01 good")
                return 1.0
            with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}), \
                    mock.patch.object(builder, "load_config", return_value={"end_phrase": "in peace"}), \
                    mock.patch.object(builder, "find_service_start", side_effect=start), \
                    mock.patch.object(builder, "find_service_end", return_value=None):
                got = self.tool.one(os.path.join("x", "svc.mkv"), "parakeet", "cpu", here)
                self.assertEqual(os.environ["CHURCHRADIO_DATA_DIR"], d)
            self.assertEqual((got["start"], got["end"]), (1.0, None))
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(os.listdir(here), ["svc parakeet start words.txt"])


class Paths(unittest.TestCase):
    """The user's files live in their own folder, never in the (read-only) program folder."""

    def test_data_dir_override_and_windows_default(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": os.path.join(d, "mine")}):
                self.assertEqual(paths.data_dir(), os.path.join(d, "mine"))
                self.assertTrue(os.path.isdir(os.path.join(d, "mine")))
            env = {"CHURCHRADIO_DATA_DIR": "", "APPDATA": os.path.join(d, "Roaming")}
            with mock.patch.dict(os.environ, env), mock.patch.object(paths.sys, "platform", "win32"):
                self.assertEqual(paths.data_dir(), os.path.join(d, "Roaming", "ChurchRadio Studio"))

    def test_models_folder_on_windows(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"PROGRAMDATA": d}), \
                    mock.patch.object(prelude.platform, "system", return_value="Windows"):
                self.assertEqual(prelude.fixed_models_dir(), os.path.join(d, "ChurchRadio Studio", "models"))

    def test_mac_and_linux_folders(self):
        with tempfile.TemporaryDirectory() as d:
            home = os.path.join(d, "home")
            # USERPROFILE: where Python finds "~" when the tests run on Windows.
            env = {"CHURCHRADIO_DATA_DIR": "", "HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": "",
                   "XDG_CACHE_HOME": ""}
            with mock.patch.dict(os.environ, env):
                with mock.patch.object(paths.sys, "platform", "darwin"):
                    self.assertEqual(paths.data_dir(),
                                     os.path.join(home, "Library", "Application Support", "ChurchRadio Studio"))
                with mock.patch.object(paths.sys, "platform", "linux"):
                    self.assertEqual(paths.data_dir(), os.path.join(home, ".config", "churchradio-studio"))
                    with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(d, "xdg")}):
                        self.assertEqual(paths.data_dir(), os.path.join(d, "xdg", "churchradio-studio"))
                with mock.patch.object(prelude.platform, "system", return_value="Darwin"):
                    self.assertEqual(prelude.fixed_models_dir(),
                                     os.path.join("/Users/Shared", "ChurchRadio Studio", "models"))
                with mock.patch.object(prelude.platform, "system", return_value="Linux"):
                    self.assertEqual(prelude.fixed_models_dir(),
                                     os.path.join(home, ".cache", "churchradio-studio", "models"))

    def test_mac_app_keeps_ffmpeg_and_licenses_in_resources(self):
        app = os.path.join("/Applications", "ChurchRadio Studio.app", "Contents")
        with mock.patch.object(paths.sys, "platform", "darwin"), \
                mock.patch.object(paths.sys, "frozen", True, create=True), \
                mock.patch.object(paths.sys, "executable", os.path.join(app, "MacOS", "ChurchRadio-Studio")):
            self.assertTrue(paths.mac_app())
            self.assertEqual(paths.resources_dir(), os.path.join(app, "Resources"))
        self.assertFalse(paths.mac_app())  # from the source code
        self.assertEqual(paths.resources_dir(), paths.program_dir())

    def test_user_files_go_to_the_data_folder(self):
        with tempfile.TemporaryDirectory() as d:
            prog, data = os.path.join(d, "Program Files"), os.path.join(d, "AppData")
            os.makedirs(prog)
            with open(os.path.join(prog, "config.json"), "w") as fh:
                fh.write('{"intro": "x"}')
            with mock.patch.object(builder, "bundled_dir", return_value=prog), \
                    mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": data}):
                self.assertEqual(builder.load_config(), {"intro": "x"})
                self.assertEqual(builder.songs_csv(), os.path.join(data, "songs.csv"))
                self.assertTrue(os.path.isfile(os.path.join(data, "config.json")))

    def test_ffmpeg_installed_with_the_app_is_used_first(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "ffmpeg"))
            exe = "ffmpeg" + (".exe" if sys.platform == "win32" else "")
            mine = os.path.join(d, "ffmpeg", exe)
            open(mine, "w").close()
            with mock.patch.object(audio, "_tools", {}), \
                    mock.patch.object(paths, "program_dir", return_value=d), \
                    mock.patch.object(audio.subprocess, "run") as run:
                self.assertEqual(audio.find_tool("ffmpeg"), mine)
                self.assertEqual(audio.find_tool("ffmpeg"), mine)
                self.assertEqual(run.call_count, 1)  # checked once, then remembered

    def test_ffmpeg_in_the_mac_app_and_from_homebrew(self):
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "Resources")
            os.makedirs(os.path.join(res, "ffmpeg"))
            mine = os.path.join(res, "ffmpeg", "ffmpeg")
            open(mine, "w").close()
            with mock.patch.object(audio, "_tools", {}), mock.patch.object(audio.sys, "platform", "darwin"), \
                    mock.patch.object(paths, "program_dir", return_value=os.path.join(d, "MacOS")), \
                    mock.patch.object(paths, "resources_dir", return_value=res), \
                    mock.patch.object(audio.subprocess, "run"):
                self.assertEqual(audio.find_tool("ffmpeg"), mine)
            # Started from the Dock, a Mac app has no Homebrew on PATH: its folder is tried anyway.
            os.remove(mine)
            brew = os.path.join("/opt/homebrew/bin", "ffmpeg")
            with mock.patch.object(audio, "_tools", {}), mock.patch.object(audio.sys, "platform", "darwin"), \
                    mock.patch.object(paths, "program_dir", return_value=d), \
                    mock.patch.object(paths, "resources_dir", return_value=d), \
                    mock.patch.object(audio.shutil, "which", return_value=None), \
                    mock.patch.object(audio.os.path, "exists", side_effect=lambda p: p == brew), \
                    mock.patch.object(audio.subprocess, "run"):
                self.assertEqual(audio.find_tool("ffmpeg"), brew)
            with mock.patch.object(audio, "_tools", {}), mock.patch.object(audio.sys, "platform", "linux"), \
                    mock.patch.object(paths, "program_dir", return_value=d), \
                    mock.patch.object(paths, "resources_dir", return_value=d), \
                    mock.patch.object(audio.shutil, "which", return_value=None), \
                    mock.patch.object(audio.os.path, "exists", return_value=False):
                with self.assertRaisesRegex(RuntimeError, "apt install ffmpeg"):
                    audio.find_tool("ffmpeg")


class ModelsFolder(unittest.TestCase):
    """The speech models live in one fixed folder per PC; first run downloads, later runs load offline."""

    def _mk(self, folder, name="base.en"):
        # faster-whisper/huggingface_hub layout: <root>/models--Systran--faster-whisper-<name>/snapshots/<hash>/
        d = os.path.join(folder, f"models--Systran--faster-whisper-{name}", "snapshots", "abc123")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "model.bin"), "w") as f:
            f.write("x")
        with open(os.path.join(d, "config.json"), "w") as f:
            f.write("{}")
        return d

    def test_config_folder_copied_across_once_and_kept(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "cfg")
            model = self._mk(cfg)
            fixed = os.path.join(d, "fixed")  # stand-in for C:\\ProgramData\\... so the real folder is never touched
            with mock.patch.object(prelude, "fixed_models_dir", return_value=fixed), \
                    mock.patch.object(prelude, "_app_base_dir", return_value=os.path.join(d, "app")):
                self.assertEqual(prelude._models_dir(cfg), fixed)
                self.assertTrue(prelude._model_ready(fixed, "base.en"))  # copied across
                self.assertTrue(os.path.isfile(os.path.join(model, "model.bin")))  # source untouched
                # a model already in the fixed folder is never overwritten by a second run
                marker = [os.path.join(r, "model.bin") for r, _d, f in os.walk(fixed) if "model.bin" in f][0]
                with open(marker, "w") as fh:
                    fh.write("changed")
                self.assertEqual(prelude._models_dir(cfg), fixed)
                with open(marker) as fh:
                    self.assertEqual(fh.read(), "changed")

    def test_copy_out_default_logs_only_when_copied(self):
        with tempfile.TemporaryDirectory() as d:
            src, app = os.path.join(d, "bundle"), os.path.join(d, "app")
            os.makedirs(src)
            os.makedirs(app)
            with open(os.path.join(src, "config.json"), "w") as fh:
                fh.write("{}")
            with mock.patch.object(builder, "bundled_dir", return_value=src), \
                    mock.patch.object(builder, "data_dir", return_value=app):
                self.assertTrue(builder.copy_out_default("config.json"))  # first run: copied
                with open(os.path.join(app, "config.json"), "w") as fh:
                    fh.write('{"mine": 1}')
                self.assertEqual(builder.copy_out_default("config.json"), "")  # kept, not reported
                logged = []
                builder.ensure_user_files(log=logged.append)
                self.assertEqual(logged, [])
                with open(os.path.join(app, "config.json")) as fh:
                    self.assertEqual(fh.read(), '{"mine": 1}')

    def test_folder_order_fixed_when_config_missing(self):
        with tempfile.TemporaryDirectory() as d:
            fixed = os.path.join(d, "fixed")  # stand-in for C:\ProgramData\... so the real folder is never touched
            with mock.patch.object(prelude, "fixed_models_dir", return_value=fixed):
                # a non-existent config path falls back to the fixed per-PC folder
                self.assertEqual(prelude._models_dir(os.path.join(d, "nope")), fixed)

    def test_model_ready_detects_model(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "m")
            os.makedirs(folder)
            self.assertFalse(prelude._model_ready(folder, "base.en"))  # nothing there yet
            self._mk(folder)
            self.assertTrue(prelude._model_ready(folder, "base.en"))
            self.assertFalse(prelude._model_ready(folder, "small.en"))  # a different model is not "there"

    def test_present_model_loads_from_disk_no_download(self):
        """Model files present -> load from the discovered path (no download), log says 'loaded from'."""
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "m")
            self._mk(folder)
            fixed = os.path.join(d, "fixed")  # stand-in for C:\\ProgramData\\... so the real folder is never touched
            calls = []

            class FakeWhisper:
                def __init__(self, source, **kw):
                    self.source = source
                    calls.append((source, kw))

            import prelude as P
            P._models = {}
            P._logged_models = set()
            import builtins
            real_import = builtins.__import__
            def fake_import(name, *a, **kw):
                if name == "faster_whisper":
                    mod = type(sys)("faster_whisper")
                    mod.WhisperModel = FakeWhisper
                    return mod
                return real_import(name, *a, **kw)
            builtins.__import__ = fake_import
            try:
                with mock.patch.object(P, "fixed_models_dir", return_value=fixed), \
                        mock.patch.object(P, "_app_base_dir", return_value=os.path.join(d, "app")):
                    P._get_model(folder, "base.en", log=lambda m: calls.append(("LOG", m)))
            finally:
                builtins.__import__ = real_import
            self.assertEqual(len(calls), 2)
            loaded, kw = calls[0]
            self.assertIn("models--Systran--faster-whisper-base.en", loaded)  # the real snapshot path
            self.assertNotIn("download_root", kw)  # loaded from disk: nothing to download
            self.assertIn("loaded from", calls[1][1])

    def test_missing_model_downloads_once(self):
        """Model files missing -> download by name to the folder, log says 'downloading'."""
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "m")
            os.makedirs(folder)
            fixed = os.path.join(d, "fixed")  # stand-in for C:\\ProgramData\\... so the real folder is never touched
            calls = []

            class FakeWhisper:
                def __init__(self, source, **kw):
                    self.source = source
                    calls.append((source, kw))

            import prelude as P
            P._models = {}
            P._logged_models = set()
            import builtins
            real_import = builtins.__import__
            def fake_import(name, *a, **kw):
                if name == "faster_whisper":
                    mod = type(sys)("faster_whisper")
                    mod.WhisperModel = FakeWhisper
                    return mod
                return real_import(name, *a, **kw)
            builtins.__import__ = fake_import
            try:
                with mock.patch.object(P, "fixed_models_dir", return_value=fixed), \
                        mock.patch.object(P, "_app_base_dir", return_value=os.path.join(d, "app")):
                    P._get_model(folder, "base.en", log=lambda m: calls.append(("LOG", m)))
            finally:
                builtins.__import__ = real_import
            src, kw = calls[0]
            self.assertEqual(src, "base.en")  # a model name: faster-whisper downloads it
            self.assertEqual(kw.get("download_root"), fixed)  # into the fixed folder
            self.assertIn("downloading to", calls[1][1])
            self.assertIn("first run only", calls[1][1])


if __name__ == "__main__":
    unittest.main()


try:
    import songs_window  # noqa: E402  (needs PySide6)
except ImportError:  # pragma: no cover
    songs_window = None


@unittest.skipIf(songs_window is None, "PySide6 not installed")
class SongsWindowHelpers(unittest.TestCase):
    def test_labels(self):
        r = {"file": os.path.join("x", "1-03 Organ.mp3"), "title": "", "seasons": "holyweek;lent"}
        self.assertEqual(songs_window.title_of(r), "1-03 Organ")
        self.assertEqual(songs_window.seasons_text(r), "Holy Week, Lent")
        self.assertEqual(songs_window.seasons_text({"seasons": ""}), "General")

    def test_show_and_find(self):
        on = {"file": "Amazing Grace.mp3", "title": "", "enabled": "yes", "words": "40"}
        organ = {"file": "1-03.mp3", "title": "Organ piece", "enabled": "no", "words": "1"}
        unchecked = {"file": "New.mp3", "title": "", "enabled": "yes", "words": ""}
        m = songs_window.matches
        self.assertEqual([m(r, "On", "") for r in (on, organ, unchecked)], [True, False, True])
        self.assertEqual([m(r, "Off", "") for r in (on, organ, unchecked)], [False, True, False])
        self.assertEqual([m(r, "No words", "") for r in (on, organ, unchecked)], [False, True, False])
        self.assertTrue(m(organ, "All songs", "ORGAN"))
        self.assertTrue(m(on, "All songs", "grace"))
        self.assertFalse(m(on, "All songs", "organ"))

    def test_public_domain_and_permission(self):
        pd = {"file": "a.mp3", "public_domain": "yes"}
        cc = {"file": "b.mp3", "public_domain": "allowed"}
        licensed = {"file": "c.mp3", "public_domain": "no", "permission": "CCLI Streaming License 123456"}
        no = {"file": "d.mp3", "public_domain": "no"}
        check = {"file": "e.mp3", "public_domain": "check"}
        typed_only = {"file": "f.mp3", "permission": "letter from the writer"}
        new = {"file": "g.mp3"}
        songs = (pd, cc, licensed, no, check, typed_only, new)
        m = songs_window.matches
        self.assertEqual([songs_window.pd_label(r) for r in songs],
                         ["Yes", "Allowed", "Allowed", "No", "Check", "Allowed", ""])
        self.assertEqual([songs_window.broadcast_label(r) for r in songs],
                         ["Public domain", "Allowed", "Allowed", "Needs permission", "Check", "Allowed", ""])
        self.assertEqual([m(r, "Public domain", "") for r in songs], [True, False, False, False, False, False, False])
        self.assertEqual([m(r, "Allowed to broadcast", "") for r in songs],
                         [True, True, True, False, False, True, False])
        self.assertEqual([m(r, "Needs permission", "") for r in songs],
                         [False, False, False, True, True, False, False])
        self.assertEqual([m(r, "Not looked up", "") for r in songs],
                         [False, False, False, False, False, False, True])


try:
    import setup_wizard  # noqa: E402  (needs PySide6)
except ImportError:  # pragma: no cover
    setup_wizard = None


@unittest.skipIf(setup_wizard is None, "PySide6 not installed")
class SetupWizardModule(unittest.TestCase):
    def test_pages(self):
        self.assertTrue(callable(setup_wizard.SettingsForm.page_welcome))
        self.assertFalse(hasattr(setup_wizard.SettingsForm, "import_old"))


class SaveConfig(unittest.TestCase):
    def test_save_and_output_name(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}):
            builder.save_config({"broadcast_name": "St. Paul's Radio", "intro": ""})
            with open(os.path.join(d, "config.json"), encoding="utf-8") as fh:
                self.assertIn("St. Paul's Radio", fh.read())
            self.assertFalse(os.path.exists(os.path.join(d, "config.json.tmp")))
        self.assertEqual(builder.output_name({"broadcast_name": "WXYZ"}, D(2026, 11, 15)), "WXYZ 2026-11-15.mp3")
        self.assertEqual(builder.output_name({}, D(2026, 11, 15)), "Church Radio 2026-11-15.mp3")

    def test_date_formats(self):
        """date_format: how the date is written in the MP3's file name and title."""
        d = D(2027, 3, 7)
        shown = {fmt: builder.format_date(d, fmt) for _style, formats in builder.DATE_FORMATS for fmt in formats}
        self.assertEqual(len(set(shown.values())), len(shown))  # no two formats look the same
        self.assertEqual([shown[f] for f in ("YYYY-MM-DD", "MM-DD-YYYY", "DD.MM.YYYY", "MM-DD-YY", "YYYYMMDD")],
                         ["2027-03-07", "03-07-2027", "07.03.2027", "03-07-27", "20270307"])
        self.assertEqual([shown[f] for f in ("MMMM D, YYYY", "D MMMM YYYY", "dddd, MMMM D, YYYY", "ddd, MMM D, YYYY")],
                         ["March 7, 2027", "7 March 2027", "Sunday, March 7, 2027", "Sun, Mar 7, 2027"])
        self.assertEqual(builder.format_date(D(2026, 12, 25), "dddd D MMMM YYYY"), "Friday 25 December 2026")
        for style, formats in builder.DATE_FORMATS:
            self.assertTrue(len(formats) >= 5 and all(builder.date_style(f) == style for f in formats))
        cfg = {"broadcast_name": "WXYZ", "date_format": "MMMM D, YYYY"}
        self.assertEqual(builder.output_name(cfg, d), "WXYZ March 7, 2027.mp3")
        self.assertEqual(builder.output_title(cfg, d), "WXYZ Broadcast March 7, 2027")
        # Typed in config.json: signs a file name cannot hold become "-", but stay in the title.
        cfg["date_format"] = "M/D/YYYY"
        self.assertEqual((builder.output_name(cfg, d), builder.output_title(cfg, d)),
                         ("WXYZ 3-7-2027.mp3", "WXYZ Broadcast 3/7/2027"))
        self.assertEqual(builder.date_style("M/D/YYYY"), "Short")
        for bad in ("", None, "no date in it", 7):
            self.assertEqual(builder.output_name({"date_format": bad}, d), "Church Radio 2027-03-07.mp3")

    def test_mp3_is_whole_or_not_there(self):
        """The MP3 gets its name only when it is whole: a run that fails or is stopped leaves the
        broadcast made before as it was, and no half MP3."""
        if not _has_ffmpeg():
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as d:
            a, out = os.path.join(d, "a.mp3"), os.path.join(d, "out.mp3")
            _tone(a, [("tone", 3)])
            self.assertAlmostEqual(audio.join_to_mp3([a], out, compression={"enabled": False}), 3.0, delta=0.3)
            self.assertEqual(sorted(os.listdir(d)), ["a.mp3", "out.mp3"])
            before = os.path.getsize(out)
            self.assertRaises(RuntimeError, audio.join_to_mp3, [a, os.path.join(d, "missing.mp3")], out)
            self.assertEqual((sorted(os.listdir(d)), os.path.getsize(out)), (["a.mp3", "out.mp3"], before))

            long = os.path.join(d, "long.wav")
            _tone(long, [("tone", 1800)])
            stopper = audio.Stopper()
            with audio.stoppable(stopper):
                with self.assertRaises(audio.Stopped):  # stopped while ffmpeg writes
                    audio.join_to_mp3([long], out, progress=lambda sec: stopper.stop())
                self.assertRaises(audio.Stopped, audio.duration, a)  # and nothing more is started
            self.assertEqual((sorted(os.listdir(d)), os.path.getsize(out)), (["a.mp3", "long.wav", "out.mp3"], before))
            self.assertAlmostEqual(audio.duration(a), 3.0, delta=0.3)  # outside the with: not stopped

    def test_stopping_does_not_spoil_the_song_list(self):
        """Stopped is not an error of one song that is logged and passed over."""
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "a.mp3"), "wb").close()
            csv = os.path.join(d, "songs.csv")

            def stopped(_file):
                raise audio.Stopped()

            self.assertRaises(audio.Stopped, catalog.update, csv, [d], stopped, lambda m: None)
            self.assertFalse(os.path.exists(csv))

    def test_build_without_intro_or_song_folders(self):
        if not _has_ffmpeg():
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}):
            svc = os.path.join(d, "service.wav")
            _tone(svc, [("tone", 3)])
            cfg = {"intro": "", "song_folders": [], "output_folder": d, "target_minutes": 5,
                   "compression": {"enabled": False}, "broadcast_name": "Test"}
            out = builder.build(svc, cfg=cfg, date=D(2026, 11, 15), log=lambda m: None,
                                start_mode="Keep start", cut_end=False)
            self.assertEqual(os.path.basename(out), "Test 2026-11-15.mp3")
            self.assertAlmostEqual(audio.duration(out), 3.0, delta=0.3)

    def test_build_with_cuts_set_by_hand(self):
        """Cuts from the window: the app does not listen for the start and end, the service is
        cut there, the window is told how far the MP3 is, and making it again leaves one line
        in the history."""
        if not _has_ffmpeg():
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}):
            svc = os.path.join(d, "service.wav")
            _tone(svc, [("tone", 10)])
            cfg = {"intro": "", "song_folders": [], "output_folder": d, "target_minutes": 5,
                   "compression": {"enabled": False}, "broadcast_name": "Test"}
            told = []
            with mock.patch.object(builder, "find_service_start", side_effect=AssertionError("listened")), \
                    mock.patch.object(builder, "find_service_end", side_effect=AssertionError("listened")):
                for cuts, length in (((2.0, 8.0), 6.0), ((0.0, None), 10.0)):
                    out = builder.build(svc, cfg=cfg, date=D(2026, 11, 15), log=lambda m: None, cuts=cuts,
                                        tell=lambda what, value: told.append((what, value)))
                    self.assertAlmostEqual(audio.duration(out), length, delta=0.3)
                self.assertRaises(RuntimeError, builder.build, svc, cfg=cfg, date=D(2026, 11, 15),
                                  log=lambda m: None, cuts=(8.0, 2.0))
            self.assertEqual(told[:2], [("start", 2.0), ("end", 8.0)])
            done = [v for what, v in told if what == "mp3"]
            self.assertTrue(done and all(0.0 <= v <= 1.0 for v in done) and done[-1] > 0.5)
            self.assertEqual(len(builder.load_history()), 1)

    def test_find_cuts_and_history_of_a_broadcast_made_again(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": d}), \
                mock.patch.object(builder, "find_service_start", return_value=540.0), \
                mock.patch.object(builder, "find_service_end", return_value=4000.0) as end:
            told = []
            tell = lambda what, value: told.append((what, value))  # noqa: E731
            self.assertEqual(builder.find_cuts("s.mkv", {}, "Auto", True, lambda m: None, tell), (540.0, 4000.0))
            self.assertEqual(builder.find_cuts("s.mkv", {}, "Auto", False, lambda m: None, tell), (540.0, None))
            self.assertEqual((end.call_count, told[-1]), (1, ("end", None)))
            builder.save_history(D(2026, 11, 8), ["a.mp3"], "old.mp3")
            builder.save_history(D(2026, 11, 15), ["b.mp3"], "new.mp3")
            self.assertEqual(builder.recent_songs(4), {"a.mp3", "b.mp3"})
            self.assertEqual(builder.recent_songs(4, not_output="new.mp3"), {"a.mp3"})  # its songs may be used again
            builder.save_history(D(2026, 11, 15), ["c.mp3"], "new.mp3")
            self.assertEqual([e["songs"] for e in builder.load_history()], [["a.mp3"], ["c.mp3"]])

    def test_mp3_progress_lines_and_clip(self):
        self.assertEqual(audio.progress_seconds("out_time_us=12500000\n"), 12.5)
        self.assertEqual(audio.progress_seconds("out_time_ms=3000000"), 3.0)
        self.assertIsNone(audio.progress_seconds("out_time_us=N/A"))
        self.assertIsNone(audio.progress_seconds("progress=continue"))
        if _has_ffmpeg():
            with tempfile.TemporaryDirectory() as d:
                svc = os.path.join(d, "service.mp3")
                _tone(svc, [("tone", 10)])
                clip = audio.cut_clip(svc, os.path.join(d, "piece.wav"), 4.0, 3.0)
                self.assertAlmostEqual(audio.duration(clip), 3.0, delta=0.2)


import identify  # noqa: E402

HYMNS = identify.load_hymns(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hymns.csv"))


class Identify(unittest.TestCase):
    def test_hymn_list_loads_and_seasons_are_known(self):
        self.assertGreater(len(HYMNS), 100)
        known = set(cy.SEASONS) | {sc.PATRIOTIC}
        for h in HYMNS:
            self.assertTrue(set(h["seasons"]) <= known, h["title"])
            self.assertTrue(h["lines"] or len(h["title_tokens"]) >= 2, h["title"])

    def test_lyrics_match_even_when_misheard(self):
        filler = " ".join(["the lord is good and his mercy endures forever"] * 20)
        for heard, want in [("a mazing grays how sweet the sound that saved a wretch like me", "Amazing Grace"),
                            ("silent night holy night all his calm all is bright", "Silent Night"),
                            ("o beautiful for spacious skies for amber waves of grain", "America the Beautiful"),
                            ("and he will raise you up on eagles wings bear you on the breath of dawn", "On Eagle's Wings")]:
            h, sure, _ = identify.match_hymn(filler + " " + heard + " " + filler, HYMNS)
            self.assertEqual(h and h["title"], want)
            self.assertGreaterEqual(sure, identify.LINE_MIN)
        self.assertIsNone(identify.match_hymn(filler + " we will walk in the light together", HYMNS)[0])

    def test_title_only_songs_match_when_the_title_is_sung(self):
        # songs still under copyright are listed by title only: the sung title still finds them
        byt = {h["title"]: h for h in HYMNS}
        self.assertEqual(byt["Here I Am Lord"]["lines"], [])
        h, sure, _ = identify.match_hymn("and here i am lord is it i lord i have heard you calling", HYMNS)
        self.assertEqual(h and h["title"], "Here I Am Lord")
        self.assertIsNone(identify.match_hymn("he lives within my heart and soul", HYMNS)[0])  # too short a title

    def test_title_priority_and_seasons(self):
        heard = "o come o come emmanuel and ransom captive israel"
        r = identify.identify("x/Track 07.mp3", HYMNS, {"title": "Track 07"}, heard)
        self.assertEqual((r["title"], r["seasons"], r["hymn"]), ("O Come O Come Emmanuel", ["advent"], "O Come O Come Emmanuel"))
        self.assertIn("lyrics", r["how"])
        r = identify.identify("x/03.mp3", HYMNS, {"title": "O Come, O Come, Emmanuel"}, heard)
        self.assertEqual(r["title"], "O Come, O Come, Emmanuel")   # good tags are kept
        self.assertIn("tags in the file + lyrics", r["how"])
        r = identify.identify("x/1-07 Christmas Medley.mp3", HYMNS, {}, "la la la")
        self.assertEqual((r["title"], r["seasons"], r["how"]), ("Christmas Medley", ["christmas"], "file name"))
        r = identify.identify("x/a.mp3", HYMNS, {}, heard, known_title="My own title")
        self.assertEqual(r["title"], "My own title")

    def test_file_names_and_generic_tags(self):
        self.assertEqual(identify.title_from_filename("1-03_Amazing_Grace (live).mp3"), "Amazing Grace (live)")
        self.assertEqual(identify.title_from_filename("03 - Holy Night.mp3"), "Holy Night")
        self.assertEqual([t for t in ("Track 03", "Audio 1", "Untitled", "07", "Amazing Grace")
                          if identify.useful_title(t)], ["Amazing Grace"])

    def test_church_hymns_add_and_replace(self):
        with tempfile.TemporaryDirectory() as d:
            mine = os.path.join(d, "hymns.csv")
            with open(mine, "w", encoding="utf-8") as fh:
                fh.write("title,first_line,also,seasons\nOur Parish Song,We gather on the prairie wide,,\n"
                         "Silent Night,Silent night holy night,,advent\n")
            hymns = identify.load_hymns(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hymns.csv"), mine)
            byt = {h["title"]: h for h in hymns}
            self.assertIn("Our Parish Song", byt)
            self.assertEqual(byt["Silent Night"]["seasons"], ["advent"])

    @unittest.skipUnless(_has_ffmpeg(), "ffmpeg not installed")
    def test_read_tags(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.mp3")
            import subprocess
            subprocess.run([audio.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=1",
                            "-metadata", "title=Beautiful Savior", "-metadata", "artist=Bethany Choir", p], check=True)
            self.assertEqual(identify.read_tags(p), {"title": "Beautiful Savior", "artist": "Bethany Choir"})


try:
    import add_songs  # noqa: E402  (needs PySide6)
except ImportError:  # pragma: no cover
    add_songs = None


@unittest.skipIf(add_songs is None, "PySide6 not installed")
class AddSongsHelpers(unittest.TestCase):
    def test_unique_path(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(add_songs.unique_path(d, "a.mp3"), os.path.join(d, "a.mp3"))
            open(os.path.join(d, "a.mp3"), "w").close()
            self.assertEqual(add_songs.unique_path(d, "a.mp3"), os.path.join(d, "a (2).mp3"))

    def test_analyse_turns_off_songs_without_words(self):
        with mock.patch.object(add_songs.audio, "duration", return_value=200.0), \
                mock.patch.object(add_songs.identify, "read_tags", return_value={}), \
                mock.patch.object(add_songs.identify, "heard_words", return_value=("", 1)), \
                mock.patch.object(add_songs.prelude, "count_words", return_value=2):
            r = add_songs.analyse("x/1-03 Organ Piece.mp3", HYMNS, get_edges=lambda f: (1.0, 2.0))
        self.assertTrue(r["no_words"])
        self.assertEqual((r["title"], r["words"], r["lead"], r["tail"]), ("Organ Piece", 2, 1.0, 2.0))
        with mock.patch.object(add_songs.audio, "duration", return_value=200.0), \
                mock.patch.object(add_songs.identify, "read_tags", return_value={}), \
                mock.patch.object(add_songs.identify, "heard_words",
                                  return_value=("amazing grace how sweet the sound that saved a wretch like me", 12)), \
                mock.patch.object(add_songs.prelude, "count_words") as cw:
            r = add_songs.analyse("x/song.mp3", HYMNS)
        self.assertFalse(r["no_words"])
        self.assertEqual(r["title"], "Amazing Grace")
        cw.assert_not_called()  # enough words heard already: no second listen

    def test_bulk_scan_keeps_titles_and_seasons_and_saves_public_domain(self):
        heard = ("amazing grace how sweet the sound that saved a wretch like me", 12)
        with mock.patch.object(add_songs.audio, "duration", return_value=200.0), \
                mock.patch.object(add_songs.identify, "read_tags", return_value={"title": "Track Title"}), \
                mock.patch.object(add_songs.identify, "heard_words", return_value=heard):
            r = add_songs.analyse("x/song.mp3", HYMNS, known_title="Our Hymn", known_seasons=["lent"])
            self.assertEqual((r["title"], r["seasons"]), ("Our Hymn", ["lent"]))
            self.assertIn('the words sound like "Amazing Grace"', r["how"])
            r = add_songs.analyse("x/song.mp3", HYMNS, known_title="Amazing Grace", known_seasons=[])
            self.assertEqual((r["seasons"], r["how"]), ([], "title and seasons kept"))
        with mock.patch.object(add_songs.pdlookup, "lookup",
                               return_value={"status": "yes", "note": "Public domain.", "source": "x"}):
            pd = add_songs.public_domain("Amazing Grace", [])
        row = {"file": "x/song.mp3", "permission": "CCLI"}
        add_songs.SongReview.save_pd(row, {"pd": pd})
        self.assertEqual((row["public_domain"], row["pd_note"], row["permission"]), ("yes", "Public domain.", "CCLI"))
        add_songs.SongReview.save_pd(row, {"pd": None})  # renamed and not looked up again: left as it was
        self.assertEqual(row["public_domain"], "yes")


class ServiceDate(unittest.TestCase):
    def test_default_is_the_coming_sunday(self):
        self.assertEqual(sc.default_service_date(D(2026, 11, 11)), D(2026, 11, 15))  # Wednesday
        self.assertEqual(sc.default_service_date(D(2026, 11, 14)), D(2026, 11, 15))  # Saturday
        self.assertEqual(sc.default_service_date(D(2026, 11, 15)), D(2026, 11, 15))  # Sunday: today
        self.assertEqual(sc.default_service_date(D(2026, 11, 16)), D(2026, 11, 22))  # Monday
        self.assertEqual(sc.default_service_date(D(2026, 12, 31)), D(2027, 1, 3))   # over the new year

    def test_which_date_is_used(self):
        shown, today = D(2026, 11, 15), D(2026, 11, 11)
        # Picked in the calendar: always that date.
        self.assertEqual(sc.service_date(D(2026, 11, 8), True, "BLC10.11.2026.mkv", today), D(2026, 11, 8))
        # Not picked: the date in the file name, else the coming Sunday.
        self.assertEqual(sc.service_date(shown, False, "BLC10.11.2026.mkv", today), D(2026, 10, 11))
        self.assertEqual(sc.service_date(D(2026, 10, 11), False, "service.mkv", today), D(2026, 11, 15))


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # the window tests draw to memory, not a screen
try:
    import mainwindow  # noqa: E402  (needs PySide6)
    import ui  # noqa: E402
    import updates  # noqa: E402
    from PySide6.QtCore import Qt  # noqa: E402
except ImportError:
    mainwindow = None


def _pump(until=None, seconds=5.0):
    """Let Qt work (timers, signals): for a moment, or until until() is true or the time is up."""
    app = ui.QApplication.instance()
    end = time.time() + (seconds if until else 0.05)
    until = until or (lambda: False)
    app.processEvents()
    while not until() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


@unittest.skipIf(mainwindow is None, "PySide6 not installed")
class Windows(unittest.TestCase):
    """The Qt windows, made off screen: what the person does must end up in the files."""

    @classmethod
    def setUpClass(cls):
        cls.app = ui.start_app(["test"], "light")

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.csv = os.path.join(self.dir.name, "songs.csv")
        self.songs = {}
        for name, title, on, pd in (("a.mp3", "Amazing Grace", "yes", "yes"), ("b.mp3", "", "yes", "no"),
                                    ("c.mp3", "Organ", "no", "")):
            f = os.path.join(self.dir.name, name)
            open(f, "wb").close()
            self.songs[name] = f
            catalog.save(self.csv, {**catalog.load(self.csv), f: {
                "file": f, "title": title, "duration": "200", "seasons": "", "enabled": on, "words": "30",
                "public_domain": pd}})

    def songs_window(self):
        w = songs_window.SongsPage(self.csv, [self.dir.name])
        self.addCleanup(w.shutdown)
        return w

    # ---- Settings: Whisper or Parakeet, and where it runs ----
    def speech_form(self, cfg, supported=True):
        """The Settings page with these speech settings (on a made-up Windows PC, unless supported=False)."""
        import gpu
        for p in (mock.patch.object(gpu, "supported", return_value=supported),
                  mock.patch.object(gpu, "driver", return_value=(1, 13010)),
                  mock.patch.object(gpu, "installed", side_effect=lambda pack=None: self.pack_here),
                  mock.patch.object(prelude, "_models_dir", return_value=self.dir.name)):
            p.start()
            self.addCleanup(p.stop)
        base = {"broadcast_name": "Church Radio", "target_minutes": 60, "tolerance_seconds": 30}
        w = setup_wizard.SettingsForm({**base, **cfg})
        self.addCleanup(w.deleteLater)
        return w

    pack_here = False

    def choose(self, box, value):
        box.setCurrentIndex(box.findData(value))
        box.activated.emit(box.currentIndex())

    def test_speech_choice_is_saved(self):
        w = self.speech_form({"speech_device": "cpu"})
        self.assertEqual((w.engine.currentText(), w.device.currentText()), ("Whisper (the usual)", "The processor"))
        c = w.collect()
        self.assertEqual((c["speech_engine"], c["speech_device"]), ("whisper", "cpu"))
        self.choose(w.engine, "parakeet")
        self.choose(w.device, "nvidia")
        c = w.collect()
        self.assertEqual((c["speech_engine"], c["speech_device"]), ("parakeet", "nvidia"))
        self.assertEqual([w.engine.itemData(i) for i in range(w.engine.count())], ["whisper", "parakeet"])

    def test_choosing_the_card_asks_again_about_its_pack(self):
        answered = {"speech_engine": "parakeet", "gpu_offer_parakeet": "never", "gpu_offer": "never"}
        w = self.speech_form(answered)
        self.assertEqual(w.collect()["gpu_offer_parakeet"], "never")  # nothing changed here
        self.choose(w.device, "nvidia")
        c = w.collect()
        self.assertNotIn("gpu_offer_parakeet", c)
        self.assertEqual(c["gpu_offer"], "never")

    def test_run_on_is_for_windows(self):
        w = self.speech_form({"speech_device": "cpu"}, supported=False)
        self.assertTrue(w.device_row.isHidden())
        self.assertEqual(w.collect()["speech_device"], "cpu")  # kept as it was

    def test_download_sizes(self):
        para = {"speech_engine": "parakeet"}
        self.speech_form({}, supported=True)
        with mock.patch.object(parakeet, "mlx_supported", return_value=False):
            self.assertEqual(setup_wizard.models_mb({}), 620)
            self.assertEqual(setup_wizard.models_mb(para), 646)
            self.pack_here = True
            self.assertEqual(setup_wizard.models_mb(para), 2075)
            self.pack_here = False
        with mock.patch.object(parakeet, "mlx_supported", return_value=True):
            self.assertEqual(setup_wizard.models_mb(para), 3118)

    def test_the_choice_shows_what_must_be_downloaded(self):
        w = self.speech_form({})
        ready = {"whisper": True, "parakeet": False}
        with mock.patch.object(prelude, "speech_ready", side_effect=lambda c: ready[prelude.engine_of(c)]), \
                mock.patch.object(parakeet, "mlx_supported", return_value=False):
            w.show_models()
            self.assertIn("already on this PC", w.model_note.text())
            self.assertFalse(w.dl_btn.isEnabled())
            self.choose(w.engine, "parakeet")
            self.assertIn("646 MB", w.model_note.text())
            self.assertTrue(w.dl_btn.isEnabled())
            self.assertIn("listens again", w.speech_note.text())

    def test_an_old_driver_is_told(self):
        import gpu
        w = self.speech_form({"speech_engine": "parakeet"})
        gpu.driver.return_value = (1, 12080)
        w.speech_changed()
        self.assertIn("Update the NVIDIA driver", w.speech_note.text())

    def test_download_fetches_the_chosen_engine(self):
        w = self.speech_form({"speech_engine": "parakeet"})
        with mock.patch.object(prelude, "fetch_speech") as fetch, \
                mock.patch.object(prelude, "speech_ready", return_value=True):
            w.start_download()
            w.download["thread"].join(5)
            w.watch_download()
        self.assertEqual(fetch.call_args.args[0]["speech_engine"], "parakeet")
        self.assertIn("already on this PC", w.model_note.text())

    def test_the_offer_names_the_pack_of_the_engine(self):
        import gpu
        banner = mainwindow.GpuBanner(lambda: None, lambda: None, lambda v: None)
        self.addCleanup(banner.deleteLater)
        banner.offer()
        self.assertIn("cuBLAS", banner.sub.text())
        self.assertEqual(banner.get_btn.text(), "Download (568 MB)")
        banner.offer(gpu.PARAKEET_PACK)
        self.assertNotIn("cuBLAS", banner.sub.text())
        self.assertIn("1,429 MB", banner.sub.text())  # the model for the card comes on top
        self.assertEqual(banner.get_btn.text(), "Download (1,168 MB)")

    def test_the_offered_pack_is_the_one_downloaded_and_answered(self):
        import gpu
        window = mainwindow.MainWindow()
        self.addCleanup(window.close)
        saved = {}
        with mock.patch.object(builder, "load_config", return_value={"speech_engine": "parakeet"}), \
                mock.patch.object(builder, "save_config", side_effect=saved.update), \
                mock.patch.object(gpu, "download") as get, mock.patch.object(prelude, "fetch_speech") as fetch:
            window.gpu_told("gpu-due", (True, gpu.PARAKEET_PACK))
            window.answer_gpu_offer("never")
            window.get_gpu_pack()
            for _ in range(100):
                time.sleep(0.02)
                window.poll() if hasattr(window, "poll") else self.app.processEvents()
                if fetch.called:
                    break
        self.assertEqual(saved.get("gpu_offer_parakeet"), "never")
        self.assertNotIn("gpu_offer", saved)
        self.assertIs(get.call_args.kwargs["pack"], gpu.PARAKEET_PACK)
        fetch.assert_called_once()  # and the model for the card

    def test_a_model_that_did_not_come_is_told(self):
        import gpu
        window = mainwindow.MainWindow()
        self.addCleanup(window.close)
        window.gpu_banner.offer(gpu.PARAKEET_PACK)
        with mock.patch.object(gpu, "download"), \
                mock.patch.object(prelude, "fetch_speech", side_effect=parakeet.ParakeetError("no space")):
            window.get_gpu_pack()
            for _ in range(100):
                time.sleep(0.02)
                window.poll()
                if not window.gpu_getting:
                    break
        self.assertIn("could not be downloaded", window.gpu_banner.head.text())
        self.assertIn("no space", window.gpu_banner.sub.text())

    def test_after_the_pack_the_app_may_have_to_start_again(self):
        import gpu
        window = mainwindow.MainWindow()
        self.addCleanup(window.close)
        window.gpu_banner.offer(gpu.PARAKEET_PACK)
        for loaded, want in ((True, "Start the app again"), (False, "will be used")):
            with mock.patch.object(gpu, "must_start_again", return_value=loaded):
                window.gpu_told("gpu-done", "")
            self.assertIn(want, window.gpu_banner.head.text())

    def test_theme(self):
        ui.apply_theme(self.app, "dark")
        self.assertEqual(ui.colors["bg"], ui.DARK["bg"])
        ui.apply_theme(self.app, "light")
        self.assertEqual(ui.colors["bg"], ui.LIGHT["bg"])
        ui.apply_theme(self.app, "no such theme")  # falls back to the system's
        self.assertIn(ui.colors["bg"], (ui.LIGHT["bg"], ui.DARK["bg"]))
        ui.apply_theme(self.app, "light")

    def test_steps_from_the_log(self):
        self.assertEqual(mainwindow.step_for('Searching for "Good morning" in the first 30 min ...'),
                         "Finding the start of the service ...")
        self.assertEqual(mainwindow.step_for("Writing MP3 (no compression) ..."), "Writing the MP3 ...")
        self.assertIsNone(mainwindow.step_for("Service date 11/15/2026: season of Pentecost"))

    def test_main_window_makes_a_broadcast(self):
        """Dropping a recording: the build runs in the background, its log lines and steps are
        shown, the lock is taken and given back, and the result is told."""
        told = []

        def build(path, date=None, log=print, tell=None, **more):
            log('Searching for "Good morning" in the first 30 min (takes about 30 s) ...')
            tell("start", 542.0)
            tell("end", 4095.0)
            tell("hour", {"intro": 32.0, "service": 3080.0, "target": 3600, "songs": [("Amazing Grace", 242.0)]})
            log("Writing MP3 (no compression) ...")
            return os.path.join(self.dir.name, "out.mp3")

        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(mainwindow.audio, "loudness_picture", return_value=([0.5] * 600, [0.5] * 9000)), \
                mock.patch.object(mainwindow.audio, "duration", return_value=3354.0), \
                mock.patch.object(mainwindow.builder, "build", side_effect=build) as made, \
                mock.patch.object(mainwindow.songs_window, "play", side_effect=told.append), \
                mock.patch.object(mainwindow.QMessageBox, "critical", side_effect=lambda *a: told.append(a[2])):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            self.assertTrue(w.result.isHidden() and w.cancel_btn.isHidden())
            w.start(os.path.join(self.dir.name, "service 11.15.2026.mkv"))
            self.assertTrue(w.busy)
            self.assertFalse(w.nav["songs"].isEnabled())
            self.assertFalse(w.cancel_btn.isHidden())
            _pump(lambda: not w.busy)
            self.assertEqual(made.call_args[1]["date"], D(2026, 11, 15))  # read from the file name
            self.assertEqual(w.date.get(), D(2026, 11, 15))
            self.assertIn("Writing MP3", w.text.toPlainText())
            self.assertEqual(w.status.text(), "Done.")
            # No pop-up: a card on the page shows the MP3, and plays it or opens its folder.
            out = os.path.join(self.dir.name, "out.mp3")
            self.assertFalse(w.result.isHidden() or not w.cancel_btn.isHidden())
            self.assertEqual((w.result.head.text(), w.result.where.text(), w.result.warning.isHidden()),
                             ("The broadcast is ready", f"out.mp3 · 55:54 · {self.dir.name}", True))
            open(out, "wb").close()
            w.result.play_btn.click()
            w.result.folder_btn.click()
            self.assertEqual(told, [out, self.dir.name])
            self.assertTrue(w.nav["songs"].isEnabled())
            self.assertEqual([w.steps[k].state for k in w.steps], ["done"] * 5)
            self.assertEqual((w.steps["start"].value.text(), w.steps["end"].value.text()), ("9:02", "1:08:15"))
            self.assertEqual((w.steps["songs"].value.text(), w.total.text()), ("1 song", "55:54"))
            self.assertEqual(w.drop.name.text(), "service 11.15.2026.mkv")
            _pump(lambda: w.wave.levels is not None)  # the picture of the recording, with both cuts
            self.assertEqual((len(w.wave.levels), w.wave.cuts), (600, {"start": 542.0, "end": 4095.0}))
            self.assertEqual((len(w.wave.detail), w.wave.per_second), (9000, 20))
            self.assertFalse(w.wave_card.isHidden())
            w.wave.set_length(4440.0)
            self.assertEqual(w.wave.steps(), [0, 900, 1800, 2700, 3600])
            w.grab()
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "build.lock")))

            made.side_effect = RuntimeError("ffmpeg not found")
            w.start(os.path.join(self.dir.name, "service.mkv"))
            _pump(lambda: not w.busy)
            self.assertEqual((w.status.text(), told[-1]), ("Failed.", "ffmpeg not found"))
            self.assertIsNone(w.hour)  # the hour of the build before is not left on show
            self.assertTrue(w.result.isHidden())  # nor its result
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "build.lock")))

            def too_long(path, warn=None, **more):
                warn("Intro + service is 1:04:10.")
                return out

            made.side_effect = too_long
            w.start(os.path.join(self.dir.name, "service.mkv"))
            _pump(lambda: not w.busy)
            self.assertEqual(w.status.text(), "Done, but the MP3 is too long.")
            self.assertEqual((w.result.warning.isHidden(), w.result.warning.text(), w.result.tile.kind),
                             (False, "Intro + service is 1:04:10.", "warn"))

    def test_cancel_stops_the_broadcast(self):
        """Cancel: the work is stopped, nothing is saved, the lock is given back, and the cuts
        already found can still be used."""
        import threading
        waiting = threading.Event()

        def build(path, cuts=None, tell=None, **more):
            if cuts is None:
                tell("start", 542.0)
                tell("end", 4095.0)
            waiting.set()
            for _ in range(500):  # (as the real work does between its steps)
                audio.check_stop()
                time.sleep(0.01)
            return os.path.join(self.dir.name, "out.mp3")

        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(mainwindow.audio, "loudness_picture", return_value=([0.5] * 600, [0.5] * 9000)), \
                mock.patch.object(mainwindow.audio, "duration", return_value=4440.0), \
                mock.patch.object(mainwindow.builder, "build", side_effect=build):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            w.start(os.path.join(self.dir.name, "service.mkv"))
            _pump(waiting.is_set)
            _pump(lambda: w.wave.known())
            w.step_starts("silence")
            w.cancel_btn.click()
            self.assertEqual((w.status.text(), w.cancel_btn.isEnabled()), ("Stopping ...", False))
            _pump(lambda: not w.busy)
            self.assertEqual((w.status.text(), w.result.isHidden(), w.cancel_btn.isHidden()), ("Stopped.", True, True))
            self.assertEqual([w.steps[k].state for k in w.steps], ["done", "done", "todo", "todo", "todo"])
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "build.lock")))
            self.assertEqual(builder.load_history(), [])
            self.assertEqual((w.make_btn.isHidden(), w.make_btn.text()), (False, "Make the broadcast"))
            self.assertTrue(w.choose_btn.isEnabled() and w.wave.editable)

    def test_cuts_are_checked_moved_and_played(self):
        """"Check the cuts" on: the app finds the cuts and waits. The person moves and plays them,
        then the broadcast is made with those cuts. Moving a cut afterwards offers to make it again."""
        made, played = [], []

        def build(path, cuts=None, tell=None, **more):
            made.append(cuts)
            tell("mp3", 0.5)
            return os.path.join(self.dir.name, "out.mp3")

        def find_cuts(path, cfg, mode, cut_end, log, tell):
            tell("start", 542.0)
            tell("end", 4095.0)
            return 542.0, 4095.0

        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(mainwindow.audio, "loudness_picture", return_value=([0.5] * 600, [0.5] * 9000)), \
                mock.patch.object(mainwindow.audio, "duration", return_value=4440.0), \
                mock.patch.object(mainwindow.builder, "build", side_effect=build), \
                mock.patch.object(mainwindow.builder, "find_cuts", side_effect=find_cuts), \
                mock.patch.object(mainwindow.player.Player, "play", side_effect=lambda *a: played.append(a)):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            w.resize(1180, 860)
            w.review.setChecked(True)
            self.assertTrue(builder.load_config()["review_cuts"])  # remembered for next week
            w.start(os.path.join(self.dir.name, "service 11.15.2026.mkv"))
            _pump(lambda: w.reviewing)
            self.assertEqual((w.busy, made, w.make_btn.text()), (False, [], "Make the broadcast"))
            self.assertFalse(w.make_btn.isHidden())
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "build.lock")))
            self.assertEqual(w.status.text(), "Check the cuts, then click Make the broadcast.")
            self.assertTrue(w.wave.editable and w.drop.play_start.isEnabled())
            self.assertFalse(w.line_btn.isHidden())

            w.nudges[0].click()  # start cut 5 s earlier
            w.nudges[-1].click()  # end cut 5 s later
            self.assertEqual(w.wave.cuts, {"start": 537.0, "end": 4100.0})
            self.assertEqual((w.steps["start"].value.text(), w.steps["end"].value.text()), ("8:57", "1:08:20"))
            w.wave.move_cut("start", 99999.0)  # never past the end cut
            self.assertEqual(w.wave.cuts["start"], 4100.0 - w.wave.APART)
            w.wave.move_cut("start", -5.0)  # at the very start: nothing is cut
            self.assertIsNone(w.wave.cuts["start"])
            w.wave.move_cut("start", 537.0)
            self.assertEqual(w.wave.cut_near(w.wave.cut_x("end") - 3), "end")  # the line can be taken hold of
            self.assertIsNone(w.wave.cut_near(w.wave.width() / 2))

            w.play("start")
            _pump(lambda: len(played) == 1)
            w.play("end")
            _pump(lambda: len(played) == 2)
            path = os.path.join(self.dir.name, "service 11.15.2026.mkv")
            self.assertEqual(played, [(path, 537.0, 12), (path, 4088.0, 12)])

            w.make_btn.click()
            self.assertTrue(w.busy and not w.wave.editable)
            _pump(lambda: not w.busy)
            self.assertEqual((made, w.status.text()), ([(537.0, 4100.0)], "Done."))
            self.assertTrue(w.make_btn.isHidden())
            self.assertEqual(w.steps["mp3"].value.text(), "")
            w.wave.nudge("end", -1)  # after it is made: offer to make it again
            self.assertEqual((w.make_btn.isHidden(), w.make_btn.text()), (False, "Make the broadcast again"))
            w.make_btn.click()
            _pump(lambda: not w.busy)
            self.assertEqual(made[-1], (537.0, 4099.0))
        self.assertEqual(mainwindow.time_left(20), "less than a minute left")
        self.assertEqual((mainwindow.time_left(70), mainwindow.time_left(200)), ("about 1 min left", "about 3 min left"))

    def test_waveform_zooms(self):
        """The picture of the recording zooms in on a part of it: the cuts, the drag and the
        times under it follow the part shown."""
        w = ui.Waveform()
        w.resize(800, 126)
        seen = []
        w.viewed.connect(lambda: seen.append(w.view))
        w.zoom(0.5)  # nothing known yet: nothing to zoom
        self.assertFalse(w.zoomed())
        w.set_levels([0.5] * 600, [0.25] * (4440 * 20), 20)
        w.set_length(4440.0)
        w.set_cut("start", 542.0)
        w.set_cut("end", 4095.0)
        w.set_editable(True)
        self.assertEqual((w.first(), w.span(), w.x_of(2220.0), w.seconds_at(400)), (0.0, 4440.0, 400.0, 2220.0))
        self.assertEqual((w.level(0.0, 22.2), w.level(0.0, 1.0)), (0.5, 0.25))  # the outline; closer, the slices
        w.zoom(0.5)  # around the middle
        self.assertEqual((w.view, w.steps()), ((1110.0, 2220.0), [1200, 1800, 2400, 3000]))
        w.zoom(0.5, around=1110.0)  # the second at the left edge stays there
        self.assertEqual(w.view, (1110.0, 1110.0))
        w.show_all()
        self.assertEqual((w.view, w.steps()), (None, [0, 900, 1800, 2700, 3600]))
        w.zoom_to("start")  # two minutes, the cut in the middle
        self.assertEqual((w.view, w.cut_x("start"), w.steps()), ((482.0, 120.0), 400.0, [510, 540, 570, 600]))
        self.assertTrue(w.cut_x("end") > w.width())  # the end cut is not in the part shown
        self.assertEqual((w.cut_near(402), w.cut_near(799)), ("start", None))
        w.move_cut("start", w.seconds_at(410))  # a pixel is 0.15 s now, not 5.5 s
        self.assertEqual(w.cuts["start"], 543.5)
        w.zoom(0.0001)  # never closer than MIN_SPAN
        self.assertEqual(w.span(), w.MIN_SPAN)
        w.show_part(99999.0, 60.0)  # kept inside the recording
        self.assertEqual(w.view, (4380.0, 60.0))
        w.zoom_to("end")  # already closer than two minutes: stays as close
        self.assertEqual(w.view, (4065.0, 60.0))
        w.grab()
        w.zoom(1000)  # all the way out: the whole recording again
        self.assertFalse(w.zoomed())
        self.assertEqual(seen[-1], None)
        w.zoom_to("end")
        w.reset()  # a new recording starts with the whole picture
        self.assertEqual((w.view, seen[-1]), (None, None))

        from PySide6.QtCore import QEvent, QPoint, QPointF
        from PySide6.QtGui import QMouseEvent, QWheelEvent
        w.set_levels([0.5] * 600)
        w.set_length(4440.0)
        w.set_cut("start", 542.0)
        w.set_cut("end", 4095.0)

        def wheel(x, turn, keys):
            e = QWheelEvent(QPointF(x, 60), QPointF(x, 60), QPoint(0, 0), QPoint(0, turn), Qt.NoButton, keys,
                            Qt.NoScrollPhase, False)
            w.wheelEvent(e)
            return e.isAccepted()

        self.assertFalse(wheel(200, 120, Qt.NoModifier))  # a plain wheel is left to the page
        self.assertFalse(w.zoomed())
        self.assertTrue(wheel(200, 120, Qt.ControlModifier))  # Ctrl: zoom where the pointer is
        self.assertEqual((round(w.span(), 1), round(w.seconds_at(200), 1)), (3552.0, 1110.0))
        self.assertTrue(wheel(200, -120, Qt.ShiftModifier))  # Shift: along the recording
        self.assertEqual(round(w.first(), 1), 666.0)

        def mouse(kind, x):
            getattr(w, kind)(QMouseEvent({"mousePressEvent": QEvent.MouseButtonPress, "mouseMoveEvent": QEvent.MouseMove,
                                          "mouseReleaseEvent": QEvent.MouseButtonRelease}[kind], QPointF(x, 60),
                                         QPointF(x, 60), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))

        sought = []
        w.sought.connect(sought.append)
        mouse("mousePressEvent", 400)  # beside the cuts: the play marker is put there, and dragged along
        self.assertEqual((round(w.playhead, 1), w.seeking, sought), (2442.0, True, []))
        mouse("mouseMoveEvent", 300)
        mouse("mouseReleaseEvent", 300)
        self.assertEqual((round(w.playhead, 1), w.seeking, [round(t, 1) for t in sought]), (1998.0, False, [1998.0]))
        self.assertEqual((round(w.first(), 1), w.cuts), (666.0, {"start": 542.0, "end": 4095.0}))  # nothing else moved
        w.grab()
        w.set_playhead(99999.0)  # kept inside the recording
        self.assertEqual(w.playhead, 4440.0)
        w.reset()
        self.assertIsNone(w.playhead)

    def test_recording_is_played_from_the_marker(self):
        """Play under the picture (or the space bar) plays from the play marker and pauses there;
        a click in the picture moves the marker, and what is playing goes on from it."""
        played = []
        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(mainwindow.player.Player, "play", side_effect=lambda *a: played.append(a)), \
                mock.patch.object(mainwindow.player.Player, "stop"):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            w.play_line()  # no recording yet: nothing happens
            self.assertEqual((w.space.isEnabled(), w.playing, w.line_btn.isHidden()), (False, None, True))
            w.wave.set_length(4440.0)
            w.wave.set_cut("start", 542.0)
            w.wave.set_cut("end", 4095.0)
            w.job = {"path": "service.mkv"}
            w.show_cut_controls(make=False)
            self.assertEqual((w.space.isEnabled(), w.line_btn.isHidden(), w.line_btn.text()), (True, False, "Play"))
            w.show_page("history")  # the space bar is for the Broadcast page only
            self.assertFalse(w.space.isEnabled())
            w.show_page("broadcast")
            self.assertTrue(w.space.isEnabled())

            w.player.until = time.time() + 9999  # (as the real player while a piece is playing)
            w.line_btn.click()  # no marker yet: from the start cut
            _pump(lambda: w.line and w.line["started"])
            self.assertEqual((played, round(w.wave.playhead), w.playing), ([("service.mkv", 542.0, 60)], 542, "line"))
            w.line["started"] -= 20.0  # twenty seconds later
            _pump(lambda: w.wave.playhead >= 562 and w.line_btn.text() == "Pause")
            self.assertEqual((round(w.wave.playhead), w.line_btn.text(), w.line_time.text()[:4]), (562, "Pause", "9:22"))
            w.wave.show_part(540.0, 30.0)  # zoomed in: the picture turns the page when the marker runs out of it
            _pump(lambda: w.line.get("seen"))
            w.line["started"] -= 10.0
            _pump(lambda: w.wave.first() > 560)
            self.assertTrue(w.wave.first() <= w.wave.playhead <= w.wave.first() + 30.0)
            w.wave.show_part(2000.0, 30.0)  # the person looks somewhere else: the picture stays there
            _pump(lambda: w.line.get("seen") is None)
            _pump(lambda: False, seconds=0.3)
            self.assertEqual(w.wave.first(), 2000.0)
            w.space.activated.emit()  # the space bar: pause, the marker stays
            at = w.wave.playhead
            self.assertEqual((w.playing, w.line), (None, None))
            _pump(lambda: w.line_btn.text() == "Play")
            self.assertEqual((w.wave.playhead, w.line_btn.text()), (at, "Play"))
            w.space.activated.emit()  # and on from there
            _pump(lambda: len(played) == 2)
            self.assertEqual(played[1], ("service.mkv", at, 60))

            w.wave.sought.emit(4400.0)  # a click in the picture while it plays: on from there, to the end
            _pump(lambda: len(played) == 3)
            self.assertEqual((played[2], w.wave.playhead), (("service.mkv", 4400.0, 40.0), 4400.0))
            _pump(lambda: w.line and w.line["started"])
            w.player.until = 0.0  # the recording is over
            w.line["started"] -= 40.0
            _pump(lambda: w.playing is None and w.line_btn.text() == "Play")
            self.assertEqual((w.playing, w.wave.playhead, w.line_btn.text()), (None, 4440.0, "Play"))
            w.player.until = time.time() + 9999
            w.line_btn.click()  # at the very end: from the start cut again
            _pump(lambda: len(played) == 4)
            self.assertEqual(played[3], ("service.mkv", 542.0, 60))
            _pump(lambda: w.line and w.line["started"])
            w.line["started"] -= 60.0  # a piece is over before the end: the next one follows
            _pump(lambda: len(played) == 5)
            self.assertEqual(played[4], ("service.mkv", 602.0, 60))
            w.stop_playing()
            w.wave.sought.emit(100.0)  # a click while nothing plays only moves the marker
            _pump(seconds=0.3)
            self.assertEqual((len(played), w.playing), (5, None))

    def test_only_the_newest_piece_plays(self):
        """Pause while a piece is still being cut: it is stopped as soon as it starts."""
        import threading
        go, stops = threading.Event(), []
        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(mainwindow.player.Player, "play", side_effect=lambda *a: go.wait(5)), \
                mock.patch.object(mainwindow.player.Player, "stop", side_effect=lambda: stops.append(1)):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            w.wave.set_length(4440.0)
            w.wave.set_cut("start", 542.0)
            w.wave.set_cut("end", 4095.0)
            w.job = {"path": "service.mkv"}
            w.play_line()
            w.play_line()  # paused at once
            n = len(stops)
            go.set()
            _pump(lambda: len(stops) > n)
            self.assertEqual((len(stops), w.playing, w.line_btn.text()), (n + 1, None, "Play"))

    def test_keys_and_buttons_for_the_cuts(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtTest import QTest
        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}):
            rec = os.path.join(self.dir.name, "service.mkv")
            open(rec, "wb").close()
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            w.show()
            w.wave.set_length(4440.0)
            w.wave.set_cut("start", 542.0)
            w.wave.set_cut("end", 4000.0)
            w.job = {"path": rec}
            w.show_cut_controls(make=False)
            w.show_page("broadcast")
            _pump()
            wave = w.wave
            self.assertEqual(wave.chosen, None)
            QTest.mouseClick(wave, Qt.LeftButton, pos=QPointF(wave.cut_x("start"), 60).toPoint())
            self.assertEqual(wave.chosen, "start")
            wave.setFocus()
            QTest.keyClick(wave, Qt.Key_Right)
            self.assertEqual(wave.cuts["start"], 543.0)
            QTest.keyClick(wave, Qt.Key_Left, Qt.ShiftModifier)
            self.assertEqual(wave.cuts["start"], 538.0)
            self.assertEqual(w.cut_times["start"].text(), "8:58.0")
            self.assertTrue(wave.focusNextPrevChild(True))  # Tab: the end cut, then on
            self.assertEqual(wave.chosen, "end")
            QTest.keyClick(wave, Qt.Key_Left)
            self.assertEqual(wave.cuts["end"], 3999.0)
            found = builder.remembered_cuts(rec, "")
            self.assertEqual((found["start"], found["end"], found["by"]), (538.0, 3999.0, "hand"))  # remembered

            self.assertFalse(w.here_btns["start"].isEnabled())  # no play marker yet
            w.cut_here("start")
            self.assertIn("play marker", w.status.text())
            wave.set_playhead(600.0)
            w.show_playing()
            self.assertTrue(w.here_btns["start"].isEnabled())
            box = w.cut_times["end"]
            box.setFocus()
            _pump()
            QTest.keyClicks(box, "se")  # typing in a time box: the letters are typed, no cut moves
            self.assertEqual((box.text()[-2:], wave.cuts["start"], wave.cuts["end"]), ("se", 538.0, 3999.0))
            w.show_cut_times()
            wave.setFocus()
            _pump()
            QTest.keyClick(w, Qt.Key_S)  # S
            self.assertEqual(wave.cuts["start"], 600.0)
            wave.set_playhead(3500.0)
            w.here_btns["end"].click()
            self.assertEqual(wave.cuts["end"], 3500.0)
            w.set_busy(True)
            self.assertFalse(w.here_keys["end"].isEnabled())  # not while a broadcast is made
            w.set_busy(False)

            w.memory.hide()
            w.busy = True
            w.told("remembered", {"start": 1.0, "end": None, "by": "hand", "saved": "2026-11-15"})
            w.busy = False
            self.assertFalse(w.memory.isHidden())
            self.assertIn("moved by hand, 11/15/2026", w.memory_text.text())
            with mock.patch.object(w, "launch") as launch, mock.patch.object(mainwindow.cli, "take_lock",
                                                                            return_value=True):
                w.listen_btn.click()
            launch.assert_called_once_with(None, listen_again=True)
            wave.nudge("start", 1.0)  # moving a cut: the note goes
            self.assertTrue(w.memory.isHidden())

    def test_times_are_typed(self):
        self.assertEqual([ui.parse_clock(t) for t in ("9:02", "9:02.4", "1:08:15", "542", "542,5", " 0:07 ")],
                         [542.0, 542.4, 4095.0, 542.0, 542.5, 7.0])
        self.assertEqual([ui.parse_clock(t) for t in ("", "nine", "9:75", "1:75:00", "1:2:3:4", "-5", "9:", ":30")],
                         [None] * 8)
        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            w.wave.set_length(4440.0)
            w.wave.set_cut("start", 542.0)
            w.wave.set_cut("end", None)
            w.job = {"path": "service.mkv", "made": True}
            w.show_cut_controls(make=False)
            start, end = w.cut_times["start"], w.cut_times["end"]
            self.assertEqual((start.text(), end.text(), start.isHidden()), ("9:02.0", "", False))

            def type_in(box, which, text):
                box.setText(text)
                box.setModified(True)
                w.cut_typed(which)

            type_in(end, "end", "1:08:15.5")
            self.assertEqual((w.wave.cuts["end"], end.text(), w.steps["end"].value.text()),
                             (4095.5, "1:08:15.5", "1:08:16"))
            self.assertEqual((w.make_btn.isHidden(), w.make_btn.text()), (False, "Make the broadcast again"))
            type_in(start, "start", "soon")  # not a time: taken back, and said
            self.assertEqual((w.wave.cuts["start"], start.text()), (542.0, "9:02.0"))
            self.assertIn("is not a time", w.status.text())
            type_in(start, "start", "2:00:00")  # past the end cut: kept apart from it
            self.assertEqual((w.wave.cuts["start"], start.text()), (4065.5, "1:07:45.5"))
            type_in(start, "start", "")  # empty: nothing is cut
            self.assertEqual((w.wave.cuts["start"], start.text()), (None, ""))
            w.cut_typed("end")  # the box was only left: nothing moves
            self.assertEqual(w.wave.cuts["end"], 4095.5)

            w.zoom_btns["start"].click()  # the buttons and the bar under the picture
            self.assertEqual((w.wave.view, w.wave_scroll.isHidden(), w.wave_scroll.maximum()),
                             ((0.0, 120.0), False, 43200))
            w.zoom_btns["in"].click()
            self.assertEqual(w.wave.span(), 60.0)
            w.wave_scroll.setValue(6000)  # the bar moves along the recording
            self.assertEqual(w.wave.view, (600.0, 60.0))
            w.zoom_btns["all"].click()
            self.assertEqual((w.wave.zoomed(), w.wave_scroll.isHidden(), w.zoom_btns["out"].isEnabled()),
                             (False, True, False))

    def test_update_is_offered_and_installed(self):
        """A newer version is offered on the Broadcast page; Update now downloads it, starts it
        and closes the app. With nothing new the page stays quiet unless the person asked."""
        info = updates.release_info({"tag_name": "v9.9.9", "body": "## What's new in 9.9.9\n\n- **More.** Things.\n",
                                     "assets": [{"name": n, "size": 3, "browser_download_url": updates.DOWNLOADS + "v9.9.9/" + n}
                                                for n in (*updates.ASSETS.values(), updates.SUMS)]})
        closed = []

        def download(update, progress=None, stopped=None):
            progress(1, 3)
            return "new-version.file"

        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(updates, "check", side_effect=[None, None, updates.UpdateError("no internet"), info]), \
                mock.patch.object(updates, "can_install", return_value=True), \
                mock.patch.object(updates, "download", side_effect=download), \
                mock.patch.object(updates, "install", return_value="Starting.") as install, \
                mock.patch.object(mainwindow.MainWindow, "quit_for_update", lambda self: closed.append(1)), \
                mock.patch.object(mainwindow.QTimer, "singleShot", lambda _ms, f: f()):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            banner = w.update_banner
            w.check_updates()  # at the start: nothing new, nothing shown
            _pump(lambda: updates.check.call_count == 1)
            _pump()
            self.assertTrue(banner.isHidden())
            w.check_updates(asked=True)  # asked in About: the answer is shown
            _pump(lambda: "newest" in banner.head.text())
            self.assertEqual((banner.isHidden(), banner.update_btn.isHidden(), banner.later_btn.text()),
                             (False, True, "Close"))
            w.check_updates(asked=True)
            _pump(lambda: "Could not" in banner.head.text())
            self.assertEqual((banner.sub.text(), banner.page_btn.isHidden()), ("no internet", False))
            w.check_updates()
            _pump(lambda: "9.9.9" in banner.head.text())
            self.assertEqual((banner.head.text(), banner.update_btn.isHidden(), banner.later_btn.text()),
                             ("Version 9.9.9 is available", False, "Later"))
            self.assertEqual((banner.notes.text(), banner.notes.isHidden()), ("•  More. Things.", True))
            banner.new_btn.click()
            self.assertFalse(banner.notes.isHidden())

            w.busy = True  # a broadcast is being made: downloaded, but not installed yet
            banner.update_btn.click()
            _pump(lambda: banner.ready)
            self.assertEqual((install.call_count, banner.update_btn.text()), (0, "Install now"))
            w.busy = False
            banner.update_btn.click()
            _pump(lambda: closed)
            install.assert_called_once_with("new-version.file")
            self.assertEqual((banner.head.text(), closed), ("Starting.", [1]))
            with mock.patch.object(mainwindow.QMessageBox, "warning") as warned:
                self.assertFalse(w.may_start())  # no broadcast is started while the program is replaced
            self.assertIn("being installed", warned.call_args[0][2])

    def test_update_download_fails_or_is_cancelled(self):
        info = updates.release_info({"tag_name": "v9.9.9", "assets": [
            {"name": n, "browser_download_url": updates.DOWNLOADS + "v9.9.9/" + n}
            for n in (*updates.ASSETS.values(), updates.SUMS)]})
        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}), \
                mock.patch.object(updates, "can_install", return_value=True), \
                mock.patch.object(updates, "download", side_effect=[updates.Cancelled(), updates.UpdateError("broken")]):
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            banner = w.update_banner
            w.update_found(False, info, None)
            banner.update_btn.click()  # cancelled: the offer is back
            _pump(lambda: w.updating is None)
            self.assertEqual((banner.head.text(), banner.update_btn.isHidden()), ("Version 9.9.9 is available", False))
            banner.update_btn.click()
            _pump(lambda: w.updating is None)
            self.assertEqual((banner.head.text(), banner.sub.text(), banner.page_btn.isHidden()),
                             ("The update could not be installed", "broken", False))
            w.update_found(False, {**info, "url": ""}, None)  # no download for this computer: only the page
            self.assertEqual((banner.update_btn.isHidden(), banner.page_btn.isHidden()), (True, False))

    def test_date_field(self):
        f = ui.DateField(D(2026, 11, 15))
        self.assertEqual((f.get(), f.changed), (D(2026, 11, 15), False))
        f.set_date(D(2026, 11, 22))  # from the file name: not the person's choice
        self.assertEqual((f.get(), f.changed), (D(2026, 11, 22), False))
        f.setDate(f.date().addDays(7))  # as the calendar does
        self.assertEqual((f.get(), f.changed), (D(2026, 11, 29), True))

    def test_songs_list_shows_and_filters(self):
        w = self.songs_window()
        t = w.table
        self.assertEqual(t.rowCount(), 3)
        self.assertEqual([t.item(i, songs_window.TITLE).text() for i in range(3)], ["Amazing Grace", "b", "Organ"])
        self.assertEqual([t.item(i, songs_window.ON).data(Qt.UserRole) for i in range(3)],
                         [True, True, False])
        self.assertEqual([t.item(i, songs_window.PD).data(Qt.UserRole) for i in range(3)], ["ok", "no", ""])
        self.assertEqual(w.status.text(), "3 songs, 2 on")
        w.show_box.set_current("Off")
        self.assertEqual(t.rowCount(), 1)
        self.assertEqual(w.status.text(), "1 shown. 3 songs, 2 on")
        w.show_box.set_current("All")
        w.find.setText("grace")
        self.assertEqual(t.rowCount(), 1)

    def test_songs_tick_and_rename_are_saved(self):
        w = self.songs_window()
        a, b = self.songs["a.mp3"], self.songs["b.mp3"]
        w.click(w.row_of[a], songs_window.ON)  # the person clicks the switch
        _pump()
        self.assertEqual(catalog.load(self.csv)[a]["enabled"], "no")
        w.table.item(w.row_of[b], songs_window.TITLE).setText("  Beautiful   Savior ")  # types a title
        _pump()
        self.assertEqual(catalog.load(self.csv)[b]["title"], "Beautiful Savior")
        self.assertEqual(w.table.item(w.row_of[b], songs_window.TITLE).text(), "Beautiful Savior")
        self.assertEqual(w.status.text(), "3 songs, 1 on")
        w.table.selectRow(w.row_of[a])
        w.table.selectRow(w.row_of[a])
        self.assertEqual(w.selected(), [a])
        w.set_on(True)
        self.assertEqual(catalog.load(self.csv)[a]["enabled"], "yes")
        self.assertEqual(w.selected(), [a])  # the selection is kept when the list is filled again

    def wizard(self, **cfg):
        base = {"broadcast_name": "St. John Radio", "target_minutes": 60, "tolerance_seconds": 30,
                "song_folders": [self.dir.name], "patriotic_holidays": ["memorial"]}
        w = setup_wizard.SettingsForm({**base, **cfg}, wizard=True)
        self.addCleanup(w.deleteLater)
        return w

    def test_pages_of_the_window(self):
        """The menu opens each page; the Settings page saves, and the window takes the new name."""
        with mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name}):
            builder.save_history(D(2026, 11, 8), [self.songs["a.mp3"]], self.songs["c.mp3"])
            w = mainwindow.MainWindow()
            self.addCleanup(w.close)
            for i, (key, _text) in enumerate(mainwindow.PAGES):
                w.show_page(key, models=False)
                self.assertEqual((w.pages.currentIndex(), w.nav[key].isChecked()), (i, True))
            self.assertEqual(w.history_page.table.rowCount(), 1)
            self.assertEqual(w.history_page.table.item(0, 0).text(), "Sun, Nov 8, 2026")
            form = w.settings_form
            form.name.setText("St. John Radio")
            w.save_song_folders([self.dir.name])  # as Add songs does: the page must not undo it
            form.finish()
            saved = builder.load_config()
            self.assertEqual((saved["broadcast_name"], saved["song_folders"]), ("St. John Radio", [self.dir.name]))
            self.assertEqual(w.name_label.text(), "St. John Radio")
            w.set_busy(True)  # while a broadcast is made the songs and settings stay shut
            w.show_page("songs")
            self.assertEqual(w.pages.currentIndex(), 0)
            w.set_busy(False)

    def test_settings_collect(self):
        w = self.wizard(theme="dark", keep_me=7)
        c = w.collect()
        self.assertEqual((c["broadcast_name"], c["target_minutes"], c["tolerance_seconds"]), ("St. John Radio", 60, 30))
        self.assertEqual((c["theme"], c["keep_me"], c["song_folders"]), ("dark", 7, [self.dir.name]))
        self.assertEqual(c["patriotic_holidays"], ["memorial"])
        # The date in the file name: Short or Long, and the ways to write each.
        self.assertEqual((c["date_format"], w.date_style.current(), w.date_format.currentText()),
                         ("YYYY-MM-DD", "Short", "2026-11-15"))
        self.assertIn('"St. John Radio 2026-11-15.mp3"', w.name_example.text())
        w.date_style.buttons["Long"].click()
        self.assertEqual([w.date_format.itemText(i) for i in range(3)],
                         ["November 15, 2026", "15 November 2026", "Sunday, November 15, 2026"])
        w.date_format.setCurrentIndex(w.date_format.findData("MMM D, YYYY"))
        w.name.setText("Grace Radio")
        self.assertIn('"Grace Radio Nov 15, 2026.mp3"', w.name_example.text())
        self.assertEqual(w.collect()["date_format"], "MMM D, YYYY")
        w.name.setText("St. John Radio")
        again = self.wizard(date_format="D MMM YYYY")  # the format saved is the one shown
        self.assertEqual((again.date_style.current(), again.date_format.currentText()), ("Long", "15 Nov 2026"))
        own = self.wizard(date_format="M/D/YYYY")  # one typed in config.json is kept and listed
        self.assertEqual((own.date_style.current(), own.date_format.currentText(), own.collect()["date_format"]),
                         ("Short", "11/15/2026", "M/D/YYYY"))
        w.minutes.setText("45")
        w.theme.setCurrentIndex(ui.THEMES.index("light"))
        w.holidays["veterans"].setChecked(True)
        w.end_answer.setText("")
        c = w.collect()
        self.assertEqual((c["target_minutes"], c["theme"], c["end_answer_phrase"]), (45, "light", ""))
        self.assertEqual(c["patriotic_holidays"], ["memorial", "veterans"])

    def test_settings_silence(self):
        """How long and how quiet a silence in the service is shortened, and the songs' silence."""
        w = self.wizard()
        self.assertEqual((w.silence_seconds.text(), w.silence_level.currentData(), w.trim_songs.isChecked()),
                         ("5", -40, True))
        self.assertIn("the usual", w.silence_level.currentText())
        w.silence_seconds.setText("7,5")
        w.silence_level.setCurrentIndex(w.silence_level.findData(-30))
        w.trim_songs.setChecked(False)
        c = w.collect()
        self.assertEqual((c["max_silence_seconds"], c["silence_level_db"], c["trim_song_silence"]), (7.5, -30, False))
        own = self.wizard(max_silence_seconds=3, silence_level_db=-37, trim_song_silence=False)  # typed in config.json
        self.assertEqual((own.silence_seconds.text(), own.silence_level.currentData(), own.trim_songs.isChecked()),
                         ("3", -37, False))
        self.assertIn("-37 dB", own.silence_level.currentText())
        self.assertEqual(own.collect()["silence_level_db"], -37)
        for bad in ("long", "0", "0.5", "121", "nan"):
            w.silence_seconds.setText(bad)
            with self.assertRaises(ValueError):
                w.collect()

    def test_result_card_opens_the_cue_sheet(self):
        card = mainwindow.ResultCard()
        self.addCleanup(card.deleteLater)
        mp3 = os.path.join(self.dir.name, "Test 2026-11-15.mp3")
        open(mp3, "wb").close()
        card.show_result(mp3, 3600.0)
        self.assertTrue(card.cue_btn.isHidden())  # no cue sheet (turned off in Settings)
        open(builder.cue_sheet_path(mp3), "w").close()
        card.show_result(mp3, 3600.0)
        self.assertFalse(card.cue_btn.isHidden())
        with mock.patch.object(mainwindow.songs_window, "play") as play:
            card.cue_btn.click()
        play.assert_called_once_with(builder.cue_sheet_path(mp3))

    def test_settings_cue_sheet(self):
        self.assertTrue(self.wizard().collect()["cue_sheet"])
        w = self.wizard(cue_sheet=False)
        self.assertFalse(w.cue_sheet.isChecked())
        w.cue_sheet.setChecked(True)
        self.assertTrue(w.collect()["cue_sheet"])

    def test_settings_loudness(self):
        """How loud the MP3 is made: the usual level at first, a standard, off, or one typed in config.json."""
        w = self.wizard()
        self.assertEqual(w.loudness.currentData(), -16)
        self.assertIn("the usual", w.loudness.currentText())
        w.loudness.setCurrentIndex(w.loudness.findData(-23))
        self.assertEqual(w.collect()["loudness_lufs"], -23)
        w.loudness.setCurrentIndex(w.loudness.count() - 1)
        self.assertIsNone(w.collect()["loudness_lufs"])
        self.assertIn("Not evened out", w.loudness.currentText())
        off = self.wizard(loudness_lufs=None)
        self.assertIsNone(off.loudness.currentData())
        own = self.wizard(loudness_lufs=-20)
        self.assertEqual((own.loudness.currentData(), own.collect()["loudness_lufs"]), (-20, -20))
        self.assertIn("Your own level", own.loudness.currentText())

    def test_settings_end_timing_and_update_check(self):
        """The seconds kept after the pastor's last words and after the congregation's answer."""
        w = self.wizard()
        self.assertEqual((w.end_after.text(), w.end_pad.text(), w.check_updates.isChecked()), ("5", "0.5", True))
        w.end_after.setText("8")
        w.end_pad.setText("1,5")
        w.check_updates.setChecked(False)
        c = w.collect()
        self.assertEqual((c["end_after_seconds"], c["end_answer_pad"], c["end_alt_pad"], c["check_updates"]),
                         (8.0, 1.5, 1.5, False))
        own = self.wizard(end_after_seconds=3, end_answer_pad=0, end_alt_pad=2)  # "and we will" has its own
        self.assertEqual((own.end_after.text(), own.end_pad.text()), ("3", "0"))
        own.end_pad.setText("1")
        self.assertEqual((own.collect()["end_answer_pad"], own.collect()["end_alt_pad"]), (1.0, 2))
        for bad in ("soon", "-1", "61", "nan"):
            w.end_pad.setText(bad)
            self.assertRaises(ValueError, w.collect)
        w.end_pad.setText("0.5")
        w.end_after.setText("")
        self.assertRaises(ValueError, w.collect)

    def test_settings_refuse_bad_values(self):
        w = self.wizard()
        w.name.setText("St. John: Radio")
        self.assertRaises(ValueError, w.collect)
        w.name.setText("St. John Radio")
        w.minutes.setText("an hour")
        self.assertRaises(ValueError, w.collect)
        w.minutes.setText("60")
        w.intro.setText(os.path.join(self.dir.name, "missing.mp3"))
        self.assertRaises(ValueError, w.collect)
        w.go(len(w.pages) - 1)  # the last page says what is wrong
        self.assertFalse(w.done_ok)
        w.intro.setText("")
        w.go(len(w.pages) - 1)
        self.assertTrue(w.done_ok)

    def test_settings_save(self):
        saved = []
        w = self.wizard()
        w.on_done = saved.append
        w.name.setText("Grace Radio")
        with mock.patch.object(setup_wizard.builder, "save_config") as save:
            w.finish()
        self.assertEqual(save.call_args[0][0]["broadcast_name"], "Grace Radio")
        self.assertTrue(save.call_args[0][0]["setup_done"])
        self.assertEqual(saved[0]["broadcast_name"], "Grace Radio")

    def review(self, keys, **more):
        found = {"title": "Holy, Holy, Holy", "seasons": ["pentecost"], "how": "lyrics", "sure": 0.9, "hymn": "",
                 "duration": 200.0, "words": 40, "no_words": False, "heard": "holy holy holy", "lead": 0.5,
                 "tail": 1.0}
        closed = []
        with mock.patch.object(add_songs, "analyse", return_value=dict(found)), \
                mock.patch.object(add_songs, "hymn_lists", return_value=[]):
            w = add_songs.SongReview(None, keys, self.csv, [self.dir.name], on_done=closed.append, **more)
            self.addCleanup(lambda: w.isVisible() and w.done(0))
            _pump(w.save_btn.isEnabled)
        self.assertTrue(w.save_btn.isEnabled())
        return w, closed

    def test_identify_review_saves_titles(self):
        b, c = self.songs["b.mp3"], self.songs["c.mp3"]
        w, closed = self.review([b, c], mode="identify", rows=catalog.load(self.csv))
        self.assertEqual(w.table.item(0, add_songs.TITLE).text(), "Holy, Holy, Holy")
        self.assertEqual(w.table.item(0, add_songs.SEASONS).text(), "Pentecost")
        w.table.item(1, add_songs.USE).setCheckState(Qt.Unchecked)  # the person does not want the second one
        w.table.item(0, add_songs.TITLE).setText("Holy Holy Holy")  # and corrects the first title
        _pump()
        self.assertEqual(w.result[b]["how"], "title you typed")
        w.save()
        rows = catalog.load(self.csv)
        self.assertEqual((rows[b]["title"], rows[b]["seasons"]), ("Holy Holy Holy", "pentecost"))
        self.assertEqual(rows[c]["title"], "Organ")
        self.assertEqual(closed, [None])

    def test_add_review_copies_the_song(self):
        new = os.path.join(self.dir.name, "incoming", "new song.mp3")
        os.makedirs(os.path.dirname(new))
        with open(new, "wb") as fh:
            fh.write(b"song")
        dest = os.path.join(self.dir.name, "library")  # inside a song folder: no new folder to remember
        w, closed = self.review([new], mode="add")
        w.dest.setEditText(dest)
        w.save()
        row = catalog.load(self.csv)[os.path.join(dest, "new song.mp3")]
        self.assertEqual((row["title"], row["enabled"], row["start_silence"]), ("Holy, Holy, Holy", "yes", "0.50"))
        self.assertTrue(os.path.isfile(os.path.join(dest, "new song.mp3")))
        self.assertEqual(closed, [[self.dir.name]])

    def test_review_cancel_saves_nothing(self):
        b = self.songs["b.mp3"]
        w, closed = self.review([b], mode="identify", rows=catalog.load(self.csv))
        w.reject()
        self.assertEqual(catalog.load(self.csv)[b]["title"], "")
        self.assertEqual(closed, [None])


class Updates(unittest.TestCase):
    """Looking for a new version, and downloading it: nothing here reaches the internet."""

    def setUp(self):
        import hashlib
        import io
        import updates
        self.updates, self.io = updates, io
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        env = mock.patch.dict(os.environ, {"CHURCHRADIO_DATA_DIR": self.dir.name})
        env.start()
        self.addCleanup(env.stop)
        self.name = updates.ASSETS[updates._platform()]
        self.file = b"the new version" * 1000
        self.sums = f"{'0' * 64}  another-file\n{hashlib.sha256(self.file).hexdigest()}  {self.name}\n"
        self.release = {"tag_name": "v1.4.0", "html_url": f"https://github.com/{updates.REPO}/releases/tag/v1.4.0",
                        "body": "Intro.\n\n## Install\n\n- not this\n\n## What's new in 1.4.0\n\n"
                                "- **Zoom.** See it `closer`.\n- See the [README](https://example.org).\n\nMore text.\n",
                        "assets": [{"name": n, "size": len(self.file),
                                    "browser_download_url": updates.DOWNLOADS + "v1.4.0/" + n}
                                   for n in (*updates.ASSETS.values(), updates.SUMS)]}

    def served(self, pages):
        """updates._open answers from `pages` ({the end of the address: bytes}) instead of the internet."""
        asked = []

        def _open(url, accept="*/*"):
            asked.append(url)
            body = next(v for k, v in pages.items() if url.endswith(k))
            resp = self.io.BytesIO(body)
            resp.headers = {"Content-Length": str(len(body))}
            return resp

        patch = mock.patch.object(self.updates, "_open", _open)
        patch.start()
        self.addCleanup(patch.stop)
        return asked

    def test_versions(self):
        v = self.updates.version_tuple
        self.assertEqual((v("1.3.1"), v("v1.10.0"), v(" 2.0.0\n")), ((1, 3, 1), (1, 10, 0), (2, 0, 0)))
        self.assertEqual((v("development"), v("0.0.0-dev12"), v("1.3"), v(""), v(None)), (None,) * 5)
        self.assertTrue(v("1.10.0") > v("1.9.9"))
        with mock.patch.object(paths, "version", return_value="development"):
            self.assertFalse(self.updates.is_release())
        with mock.patch.object(paths, "version", return_value="1.3.1"):
            self.assertTrue(self.updates.is_release())
        self.assertFalse(self.updates.can_install())  # from source: nothing to put a new version over

    def test_release_info(self):
        u = self.updates
        info = u.release_info(self.release, "win32")
        self.assertEqual((info["version"], info["name"], info["size"]), ("1.4.0", "ChurchRadio-Studio-Setup.exe", 15000))
        self.assertEqual(info["url"], u.DOWNLOADS + "v1.4.0/ChurchRadio-Studio-Setup.exe")
        self.assertEqual(info["sums_url"], u.DOWNLOADS + "v1.4.0/SHA256SUMS.txt")
        self.assertEqual(u.release_info(self.release, "darwin")["name"], "ChurchRadio-Studio-macOS.dmg")
        self.assertEqual(u.release_info(self.release, "linux")["name"], "ChurchRadio-Studio-Linux-x86_64.tar.gz")
        self.assertEqual(u.whats_new(info["notes"]), ["•  Zoom. See it closer.", "•  See the README."])
        self.assertEqual(u.whats_new("No such part."), [])
        # A file from anywhere else is never taken; nor one that cannot be checked.
        elsewhere = {**self.release, "html_url": "https://example.org/x", "assets": [
            {**a, "browser_download_url": "https://example.org/" + a["name"]} for a in self.release["assets"]]}
        info = u.release_info(elsewhere, "win32")
        self.assertEqual((info["url"], info["sums_url"], info["page"]), ("", "", u.RELEASES_PAGE))
        no_sums = {**self.release, "assets": [a for a in self.release["assets"] if a["name"] != u.SUMS]}
        self.assertEqual(u.release_info(no_sums, "win32")["url"], "")
        self.assertEqual(u.release_info({"tag_name": "v1.4.0", "assets": None}, "linux")["url"], "")

    def test_check(self):
        u = self.updates
        asked = self.served({"/releases/latest": json.dumps(self.release).encode()})
        self.assertEqual(u.check("1.3.1")["version"], "1.4.0")
        self.assertEqual(asked, [u.LATEST_URL])
        self.assertIsNone(u.check("1.4.0"))
        self.assertIsNone(u.check("1.10.0"))  # (not compared as text)
        self.assertEqual(u.check("development")["version"], "1.4.0")  # asked for in About, from source
        self.served({"/releases/latest": b"not json"})
        self.assertRaises(u.UpdateError, u.check, "1.3.1")
        self.served({"/releases/latest": json.dumps({"tag_name": "nightly"}).encode()})
        self.assertRaises(u.UpdateError, u.check, "1.3.1")
        with mock.patch.object(u, "_open", side_effect=OSError("no route")):
            with self.assertRaises(u.UpdateError) as e:
                u.check("1.3.1")
        self.assertIn("Could not reach GitHub", str(e.exception))

    def test_download_is_checked(self):
        u = self.updates
        info = u.release_info(self.release)
        self.served({u.SUMS: self.sums.encode(), self.name: self.file})
        seen = []
        path = u.download(info, lambda got, total: seen.append((got, total)))
        self.assertEqual((path, seen[-1]), (os.path.join(self.dir.name, "update", self.name), (15000, 15000)))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), self.file)
        self.assertEqual(os.listdir(u.folder()), [self.name])  # (no .part left)

        self.served({u.SUMS: self.sums.encode(), self.name: self.file + b"!"})  # changed on the way
        with self.assertRaises(u.UpdateError) as e:
            u.download(info)
        self.assertIn("does not match its checksum", str(e.exception))
        self.assertFalse(os.path.exists(u.folder()))  # the bad file, and the good one before it, are gone

        self.served({u.SUMS: b"no sums here", self.name: self.file})
        self.assertRaises(u.UpdateError, u.download, info)
        self.served({u.SUMS: self.sums.encode(), self.name: self.file})
        self.assertRaises(u.Cancelled, u.download, info, None, lambda: True)
        self.assertFalse(os.path.exists(u.folder()))
        asked = self.served({})
        for bad in ({**info, "url": ""}, {**info, "url": "https://example.org/" + self.name},
                    {**info, "sums_url": "https://example.org/SHA256SUMS.txt"}):
            self.assertRaises(u.UpdateError, u.download, bad)
        self.assertEqual(asked, [])  # nothing was asked of another site

    def test_checksum_lines(self):
        e = self.updates.expected_sum
        a, b = "a" * 64, "B" * 64
        text = f"{a}  ChurchRadio-Studio-Setup.exe\n{b} *ChurchRadio-Studio-macOS.dmg\nshort  x\n"
        self.assertEqual((e(text, "ChurchRadio-Studio-Setup.exe"), e(text, "ChurchRadio-Studio-macOS.dmg")),
                         (a, b.lower()))
        self.assertEqual((e(text, "x"), e(text, "Setup.exe"), e("", "x")), ("", "", ""))

    @unittest.skipIf(sys.platform == "win32", "the Linux way of installing")
    def test_linux_install(self):
        """The download is unpacked, its install.sh is run and the new program is started."""
        import tarfile
        u = self.updates
        src = os.path.join(self.dir.name, "src", "ChurchRadio-Studio")
        os.makedirs(src)
        dest = os.path.join(self.dir.name, "installed")
        with open(os.path.join(src, "install.sh"), "w", encoding="utf-8") as fh:
            fh.write(f'mkdir -p "{dest}" && echo new > "{dest}/ChurchRadio-Studio"\n')
        os.makedirs(u.folder())
        tar_path = os.path.join(u.folder(), u.ASSETS["linux"])
        with tarfile.open(tar_path, "w:gz") as tar:
            tar.add(src, "ChurchRadio-Studio")
        with mock.patch.object(u, "linux_installed_dir", return_value=dest), \
                mock.patch.object(u, "_start") as start:
            text = u._install_linux(tar_path)
        self.assertIn("installed", text)
        start.assert_called_once_with(os.path.join(dest, "ChurchRadio-Studio"))
        self.assertTrue(os.path.isfile(os.path.join(dest, "ChurchRadio-Studio")))
        with open(os.path.join(src, "install.sh"), "w", encoding="utf-8") as fh:
            fh.write("echo no room >&2; exit 3\n")
        with tarfile.open(tar_path, "w:gz") as tar:
            tar.add(src, "ChurchRadio-Studio")
        with mock.patch.object(u, "_start") as start:
            with self.assertRaises(u.UpdateError) as e:
                u._install_linux(tar_path)
        self.assertIn("no room", str(e.exception))
        start.assert_not_called()
        with open(tar_path, "wb") as fh:
            fh.write(b"not a tar file")
        self.assertRaises(u.UpdateError, u._install_linux, tar_path)


class ImportSongList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.songs = os.path.join(self.d, "songs")
        os.makedirs(os.path.join(self.songs, "Christmas"))
        for n in ("Hymn.mp3", os.path.join("Christmas", "Joy.mp3"), "Old.mp3"):
            open(os.path.join(self.songs, n), "w").close()
        self.csv = os.path.join(self.d, "songs.csv")
        old = os.path.join(self.songs, "Old.mp3")
        catalog.save(self.csv, {old: {"file": old, "title": "Old Title", "duration": "100", "seasons": "lent",
                                      "enabled": "yes", "words": "40"}})

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text, encoding="utf-8"):
        p = os.path.join(self.d, "import.csv")
        with open(p, "w", encoding=encoding, newline="") as fh:
            fh.write(text)
        return p

    def test_template_imports_its_own_columns(self):
        p = os.path.join(self.d, "template.csv")
        catalog.write_template(p)
        fields, rows = catalog._read_any(p)
        self.assertEqual(fields, catalog.IMPORT_FIELDS)
        self.assertEqual(len(rows), len(catalog.TEMPLATE_ROWS))
        for r in rows:
            catalog.parse_seasons(r["seasons"])  # the examples use valid season words

    def test_seasons(self):
        self.assertEqual(catalog.parse_seasons("Advent; Christmas"), "advent;christmas")
        self.assertEqual(catalog.parse_seasons("lent, Holy Week"), "lent;holyweek")
        self.assertEqual(catalog.parse_seasons("General"), "")
        self.assertEqual(catalog.parse_seasons("Patriotic"), "patriotic")
        with self.assertRaises(ValueError):
            catalog.parse_seasons("summer")

    def test_import_adds_updates_and_reports(self):
        full = os.path.join(self.songs, "Hymn.mp3")
        p = self.write("File,Title,Seasons,Enabled\n"
                       f"{full},A Mighty Fortress,,yes\n"
                       "Joy.mp3,Joy to the World,,\n"     # name only: found in a sub folder
                       "Old.mp3,,Easter,no\n"              # empty title keeps the old one
                       ",,,\n"                             # empty line: ignored
                       "Missing.mp3,Nope,,\n"
                       "Hymn.mp3,Bad,summer,\n"
                       "Hymn.mp3,Bad,,maybe\n")
        rows, added, updated, problems = catalog.import_csv(self.csv, p, [self.songs], lambda f: 200.0,
                                                            get_edges=lambda f: (0.5, 1.0), log=lambda m: None)
        self.assertEqual((added, updated), (2, 1))
        self.assertEqual(len(problems), 3)
        self.assertIn("Line 6", problems[0])
        self.assertIn("summer", problems[1])
        self.assertIn("maybe", problems[2])
        joy = os.path.join(self.songs, "Christmas", "Joy.mp3")
        self.assertEqual(rows[full]["title"], "A Mighty Fortress")
        self.assertEqual(rows[full]["duration"], "200.0")
        self.assertEqual(rows[full]["start_silence"], "0.50")
        self.assertEqual(rows[joy]["seasons"], "christmas")  # guessed from the folder name
        old = rows[os.path.join(self.songs, "Old.mp3")]
        self.assertEqual((old["title"], old["seasons"], old["enabled"], old["duration"]),
                         ("Old Title", "easter", "no", "100"))
        self.assertEqual(catalog.load(self.csv)[joy]["title"], "Joy to the World")  # saved

    def test_import_permission(self):
        full = os.path.join(self.songs, "Hymn.mp3")
        p = self.write(f"file,permission\n{full},CCLI Streaming License 123456\n")
        rows, *_ = catalog.import_csv(self.csv, p, [self.songs], lambda f: 1.0, log=lambda m: None)
        self.assertEqual(rows[full]["permission"], "CCLI Streaming License 123456")
        self.assertTrue(catalog.cleared(rows[full]))
        p = self.write(f"file,title,permission\n{full},Hymn,\n")  # empty cell keeps it
        rows, *_ = catalog.import_csv(self.csv, p, [self.songs], lambda f: 1.0, log=lambda m: None)
        self.assertEqual(catalog.load(self.csv)[full]["permission"], "CCLI Streaming License 123456")
        self.assertFalse(catalog.cleared({"public_domain": "check"}))

    def test_excel_windows_encoding_and_no_file_column(self):
        p = self.write("file,title\nHymn.mp3,Café Hymn\n", encoding="cp1252")
        rows, added, _u, problems = catalog.import_csv(self.csv, p, [self.songs], lambda f: 1.0, log=lambda m: None)
        self.assertEqual((added, problems), (1, []))
        self.assertEqual(rows[os.path.join(self.songs, "Hymn.mp3")]["title"], "Café Hymn")
        with self.assertRaises(ValueError):
            catalog.import_csv(self.csv, self.write("title\nX\n"), [self.songs], lambda f: 1.0)


def _item(label, desc="Christian hymn", published=None, written=None, classes=("musical work/composition",),
          aliases=(), statuses=(), creators_died=None, translators=(), translators_died=None, licenses=()):
    return {"id": "Q1", "label": label, "desc": desc, "aliases": list(aliases), "classes": list(classes),
            "published": published, "written": written, "statuses": set(statuses),
            "creators_died": creators_died, "translators": list(translators), "translators_died": translators_died,
            "licenses": list(licenses)}


class PublicDomain(unittest.TestCase):
    TODAY = D(2026, 11, 11)

    def setUp(self):
        import pdlookup
        self.pd = pdlookup

    def test_cutoff_moves_each_january(self):
        self.assertEqual(self.pd.cutoff_year(D(2026, 11, 11)), 1930)
        self.assertEqual(self.pd.cutoff_year(D(2027, 1, 1)), 1931)

    def test_titles(self):
        self.assertEqual(self.pd.norm("Holy, Holy, Holy!"), "holy holy holy")
        self.assertEqual(self.pd.norm("Faith & Hope"), "faith and hope")
        self.assertEqual(self.pd.short_title("03 - Amazing Grace (Live)"), "Amazing Grace")
        self.assertEqual(self.pd.short_title("Amazing Grace [My Chains Are Gone]"), "Amazing Grace")
        self.assertEqual(self.pd.short_title("Amazing Grace"), "")

    def judge(self, title, items):
        return self.pd.judge(title, items, self.TODAY)

    def test_old_hymn_is_public_domain(self):
        r = self.judge("Amazing Grace", [
            _item("Amazing Grace", written=1772, published=1779),
            _item("Amazing Grace", desc="vocal track by Judy Collins; 1970 studio recording", classes=["music track"]),
            _item("Amazing Grace", desc="2020 song by DaBaby", published=2020),   # not a hymn: left out
            _item("Amazing Grace", desc="2006 film by Michael Apted", published=2006, classes=["film"]),
        ])
        self.assertEqual(r["status"], "yes")
        self.assertIn("published 1779", r["note"])

    def test_new_song_is_under_copyright(self):
        r = self.judge("In Christ Alone", [
            _item("In Christ Alone", desc="Christian song written by Keith Getty and Stuart Townend", published=2001),
            _item("In Christ Alone", desc="Christian hymn text", classes=["lyrics"]),
        ])
        self.assertEqual(r["status"], "no")
        self.assertIn("2001", r["note"])

    def test_newer_english_version_needs_checking(self):
        r = self.judge("How Great Thou Art", [
            _item("How Great Thou Art", published=1885, aliases=["O store Gud"], creators_died=1940),
            _item("How Great Thou Art", desc="1967 studio album by Elvis Presley", published=1966, classes=["album"]),
            _item("How Great Thou Art", desc="translated Christian hymn; English language version",
                  classes=["translated song"]),
            _item("How Great Thou Art", desc="Swedish folk melody as adapted by Stuart K. Hine", published=1949),
        ])
        self.assertEqual(r["status"], "check")

    def test_old_translation_by_a_translator_long_dead(self):
        r = self.judge("Silent Night", [
            _item("Silent Night", desc='translated song; English version of "Stille Nacht"', creators_died=1863,
                  translators=["John Freeman Young"], translators_died=1885),
            _item("Silent Night", desc="vocal track by Rod Stewart; 2012 studio recording", classes=["track"]),
            _item("Stille Nacht Heilige Nacht", desc="Christmas carol", aliases=["Silent Night"], published=1815),
        ])
        self.assertEqual(r["status"], "yes")
        self.assertIn("translator died 1885", r["note"])

    def test_marked_and_unknown(self):
        self.assertEqual(self.judge("Old Hymn", [_item("Old Hymn", statuses=["Q19652"])])["status"], "yes")
        # An undated translation that is marked public domain is no reason to check.
        self.assertEqual(self.judge("Old Hymn", [
            _item("Old Hymn", published=1529),
            _item("Old Hymn", classes=["edition of a translation"], statuses=["Q19652"])])["status"], "yes")
        self.assertEqual(self.judge("Old Hymn", [_item("Old Hymn", statuses=["Q50423863"])])["status"], "no")
        self.assertEqual(self.judge("Old Hymn", [_item("Old Hymn")])["status"], "unknown")
        self.assertEqual(self.judge("Old Hymn", [_item("Old Hymn", creators_died=1850)])["status"], "yes")
        self.assertIsNone(self.judge("Old Hymn", [_item("Other Hymn", published=1800)]))
        self.assertIsNone(self.judge("Old Hymn", []))
        # Written after the cutoff: it cannot have been published before it.
        self.assertEqual(self.judge("New", [_item("New", written=1990)])["status"], "no")

    def test_free_license_allows_broadcast(self):
        cc = "Creative Commons Attribution-ShareAlike 4.0 International"
        r = self.judge("New Song", [_item("New Song", published=2015, licenses=[cc])])
        self.assertEqual(r["status"], "allowed")
        self.assertIn(cc, r["note"])
        self.assertEqual(self.judge("New Song", [_item("New Song", licenses=["CC0"])])["status"], "allowed")
        nc = self.judge("New Song", [_item("New Song", published=2015,
                                           licenses=["Creative Commons Attribution-NonCommercial 4.0"])])
        self.assertEqual(nc["status"], "check")
        # Another kind of license is no permission; public domain stays Yes.
        self.assertEqual(self.judge("New Song", [_item("New Song", published=2015,
                                                       licenses=["proprietary license"])])["status"], "no")
        self.assertEqual(self.judge("Old Hymn", [_item("Old Hymn", published=1800, licenses=["CC0"])])["status"], "yes")
        self.assertEqual(self.pd.STATUS_LABELS["allowed"], "Allowed")
        # Matched only without the part in brackets: Check, as for Yes.
        allowed = lambda t, today=None: {"status": "allowed", "note": "Allowed: released under CC0.", "source": "x"} \
            if t == "New Song" else None
        self.assertEqual(self.pd.lookup("New Song (Live)", sources=[allowed])["status"], "check")

    def test_lookup_order_and_fallbacks(self):
        old = lambda t, today=None: {"status": "yes", "note": "Public domain (published 1779).", "source": "x"} \
            if t == "Amazing Grace" else None
        r = self.pd.lookup("Amazing Grace (My Chains Are Gone)", sources=[old], today=self.TODAY)
        self.assertEqual(r["status"], "check")  # matched only without the part in brackets
        self.assertEqual(self.pd.lookup("Amazing Grace", sources=[old])["status"], "yes")
        self.assertEqual(self.pd.lookup("Nothing", sources=[old])["status"], "unknown")
        self.assertEqual(self.pd.lookup("  ", sources=[old])["status"], "unknown")

        def offline(t, today=None):
            raise self.pd.LookupError_("Could not reach Wikidata")
        hymns = [{"title": "Abide with Me", "lines": [["abide"]]}, {"title": "New Song", "lines": []}]
        self.assertEqual(self.pd.lookup("Abide With Me", hymns, sources=[offline])["status"], "yes")
        # Listed by title only: the app's list has it as still under copyright.
        self.assertEqual(self.pd.lookup("New Song", hymns, sources=[offline])["status"], "check")
        with self.assertRaises(self.pd.LookupError_):  # offline and not in the hymn list: tell the person
            self.pd.lookup("Unknown Song", hymns, sources=[offline])
        # Online: a "?" from Wikidata is answered by the hymn list, and a title-only entry turns Yes into Check.
        unknown = lambda t, today=None: {"status": "unknown", "note": "No date.", "source": "Wikidata"}
        self.assertEqual(self.pd.lookup("Abide with Me", hymns, sources=[unknown])["status"], "yes")
        self.assertEqual(self.pd.lookup("New Song", hymns, sources=[lambda t, today=None: {
            "status": "yes", "note": "Public domain (published 1812).", "source": "Wikidata"}])["status"], "check")

    def test_real_wikidata_answers(self):
        """Answers saved from Wikidata in November 2026, judged as on 11 November 2026."""
        with open(os.path.join(os.path.dirname(__file__), "wikidata_answers.json"), encoding="utf-8") as fh:
            answers = json.load(fh)
        want = {
            "Amazing Grace": "yes", "A Mighty Fortress Is Our God": "yes", "Silent Night": "yes",
            "Holy, Holy, Holy": "yes", "Great Is Thy Faithfulness": "yes", "Lift High the Cross": "yes",
            "Joy to the World": "yes",            # not the 1970 Hoyt Axton song of the same name
            "O Come O Come Emmanuel": "yes", "Abide with Me": "yes", "It Is Well with My Soul": "yes",
            "How Great Thou Art": "check",        # 1885 Swedish original, English version later
            "Prepare the Royal Highway": "check",  # matched only the 1812 Swedish original
            "In Christ Alone": "no", "Shout to the Lord": "no", "Here I Am to Worship": "no",
            "Be Thou My Vision": "unknown", "10,000 Reasons": None, "Track 03": None,
        }
        for title, status in want.items():
            r = self.judge(title, self.pd.parse(answers[title]))
            self.assertEqual(r and r["status"], status, title)

    def test_parse_and_query_text(self):
        data = {"results": {"bindings": [{
            "item": {"value": "http://www.wikidata.org/entity/Q210211"}, "label": {"value": "Amazing Grace"},
            "desc": {"value": "Christian hymn"}, "aliases": {"value": ""}, "classes": {"value": "musical work/composition"},
            "published": {"value": "1779-01-01T00:00:00Z"}, "created": {"value": "1772-01-01T00:00:00Z"},
            "statuses": {"value": "http://www.wikidata.org/entity/Q19652"}, "creatorsDied": {"value": "1807-12-21T00:00:00Z"},
            "licenses": {"value": "CC0|Creative Commons Attribution 4.0 International"},
        }]}}
        item = self.pd.parse(data)[0]
        self.assertEqual(item["licenses"], ["CC0", "Creative Commons Attribution 4.0 International"])
        self.assertIn("wdt:P275", self.pd.QUERY)
        self.assertEqual((item["id"], item["published"], item["written"], item["creators_died"]),
                         ("Q210211", 1779, 1772, 1807))
        self.assertEqual(item["statuses"], {"Q19652"})
        with mock.patch.object(self.pd, "_get", return_value={"results": {"bindings": []}}) as get:
            self.pd.wikidata_items('Say "Amen"\\ now')
        url = get.call_args[0][0]
        self.assertIn("query.wikidata.org/sparql", url)
        self.assertNotIn("%22Amen%22", url)  # quotes taken out of the title: no broken query


class CommandLine(unittest.TestCase):
    """--build: no window, for Task Scheduler."""

    def setUp(self):
        import cli
        self.cli = cli
        self.tmp = tempfile.TemporaryDirectory()
        self.rec = os.path.join(self.tmp.name, "recordings")
        self.out = os.path.join(self.tmp.name, "out")
        os.makedirs(self.rec)
        os.makedirs(self.out)
        self.cfg = {"setup_done": True, "broadcast_name": "Test Radio", "output_folder": self.out}
        self.old = time.time() - 3600  # an hour ago: finished recording
        cli.drop_lock()

    def tearDown(self):
        self.cli.drop_lock()
        self.tmp.cleanup()

    def recording(self, name, mtime=None):
        p = os.path.join(self.rec, name)
        open(p, "w").close()
        os.utime(p, (mtime or self.old, mtime or self.old))
        return p

    def run_cli(self, *argv, build=None, cfg=None):
        log = os.path.join(self.tmp.name, "run.log")
        if os.path.exists(log):
            os.remove(log)
        # No console, as in the installed program: the log file is the only output.
        with mock.patch.object(self.cli.builder, "load_config", return_value=cfg or self.cfg), \
                mock.patch.object(sys, "stdout", None):
            code = self.cli.main(list(argv) + ["--log", log], build=build)
        with open(log, encoding="utf-8") as fh:
            return code, fh.read()

    def test_only_build_words_switch_it_on(self):
        self.assertTrue(self.cli.build_args(["--build", "x"]))
        self.assertTrue(self.cli.build_args(["--build=x"]))
        self.assertFalse(self.cli.build_args(["C:\\service.mkv"]))   # a file dropped on the icon: the window
        self.assertFalse(self.cli.build_args(["--selftest"]))

    def test_folder_uses_the_newest_recording_and_its_date(self):
        self.recording("BLC 11.08.2026.mkv", self.old - 7 * 86400)
        new = self.recording("BLC 11.15.2026.mkv")
        self.recording("notes.txt")
        service, date, reason = self.cli.choose(self.rec, self.cfg)
        self.assertEqual((service, date, reason), (new, D(2026, 11, 15), None))

    def test_no_date_in_the_name_uses_the_day_it_was_recorded(self):
        sunday = time.mktime((2026, 11, 15, 12, 30, 0, 0, 0, -1))
        p = self.recording("service.mkv", sunday)
        self.assertEqual(self.cli.choose(p, self.cfg, now=sunday + 3600)[1], D(2026, 11, 15))

    def test_nothing_to_do(self):
        self.assertIn("No recordings", self.cli.choose(self.rec, self.cfg)[2])
        p = self.recording("BLC 11.15.2026.mkv", time.time() - 60)
        self.assertIn("still be recording", self.cli.choose(self.rec, self.cfg)[2])
        os.utime(p, (self.old, self.old))
        open(os.path.join(self.out, "Test Radio 2026-11-15.mp3"), "w").close()
        self.assertIn("already made", self.cli.choose(self.rec, self.cfg)[2])
        self.assertEqual(self.cli.choose(self.rec, self.cfg, force=True)[0], p)  # --force: make it again
        with self.assertRaises(ValueError):
            self.cli.choose(os.path.join(self.rec, "missing.mkv"), self.cfg)

    def test_a_run_builds_with_the_options_and_logs(self):
        p = self.recording("service.mkv")
        calls = []

        def build(service, **kw):
            calls.append((service, kw))
            kw["log"]("Writing MP3 ...")
            return os.path.join(self.out, "Test Radio.mp3")

        code, log = self.run_cli("--build", p, "--date", "2026-11-15", "--start", "Keep start",
                                 "--keep-end", "--no-compress", build=build)
        self.assertEqual(code, 0)
        service, kw = calls[0]
        self.assertEqual((service, kw["date"], kw["start_mode"], kw["cut_end"], kw["compress"]),
                         (p, D(2026, 11, 15), "Keep start", False, False))
        self.assertFalse(kw["listen_again"])
        self.run_cli("--build", p, "--force", "--listen-again", build=build)
        self.assertTrue(calls[-1][1]["listen_again"])
        self.assertIn("Writing MP3", log)
        self.assertIn("Saved:", log)
        self.assertFalse(os.path.exists(self.cli.lock_path()))  # the lock is let go

    def test_exit_codes(self):
        p = self.recording("service.mkv")

        def too_long(service, **kw):
            kw["warn"]("Intro + service is 1:05:00.")
            return "x.mp3"

        def fails(service, **kw):
            raise RuntimeError("ffmpeg not found")

        self.assertEqual(self.run_cli("--build", p, build=too_long)[0], 2)
        code, log = self.run_cli("--build", p, build=fails)
        self.assertEqual(code, 1)
        self.assertIn("ffmpeg not found", log)
        self.assertFalse(os.path.exists(self.cli.lock_path()))
        self.assertEqual(self.run_cli("--build", p, "--date", "15/11/2026")[0], 1)
        self.assertEqual(self.run_cli("--build", p, cfg={"setup_done": False})[0], 1)
        code, log = self.run_cli("--build", p, "--dry-run", build=fails)  # dry run builds nothing
        self.assertEqual(code, 0)
        self.assertIn("Dry run", log)
        self.assertEqual(self.run_cli("--build", self.rec + "-missing")[0], 1)

    def test_bad_option_is_a_logged_failure_not_too_long(self):
        with mock.patch.object(self.cli, "default_log_path", return_value=os.path.join(self.tmp.name, "u.log")), \
                mock.patch.object(sys, "stdout", None):
            self.assertEqual(self.cli.main(["--build", "x", "--colour", "red"]), 1)
        with open(os.path.join(self.tmp.name, "u.log"), encoding="utf-8") as fh:
            self.assertIn("ERROR", fh.read())

    def test_one_build_at_a_time(self):
        p = self.recording("service.mkv")
        self.assertTrue(self.cli.take_lock("the app window"))
        code, log = self.run_cli("--build", p, build=lambda s, **kw: "x.mp3")
        self.assertEqual(code, 1)
        self.assertIn("the app window", log)
        self.cli.drop_lock()
        # A lock left by a run that crashed hours ago does not block for ever.
        self.assertTrue(self.cli.take_lock("old run"))
        os.utime(self.cli.lock_path(), (self.old - 5 * 3600, self.old - 5 * 3600))
        self.assertTrue(self.cli.take_lock("new run"))

    def test_old_logs_are_tidied(self):
        folder = os.path.join(self.tmp.name, "logs")
        os.makedirs(folder)
        for i in range(35):
            f = os.path.join(folder, f"build {i:02d}.log")
            open(f, "w").close()
            os.utime(f, (self.old + i, self.old + i))
        self.cli.tidy_logs(folder)
        left = sorted(os.listdir(folder))
        self.assertEqual(len(left), 30)
        self.assertEqual(left[0], "build 05.log")  # the oldest went


class FfmpegBuild(unittest.TestCase):
    """tools/build_ffmpeg.sh (Windows, Linux) and the Mac job of release.yml build the same ffmpeg."""
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    NAMES = ("FFMPEG_VERSION", "LAME_VERSION", "FFMPEG_SHA256", "LAME_SHA256")

    def values(self, path, pattern):
        import re
        with open(os.path.join(self.ROOT, path), encoding="utf-8") as f:
            text = f.read()
        found = {}
        for name in self.NAMES:
            m = re.search(pattern.format(name=name), text, re.M)
            self.assertIsNotNone(m, f"{name} not found in {path}")
            found[name] = m.group(1)
        return found

    def test_same_versions_and_checksums_as_the_mac(self):
        script = self.values("tools/build_ffmpeg.sh", r'^{name}="([^"]+)"')
        mac = self.values(".github/workflows/release.yml", r'^\s+{name}: "([^"]+)"')
        self.assertEqual(script, mac)
        for name in ("FFMPEG_SHA256", "LAME_SHA256"):
            self.assertRegex(script[name], r"^[0-9a-f]{64}$")

    def test_no_prebuilt_ffmpeg_is_downloaded(self):
        with open(os.path.join(self.ROOT, ".github/workflows/release.yml"), encoding="utf-8") as f:
            self.assertNotIn("FFmpeg-Builds", f.read())
