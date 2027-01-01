"""Guard against false green reports. Run from mode_a/sim."""
import tempfile
import unittest
from pathlib import Path

import faq_probes
from unittest.mock import patch

import rules_matrix as matrix


def log(*cases):
    tests = ("competitive::tests::declaration_matrix_in_both_seats",) + cases
    return "".join(f"test {s} ... ok\n" for s in tests) + (
        f"test result: ok. {len(tests)} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;")


class MatrixTests(unittest.TestCase):
    def test_witness_must_be_unique_and_pass(self):
        resolve = matrix.witnesses(log("a::good", "a::dup", "b::dup"))
        self.assertEqual(resolve("good"), "a::good")
        for name in ("dup", "gone"):
            with self.assertRaises(ValueError):
                resolve(name)

    def test_reject_broken_baseline(self):
        for text in ("", log()+"\ntest result: FAILED", log()+"\ntest bad ... ok\n",
                     log().replace("0 ignored", "1 ignored")):
            with self.assertRaises(ValueError):
                matrix.witnesses(text)

    def test_unvisited_assertion_is_not_evidence(self):
        rows = [{"test": "test_a", "assertion": "assert!(ready);"}]
        with self.assertRaisesRegex(ValueError, "Unreached"):
            faq_probes.check_hits(rows, "test test_a ... ok")
        faq_probes.check_hits(rows, "FAQ_HIT_0\n")

    def test_probe_matches_exact_assertion_and_occurrence(self):
        cases = [{"source": "/cards/"+str(i), "scope": "direct", "tests": "two"}
                 for i in range(42)]
        probes = [{"question": str(i), "test": "two", "assertion": "assert!(a);",
                   "occurrence": "2"} for i in range(42)]
        with tempfile.TemporaryDirectory() as td:
            src = Path(td)
            rust = src/"example.rs"
            rust.write_text("fn two() {\nassert!(a);\nassert!(a);\n}", encoding="utf8")
            faq_probes.instrument(src, cases, probes)
            text = rust.read_text(encoding="utf8")
            self.assertGreater(text.index("FAQ_HIT_0"), text.rindex("assert!(a);"))
            probes[0]["assertion"] = "assert!(b);"
            with self.assertRaisesRegex(ValueError, "Missing assertion"):
                faq_probes.instrument(src, cases, probes)

    def test_no_missing_or_surviving_mutants(self):
        read = matrix.read
        evidence = read("mutations.csv")
        for rows, message in [(evidence[1:], "inventory"),
                              ([dict(evidence[0], status="survived")]+evidence[1:], "Undetected")]:
            with patch.object(matrix, "read", lambda f: rows if f == "mutations.csv" else read(f)):
                with self.assertRaisesRegex(ValueError, message):
                    matrix.coverage(log())


if __name__ == "__main__":
    unittest.main()
