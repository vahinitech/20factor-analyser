# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Photo inputs must not fabricate measurements or lose orientation."""

import io
import os
import sys
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageOps

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from vision import computer_vision
import scoring
from backend.tests.test_server_pipeline import _load_server


class TestPhotoValidity(unittest.TestCase):
    def test_empty_regions_cannot_be_scored_directly(self):
        with self.assertRaisesRegex(ValueError, "No handwriting"):
            scoring.build_analysis(np.full((40, 80, 3), 255, np.uint8), [], {})

    def test_cv_fallback_does_not_score_recognition_factors(self):
        # fallback_line_regions() output: no text, placeholder confidence,
        # level rectangles. Letter formation must not read as 0.2 and line
        # angle as a perfect 10 when no OCR line existed.
        arr = np.full((400, 600, 3), 255, dtype=np.uint8)
        for y in (40, 120, 200, 280):
            arr[y : y + 30, 40:520] = 30
        lines = computer_vision.fallback_line_regions(arr)
        self.assertTrue(lines)
        result = scoring.build_analysis(arr, lines, {}).to_dict()
        by_n = {f["n"]: f for f in result["results"]}
        for n in (1, 3, 6, 7, 8, 9, 11, 12, 17, 18, 19, 20):
            if (
                n == 6
                and by_n[n]["scoringInputs"]["method"] == "zone_geometry"
            ):
                continue
            self.assertTrue(by_n[n]["unmeasured"], n)
            self.assertEqual(by_n[n]["unmeasuredKind"], "ocr")
            self.assertEqual(by_n[n]["value"], "Not measured")
        for n in (5, 10):
            self.assertFalse(by_n[n]["unmeasured"], n)
        for n in (2, 4):
            self.assertEqual(by_n[n]["unmeasuredKind"], "imu", n)
        self.assertTrue(
            all(
                not r["unmeasured"]
                for r in result["topWeak"] + result["topStrong"]
            )
        )
        self.assertEqual(
            result["measuredCount"],
            sum(not f["unmeasured"] for f in result["results"]),
        )

    def test_word_spacing_is_measured_inside_one_ocr_line(self):
        # PP-OCR returns one box per line. Five ink "words" with gaps of
        # 20, 20, 60 and 20 px must give an uneven spacing score, not the
        # perfect 10 an empty gap list used to produce.
        arr = np.full((120, 700, 3), 255, dtype=np.uint8)
        x = 20
        for gap in (20, 20, 60, 20, 0):
            arr[40:70, x : x + 80] = 20
            x += 80 + gap
        line = {
            "text": "one two three four five",
            "score": 0.9,
            "box": [10, 30, x, 50],
            "poly": [[10, 30], [10 + x, 30], [10 + x, 80], [10, 80]],
        }
        self.assertEqual(
            sorted(computer_vision.line_word_gaps(arr, line)),
            [20.0, 20.0, 20.0, 60.0],
        )
        result = scoring.build_analysis(arr, [line], {}).to_dict()
        spacing = result["results"][7]
        self.assertFalse(spacing["unmeasured"])
        self.assertLess(spacing["score"], 10.0)

    def _one_line(self, text):
        arr = np.full((160, 300, 3), 255, dtype=np.uint8)
        lines = [
            {
                "text": text,
                "score": 0.9,
                "box": [20, 30, 200, 30],
                "poly": [[20, 30], [220, 30], [220, 60], [20, 60]],
            }
        ]
        result = scoring.build_analysis(arr, lines, {}).to_dict()
        return {f["n"]: f for f in result["results"]}, result

    def test_non_latin_page_does_not_score_latin_letter_factors(self):
        # Loops (3) and letter zones (6) count English letters. A Telugu
        # page has none, so both must read "not measured", not a 0 that
        # pulls the overall score down.
        telugu = "\u0c05\u0c2e\u0c4d\u0c2e \u0c28\u0c3e\u0c28\u0c4d\u0c28"
        by_n, result = self._one_line(telugu)
        for n in (3, 6):
            self.assertTrue(by_n[n]["unmeasured"], n)
            self.assertEqual(by_n[n]["unmeasuredKind"], "script")
            self.assertEqual(by_n[n]["value"], "Not measured")
            self.assertTrue(by_n[n]["unmeasuredReason"])
        # Factors measured from the ink are still scored.
        self.assertFalse(by_n[1]["unmeasured"])
        self.assertFalse(by_n[5]["unmeasured"])
        ranked = {f["n"] for f in result["topWeak"]}
        self.assertNotIn(3, ranked)
        self.assertNotIn(6, ranked)

    def test_english_page_still_scores_latin_letter_factors(self):
        by_n, _ = self._one_line("hello world")
        # Loop Closure and Ascender/Descender Control read the script, but
        # this blank page has no ink to find a bowl or a tall letter in:
        # too little to measure, not the wrong script.
        for n in (3, 6):
            self.assertTrue(by_n[n]["unmeasured"], n)
            self.assertEqual(by_n[n]["unmeasuredKind"], "insufficient", n)

    def test_photo_excludes_motion_from_scores_and_rankings(self):
        arr = np.full((160, 300, 3), 255, dtype=np.uint8)
        lines = [
            {
                "text": "hello world",
                "score": 0.9,
                "box": [20, 30, 200, 30],
                "poly": [[20, 30], [220, 30], [220, 60], [20, 60]],
            }
        ]
        # One line has no overall (vahini-web#480); allow it here to check
        # what the overall counts.
        with patch.object(scoring, "_OVERALL_MIN_LINES", 1):
            result = scoring.build_analysis(arr, lines, {}).to_dict()
        self.assertEqual(len(result["results"]), 20)
        # The blank synthetic page has no ink between words, so Word
        # Spacing is unmeasured rather than a perfect score, there is no
        # ink to find a closed bowl in, and one line has no margin to
        # measure (#200, #201). Nor is there ink to measure tall letters,
        # letter gaps, a wave or a lean in (vahini-web#484, #492).
        for n in (3, 6, 8, 9, 10, 11, 12, 17):
            factor = result["results"][n - 1]
            self.assertTrue(factor["unmeasured"], n)
            self.assertEqual(factor["unmeasuredKind"], "insufficient")
        self.assertEqual(result["measuredCount"], 6)
        pen_only = [result["results"][i] for i in (1, 3, 12, 13, 14, 15)]
        for factor in pen_only:
            self.assertTrue(factor["unmeasured"])
            self.assertEqual(factor["conf"], "imu")
            self.assertFalse(factor["imuMeasured"])
            self.assertTrue(factor["unmeasuredReason"])
        dynamics = result["sections"][2]
        self.assertIsNone(dynamics["avg"])
        self.assertIsNone(dynamics["avg100"])
        self.assertEqual(dynamics["scoredCount"], 0)
        # The overall counts only scoring._OVERALL_POINTS, measured ones;
        # one short line gives Size too few words to count.
        size = result["results"][4]
        self.assertTrue(size["basedOn"].endswith(" lines"))
        counted = [
            r
            for r in result["results"]
            if r["n"] in scoring._OVERALL_POINTS
            and not r["unmeasured"]
            and r["n"] != 5
        ]
        points = [scoring._OVERALL_POINTS[r["n"]] for r in counted]
        expected = round(
            sum(p * r["score"] for p, r in zip(points, counted))
            / sum(points)
            * 10
        )
        self.assertEqual(dynamics["weight"], 0.0)
        self.assertAlmostEqual(
            sum(s["weight"] for s in result["sections"]), 1.0, places=3
        )
        self.assertEqual(result["overall"], expected)
        self.assertEqual(result["overallMeasured"], expected)
        self.assertTrue(
            all(
                not r["unmeasured"]
                for r in result["topWeak"] + result["topStrong"]
            )
        )
        pen = next(g for g in result["plainGroups"] if g["id"] == "pen")
        # Smoothness (4) and the Dynamics all need the sensor pen.
        self.assertEqual(pen["measuredCount"], 0)
        self.assertIsNone(pen["score"])

    def test_blank_page_refused_with_or_without_ocr_error(self):
        # Without an OCR error a blank page is "no handwriting". With one,
        # the server cannot tell a blank page from an unread one, so it
        # asks for a retry (#112) and still never scores.
        server = _load_server()
        arr = np.full((160, 300, 3), 255, dtype=np.uint8)
        for error, code in (
            ("", "no_handwriting"),
            ("OCR unavailable", "ocr_unavailable"),
        ):
            with self.subTest(error=error), patch.object(
                server.recognizer,
                "collect_lines",
                return_value=([], error, "paddle", {}),
            ), patch.object(
                server.recognizer, "extract_hand_lines", return_value=([], [])
            ), patch.object(
                server.scoring, "build_analysis"
            ) as build:
                result = server._report_python_process(arr, b"", "en", "")
                self.assertFalse(result["ok"])
                self.assertEqual(result["error_code"], code)
                self.assertIsNone(result.get("analysis"))
                self.assertEqual(result.get("factor_regions", {}), {})
                self.assertNotIn("fully printed", result["error"])
                build.assert_not_called()

    def test_image_exif_orientation_applied_before_resizing(self):
        arr = np.full((40, 80, 3), 255, dtype=np.uint8)
        arr[:20, :40] = [255, 0, 0]
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                exif = Image.Exif()
                exif[274] = orientation
                buf = io.BytesIO()
                Image.fromarray(arr).save(buf, format="PNG", exif=exif)
                raw = buf.getvalue()
                expected = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
                actual = computer_vision.decode_image(raw)
                np.testing.assert_array_equal(
                    np.array(actual), np.array(expected)
                )
                resized = computer_vision.to_numpy(raw, max_side=40)
                self.assertEqual(
                    resized.shape[:2],
                    (expected.height // 2, expected.width // 2),
                )


if __name__ == "__main__":
    unittest.main()
