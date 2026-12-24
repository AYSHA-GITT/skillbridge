"""The Ollama availability check is a network call, so its result is reused for a minute."""
from tests.base import app  # noqa: F401  must be first

import unittest
import urllib.error
from unittest import mock

from utils import ai_providers as AP


class OllamaAvailabilityCacheTests(unittest.TestCase):
    def setUp(self):
        self.provider = AP.OllamaProvider(base_url="http://127.0.0.1:9")

    def test_default_address_avoids_the_localhost_ipv6_attempt(self):
        with mock.patch.dict("os.environ", {"OLLAMA_BASE_URL": ""}):
            self.assertEqual(AP.OllamaProvider().base_url, "http://127.0.0.1:11434")

    def test_check_runs_once_per_ttl(self):
        clock = [1000.0]
        with mock.patch.object(AP.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(AP.urllib.request, "urlopen",
                                  side_effect=urllib.error.URLError("refused")) as urlopen:
            self.assertFalse(self.provider.is_available())
            self.assertFalse(self.provider.is_available())
            self.assertEqual(urlopen.call_count, 1)
            clock[0] += AP.OllamaProvider.AVAILABILITY_TTL_SECONDS + 1
            self.assertFalse(self.provider.is_available())
            self.assertEqual(urlopen.call_count, 2)

    def test_failed_generation_marks_ollama_unavailable(self):
        self.provider._available, self.provider._checked_at = True, AP.time.monotonic()
        with mock.patch.object(AP.urllib.request, "urlopen", side_effect=urllib.error.URLError("refused")):
            with self.assertRaises(RuntimeError):
                self.provider.generate_text("hi")
            self.assertFalse(self.provider.is_available())


if __name__ == "__main__":
    unittest.main()
