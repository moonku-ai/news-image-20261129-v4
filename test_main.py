"""Tests for news-image-20261129 v4 (Harbour Atlas) — TDD, written first.

Run from the repo root:  python3 test_main.py
Builds the glyph atlas first (tools/make_atlas.py, PIL build-time only),
then imports main.py (pure stdlib) and checks content, layout fit and output.
"""
import ast
import os
import struct
import subprocess
import sys
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _build_atlas():
    out = subprocess.run(
        [sys.executable, os.path.join(HERE, "tools", "make_atlas.py")],
        cwd=HERE, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError("make_atlas failed:\n" + out.stdout + out.stderr)


class AtlasSetup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _build_atlas()
        global main
        import main as _main
        main = _main
        main.load_atlas(os.path.join(HERE, "atlas.bin"))


class TestContent(AtlasSetup):
    def test_story_count_63(self):
        self.assertEqual(len(main.STORIES), 63)

    def test_story_ids_unique_1_to_63(self):
        ids = [s["id"] for s in main.STORIES]
        self.assertEqual(sorted(ids), list(range(1, 64)))

    def test_three_heroes_twelve_grid_forty_eight_also(self):
        kinds = [s["kind"] for s in main.STORIES]
        self.assertEqual(kinds.count("hero"), 3)
        self.assertEqual(kinds.count("grid"), 12)
        self.assertEqual(kinds.count("also"), 48)

    def test_every_story_has_required_fields(self):
        for s in main.STORIES:
            for f in ("id", "kind", "region", "city", "headline", "status"):
                self.assertIn(f, s, "story %s missing %s" % (s.get("id"), f))
                self.assertTrue(str(s[f]).strip(), "story %s empty %s"
                                % (s["id"], f))
            self.assertIn(s["status"],
                          ("CONFIRMED", "OFFICIAL", "REPORTED", "CLAIM",
                           "TODAY"))
            self.assertIn(s["region"], main.REGION_ORDER)
            if s["kind"] in ("hero", "grid"):
                for f in ("topic", "body", "source"):
                    self.assertTrue(str(s[f]).strip(),
                                    "story %s empty %s" % (s["id"], f))

    def test_region_counts(self):
        counts = {}
        for s in main.STORIES:
            counts[s["region"]] = counts.get(s["region"], 0) + 1
        self.assertEqual(sum(counts.values()), 63)
        self.assertEqual(counts, {
            "EUROPE": 28, "MIDDLE EAST": 10, "EAST ASIA": 5,
            "N. AMERICA": 5, "OCEANIA": 4, "S.&C. ASIA": 4,
            "LATIN AM.": 4, "SE ASIA": 1, "SCIENCE": 1, "TECH": 1,
        })

    def test_region_order_keys_all_have_colors(self):
        for r in main.REGION_ORDER:
            self.assertIn(r, main.REGION_COLORS)

    def test_heroes_have_why_it_matters(self):
        for s in main.STORIES:
            if s["kind"] == "hero":
                self.assertTrue(s.get("why", "").strip(),
                                "hero %s lacks WHY" % s["id"])

    def test_hero1_seat_bar_sums_to_350(self):
        self.assertEqual(sum(v for _, v in main.HERO1_SEATS), 350)

    def test_hero3_seat_bar_sums_to_22(self):
        self.assertEqual(sum(v for _, v in main.HERO3_SEATS), 22)

    def test_numbers_strip_has_six(self):
        self.assertEqual(len(main.NUMBERS), 6)
        for big, small in main.NUMBERS:
            self.assertTrue(big.strip() and small.strip())

    def test_no_referral_anywhere_in_content(self):
        blob = repr(main.STORIES) + repr(main.NUMBERS)
        self.assertNotIn("referral", blob.lower())
        self.assertNotIn("ref=", blob.lower())

    def test_every_used_char_has_a_glyph(self):
        missing = main.check_glyph_coverage()
        self.assertEqual(missing, [], "missing glyphs: %s" % (missing[:20],))


class TestLayout(AtlasSetup):
    def test_layout_fits_canvas(self):
        boxes = main.compute_layout()
        for name, (x, y, w, h) in boxes.items():
            self.assertGreaterEqual(x, 0, name)
            self.assertGreaterEqual(y, 0, name)
            self.assertLessEqual(x + w, 1024, name)
            self.assertLessEqual(y + h, 1024, name)
        self.assertEqual(boxes["canvas"], (0, 0, 1024, 1024))

    def test_utc_strip_fits_width(self):
        w = main.text_width("sans_b", 9, main.UTC_TEXT)
        self.assertLessEqual(w, 980, "UTC strip %dpx too wide" % w)

    def test_also_lines_fit_columns(self):
        for s in main.STORIES:
            if s["kind"] != "also":
                continue
            line = "%d %s: %s" % (s["id"], s["city"], s["headline"])
            w = main.text_width("sans", 10, line)
            self.assertLessEqual(w, 238, "ALSO %d too wide: %dpx" % (s["id"], w))

    def test_hero_headlines_fit(self):
        for s in main.STORIES:
            if s["kind"] == "hero":
                lines = main.wrap(s["headline"], "serif_b", 17, 312)
                self.assertLessEqual(len(lines), 3, "hero %s headline" % s["id"])

    def test_grid_headlines_fit_two_lines(self):
        for s in main.STORIES:
            if s["kind"] == "grid":
                lines = main.wrap(s["headline"], "serif_b", 12, 218)
                self.assertLessEqual(len(lines), 2, "grid %s headline" % s["id"])


class TestRender(AtlasSetup):
    def test_png_deterministic(self):
        a = main.encode_png(main.render())
        b = main.encode_png(main.render())
        self.assertEqual(a, b)

    def test_png_valid_1024_and_under_1mib(self):
        data = main.encode_png(main.render())
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertLessEqual(len(data), 1048576, "PNG %d bytes" % len(data))
        w, h = struct.unpack(">II", data[16:24])
        self.assertEqual((w, h), (1024, 1024))

    def test_png_decodes_with_zlib(self):
        data = main.encode_png(main.render())
        pos = 8
        idat = b""
        while pos < len(data):
            ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
            if typ == b"IDAT":
                idat += data[pos + 8:pos + 8 + ln]
            pos += 12 + ln
        raw = zlib.decompress(idat)
        self.assertEqual(len(raw), 1024 * (1 + 1024 * 3))

    def test_main_py_stdlib_only(self):
        tree = ast.parse(open(os.path.join(HERE, "main.py")).read())
        allowed = {"json", "math", "os", "struct", "sys", "zlib"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.assertIn(a.name.split(".")[0], allowed, a.name)
            elif isinstance(node, ast.ImportFrom):
                self.assertIn((node.module or "").split(".")[0], allowed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
