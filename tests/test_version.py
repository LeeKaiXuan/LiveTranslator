import unittest

from core.version import VERSION
from scripts.check_version import check


class VersionTest(unittest.TestCase):
    def test_version_file_has_three_numbers(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")

    def test_allowed(self):
        for args in (
            ("hot-fix/crash", "2.1.0", "2.1.1"),
            ("hot-fix", "2.1.9", "2.1.10"),
            ("develop", "2.1.3", "2.2.0"),
            ("develop", "2.1.3", "3.0.0"),
            ("develop", "", "2.0.0"),
        ):
            with self.subTest(args):
                check(*args)

    def test_refused(self):
        for args in (
            ("hot-fix/crash", "2.1.0", "2.1.0"),  # not raised
            ("hot-fix/crash", "2.1.0", "2.1.2"),
            ("hot-fix/crash", "2.1.0", "2.2.0"),
            ("develop", "2.1.3", "2.1.4"),
            ("develop", "2.1.3", "2.2.1"),
            ("develop", "2.1.3", "2.3.0"),
            ("develop", "2.1.3", "3.1.0"),
            ("develop", "2.1.3", "v2.2.0"),
            ("develop", "2.1.3", ""),
            ("feature/x", "2.1.3", "2.2.0"),
            ("hot-fixes", "2.1.0", "2.1.1"),
            ("hot-fix/crash", "", "2.0.1"),
            ("develop", "", "2.0.1"),
        ):
            with self.subTest(args), self.assertRaises(ValueError):
                check(*args)


if __name__ == "__main__":
    unittest.main()
