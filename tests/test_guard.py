"""Synthetic examples only. No account, external service, or secret is required."""

import unittest
from unittest.mock import patch

from pareja.guard import findings, redact


class GuardTests(unittest.TestCase):
    def assert_masked(self, kind, *samples):
        for sample in samples:
            with self.subTest(sample=sample):
                wrapped = f"Before «{sample}» after."
                self.assertEqual(findings(wrapped), [kind])
                expected = f"Before «[REDACTED:{kind}]» after."
                self.assertEqual(redact(wrapped), expected)
                self.assertEqual(findings(expected), [])

    def assert_clean(self, *samples):
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(findings(sample), [])
                self.assertEqual(redact(sample), sample)

    def test_mail(self):
        self.assert_masked(
            "email",
            "sample+build@lab.test",
            "test_o'neil@sub.lab.test",
            "someone@EXAMPLE.COM.lab.test",
            "tést@dömain.test",
            "x＠ｌａｂ．ｔｅｓｔ",
            "x@\u200blab.test",
        )
        self.assertEqual(redact("'x@lab.test'."), "'[REDACTED:email]'.")
        self.assertEqual(redact("x@lab.test."), "[REDACTED:email].")

    def test_example_domains_are_exact_or_subdomains(self):
        self.assert_clean(
            "developer@example.com",
            "name.surname+test@EXAMPLE.org.",
            "dev@ci.example.net",
            "fake@no-mail.invalid",
            "mail@invalid",
        )

        # A matching suffix is not itself a subdomain. Use reserved names only.
        with patch("pareja.guard._EXAMPLES", ("example.test",)):
            self.assert_clean("dev@example.test", "dev@sub.example.test")
            self.assert_masked("email", "user@notexample.test")

    def test_code_and_package_coordinates(self):
        self.assert_clean(
            "",
            "@decorator\n@scope/widget widget@3.14.1",
            "result = x@y.z",
            "git clone git@github.com:org/demo.git",
            "git+ssh://git@github.com/org/demo.git",
            "api_key = os.getenv('MY_API_KEY')",
            "password = client.get_password()",
            'ACCESS_TOKEN="${MY_TOKEN}"',
            "Basic authentication and Bearer credentials",
            "v1.612345678.0",
            "0.612345678",
            "1234567890123456789",
            "sha=be123a456b7d8f09",
            "id=x1234567z_suffix",
            "20261231T235959Z",
            "x@example.com git@host",
        )

    def test_secret_prefixes(self):
        fake = "A0" * 21
        self.assert_masked(
            "secret",
            "sk-" + fake,
            "sk-ant-" + fake,
            "ghp_" + fake,
            "github_pat_" + fake,
            "glpat-" + fake,
            "AIza" + fake,
            "xoxb-" + fake,
            "sk_live_" + fake,
            "AKIA" + fake[:16],
            "eyJ" + fake + "." + fake + "." + fake,
        )

    def test_credential_values_do_not_remove_their_keys(self):
        pairs = [
            ("Authorization: Bearer abc123fake.", "Authorization: Bearer [REDACTED:secret]."),
            ("Authorization: Basic abcDEF09==", "Authorization: Basic [REDACTED:secret]"),
            ("https://u:pw@lab.test/path", "https://[REDACTED:secret]@lab.test/path"),
            ("https://:pw@lab.test/path", "https://[REDACTED:secret]@lab.test/path"),
            ("https://u:@lab.test/path", "https://[REDACTED:secret]@lab.test/path"),
            ("api_key = 'dummy value'", "api_key = '[REDACTED:secret]'"),
            ('"refreshToken": "dummy token"', '"refreshToken": "[REDACTED:secret]"'),
            ('{"client_secret": "not a real key"}', '{"client_secret": "[REDACTED:secret]"}'),
            ("DEMO_API_KEY=abc123notarealkey", "DEMO_API_KEY=[REDACTED:secret]"),
        ]
        for raw, masked in pairs:
            with self.subTest(raw=raw):
                self.assertEqual(findings(raw), ["secret"])
                self.assertEqual(redact(raw), masked)
                self.assert_clean(masked)

    def test_private_key_block_including_payload(self):
        for kind in ("", "RSA ", "ENCRYPTED ", "OPENSSH "):
            begin = "-----BEGIN " + kind + "PRIVATE KEY-----\n"
            end = "-----END " + kind + "PRIVATE KEY-----"
            block = begin + "synthetic payload\n" + end
            self.assert_masked("secret", block)
            self.assertEqual(redact(begin + "incomplete"), "[REDACTED:secret]")
            self.assertEqual(redact(block + "\n" + block), "[REDACTED:secret]\n[REDACTED:secret]")
        tag = "PGP PRIVATE KEY BLOCK"
        self.assert_masked("secret", f"-----BEGIN {tag}-----\nsynthetic\n-----END {tag}-----")

    def test_ibans_accept_lettered_bban_and_preserve_next_word(self):
        self.assert_masked(
            "iban",
            "es00 0000 0000 0000 0000 0000",
            "ES00 0000 0000 00 0000000000",
            "ES00" + "0" * 20,
            "GB00 DUMY 0000 0000 0000 00",
            "FR00 0000 0000 0000 0000 0000 X00",
            "DE00-0000-0000-0000-0000-00",
            "NO00 0000 0000 000",
            "NL00 ZERO 0000 0000 00",
            "CH00\u202f0000\u202f0000\u202f0000\u202f0000\u202f0",
        )
        self.assert_clean("ES00 0000", "DE00" + "0" * 19, "es00" + "z" * 20)

    def test_spanish_ids(self):
        self.assert_masked(
            "spanish_id",
            "00000000T",
            "00.000.000-T",
            "00 000 000 t",
            "X0000000T",
            "Y-0.000.000-N",
            "z 0000000 b",
            "００００００００Ｔ",
        )

    def test_spanish_phones(self):
        self.assert_masked(
            "spanish_phone",
            "600000000",
            "0034 700 000 000",
            "+34-900-00-00-00",
            "800.000.000",
            "+34 (900) 000 000",
            "90 000 00 00",
            "６００ ０００ ０００",
            "٦٠٠ ٠٠٠ ٠٠٠",
        )

    def test_stable_order_without_echo_or_duplicates(self):
        sample = (
            "PrivateProject 600000000 00000000T\n"
            "ES00 0000 0000 0000 0000 0000\n"
            "Authorization: Bearer dummy00000000\n"
            "a@lab.test a@lab.test"
        )
        self.assertEqual(
            findings(sample, ["privateproject"]),
            ["email", "secret", "iban", "spanish_id", "spanish_phone", "blocked_term"],
        )

    def test_literal_terms_with_expansion_and_original_offsets(self):
        text = "İ ✨ Straße, STRASSE, s\u200btraße, RE\u0301SUME\u0301. 👩‍💻\n"
        terms = [" straße ", "résumé", "  ", "", "\u200b"]
        tag = "[REDACTED:blocked_term]"
        self.assertEqual(findings(text, iter(terms)), ["blocked_term"])
        expected = f"İ ✨ {tag}, {tag}, {tag}, {tag}. 👩‍💻\n"
        self.assertEqual(redact(text, iter(terms)), expected)
        self.assertEqual(redact("xx(a|b)*yy", ["(a|b)*"]), f"xx{tag}yy")
        self.assertEqual(redact("xTARGETy", "target"), f"x{tag}y")

    def test_overlapping_detections_are_merged(self):
        self.assertEqual(findings("user@lab.test", ["lab"]), ["email", "blocked_term"])
        self.assertEqual(redact("user@lab.test", ["lab"]), "[REDACTED:mixed]")
        self.assertEqual(redact("abcdef", ["ab", "bcde", "ef"]), "[REDACTED:blocked_term]")
        self.assertEqual(redact("ß", ["s"]), "[REDACTED:blocked_term]")
        self.assertEqual(redact("abababa", ["aba"]), "[REDACTED:blocked_term]")
        self.assertEqual(redact("a" * 100_000, ["a" * 2_500]), "[REDACTED:blocked_term]")

    def test_reject_non_text_without_echo(self):
        for func in (findings, redact):
            with self.assertRaisesRegex(TypeError, "^expected text$"):
                func(b"not text")
            with self.assertRaisesRegex(TypeError, "^expected text$"):
                func("hello", [None])

    def test_long_identifiers_and_malformed_blocks(self):
        # Regression cases for expensive rescanning. No machine-dependent deadline.
        self.assert_clean("q" * 100_000, "a@" + "q" * 100_000)
        self.assertEqual(redact(("a" * 100_000) + "@lab.test"), "[REDACTED:email]")
        header = "-----BEGIN " + "PRIVATE KEY-----"
        self.assertEqual(redact(header * 4_000), "[REDACTED:secret]")


if __name__ == "__main__":
    unittest.main()
