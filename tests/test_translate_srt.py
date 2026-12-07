import contextlib
import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.translate_srt import main, parse_srt, translate_srt


class TranslateSrtTests(unittest.TestCase):
    def test_preserves_identifiers_timing_overlaps_and_brackets(self):
        source = (
            "17\n00:01:30,880 --> 00:01:35,280\nHello [music]\n\n"
            "19\n00:01:33,119 --> 00:01:37,759\nfriend\n"
        )
        translations = {"Hello": "Hola", "music": "musica", "friend": "amigo"}
        with contextlib.redirect_stdout(io.StringIO()):
            result = translate_srt(parse_srt(source), translations.__getitem__)
        self.assertEqual(
            result,
            "17\n00:01:30,880 --> 00:01:35,280\nHola [musica]\n\n"
            "19\n00:01:33,119 --> 00:01:37,759\namigo\n",
        )

    def test_invalid_input_and_empty_output_fail(self):
        for text in ("", "1\ninvalid\nhello", "1\n00:00:01,000 --> 00:00:01,000\nhello"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_srt(text)
        with self.assertRaisesRegex(ValueError, "Cue 1"):
            translate_srt([("1", "00:00:00,000 --> 00:00:01,000", "hello")], lambda text: "")

    def test_cli_fails_before_loading_model_for_existing_output(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "in.srt"
            output = Path(directory) / "out.srt"
            source.write_text("invalid", encoding="utf-8")
            output.write_text("existing", encoding="utf-8")
            with patch("sys.argv", ["translate_srt.py", str(source), "--output", str(output)]):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(main(), 1)
            self.assertEqual(output.read_text(encoding="utf-8"), "existing")

    def test_reverse_cli_uses_church_cap_provider_and_warns_on_unchanged(self):
        calls = []

        class FakeTranslator:
            def __init__(self, source_language):
                calls.append(("source", source_language))

            def provider_status(self, provider):
                return {"ready": True}

            def translate(self, text, target, *, enabled, provider):
                calls.append((text, target, enabled, provider))
                return SimpleNamespace(
                    applied=False, text=text,
                    warning="Recommended package translation returned the source caption.",
                )

        fake_i18n = SimpleNamespace(CT2_SMALL100_PROVIDER="ct2small100", LocalTranslator=FakeTranslator)
        with TemporaryDirectory() as directory:
            source = Path(directory) / "in.srt"
            output = Path(directory) / "out.srt"
            source.write_text("1\n00:00:00,000 --> 00:00:01,000\ngratituer\n", encoding="utf-8")
            with (
                patch.dict(sys.modules, {"app.i18n": fake_i18n}),
                patch("sys.argv", [
                    "translate_srt.py", str(source), "--output", str(output), "--source-language", "es",
                ]),
                contextlib.redirect_stderr(io.StringIO()) as stderr,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main(), 0)
            self.assertEqual(output.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))
            self.assertIn("unchanged", stderr.getvalue())
        self.assertEqual(calls, [
            ("source", "es"), ("gratituer", "en", True, "ct2small100"),
        ])

    def test_provider_failure_does_not_create_output(self):
        class FakeTranslator:
            def __init__(self, source_language):
                pass

            def provider_status(self, provider):
                return {"ready": True}

            def translate(self, text, target, *, enabled, provider):
                return SimpleNamespace(applied=False, text=text, warning="Translation failed.")

        fake_i18n = SimpleNamespace(CT2_SMALL100_PROVIDER="ct2small100", LocalTranslator=FakeTranslator)
        with TemporaryDirectory() as directory:
            source = Path(directory) / "in.srt"
            output = Path(directory) / "out.srt"
            source.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
            with (
                patch.dict(sys.modules, {"app.i18n": fake_i18n}),
                patch("sys.argv", ["translate_srt.py", str(source), "--output", str(output)]),
                contextlib.redirect_stderr(io.StringIO()) as stderr,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main(), 1)
            self.assertFalse(output.exists())
            self.assertIn("Cue 1: Translation failed", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
