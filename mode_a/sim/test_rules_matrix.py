"""Guard against false green reports. Run from mode_a/sim."""
import unittest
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
