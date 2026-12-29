import unittest

from openworld.services.osint import clean_domain, clean_ip


class ValidationTests(unittest.TestCase):
    def test_domain_validation_and_idna(self):
        self.assertEqual(clean_domain("Example.COM."), "example.com")
        self.assertTrue(clean_domain("münich.example").startswith("xn--"))
        for invalid in ("https://example.com", "example.com/path", "bad domain", "localhost", "1.2.3.4"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                clean_domain(invalid)

    def test_ip_validation(self):
        self.assertEqual(clean_ip("8.8.8.8"), "8.8.8.8")
        self.assertEqual(clean_ip("2001:4860:4860::8888"), "2001:4860:4860::8888")
        with self.assertRaises(ValueError):
            clean_ip("example.com")


if __name__ == "__main__":
    unittest.main()
