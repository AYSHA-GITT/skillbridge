"""Heavy libraries load on first use; that must be safe under concurrent requests, and
Gemini calls must give up after a bounded time instead of hanging the request."""
from tests.base import app  # noqa: F401  must be first

import os
import subprocess
import sys
import threading
import unittest
from unittest import mock

import httpx

from tests.base import BACKEND_DIR
from utils import gemini_client


class SalaryConcurrencyTests(unittest.TestCase):
    def test_requests_arriving_during_training_all_use_ridge(self):
        from ml.salary_model import SalaryPredictor
        predictor = SalaryPredictor()
        real_load = predictor._load_data
        gate = threading.Event()

        def slow_load():
            gate.wait(2)      # keep the first request inside training while others arrive
            return real_load()

        predictor._load_data = slow_load
        methods, errors = [], []

        def worker():
            try:
                methods.append(predictor.predict_salary(["python", "sql", "flask"], 0)["method"])
            except Exception as e:  # pragma: no cover - reported below
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        gate.set()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(len(methods), 12)
        self.assertTrue(all(m.startswith("Ridge") for m in methods), methods)


class StartupImportTests(unittest.TestCase):
    def test_app_start_does_not_import_heavy_libraries(self):
        code = ("import sys, app; heavy = [m for m in ('sklearn', 'pandas', 'google.genai', 'flwr', 'torch') "
                "if m in sys.modules]; print(','.join(heavy))")
        env = {**os.environ, "RUN_JOB_SCHEDULER_IN_PROCESS": "0"}
        r = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env,
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "", "")


class GeminiTimeoutTests(unittest.TestCase):
    def test_client_is_created_with_a_timeout(self):
        with mock.patch.dict(os.environ, {"GEMINI_TIMEOUT_SECONDS": "7"}):
            client = gemini_client.make_client("test-key")
        self.assertEqual(client._api_client._http_options.timeout, 7000)

    def test_invalid_timeout_setting_uses_the_default(self):
        for bad in ("abc", "0", "-5"):
            with mock.patch.dict(os.environ, {"GEMINI_TIMEOUT_SECONDS": bad}):
                self.assertEqual(gemini_client.timeout_seconds(), gemini_client.DEFAULT_TIMEOUT_SECONDS)

    def test_wrapped_timeouts_are_recognised(self):
        try:
            try:
                raise httpx.ReadTimeout("slow")
            except httpx.ReadTimeout as inner:
                raise RuntimeError("wrapped") from inner
        except RuntimeError as outer:
            self.assertTrue(gemini_client.is_timeout(outer))
        self.assertFalse(gemini_client.is_timeout(ValueError("429 quota")))

    def test_a_timeout_stops_trying_other_models_and_falls_back(self):
        from utils import roadmap_generator as RG
        client = mock.Mock()
        client.models.generate_content.side_effect = httpx.ReadTimeout("slow")
        with mock.patch.object(RG, "get_genai_client", lambda: client):
            plan = RG.generate_roadmap_days("SQL", 3)
        self.assertEqual(client.models.generate_content.call_count, 1)
        self.assertTrue(plan)

    def test_provider_manager_stops_after_a_gemini_timeout(self):
        from utils.ai_providers import GeminiProvider
        provider = GeminiProvider(api_key="test-key")
        client = mock.Mock()
        client.models.generate_content.side_effect = httpx.ConnectTimeout("slow")
        provider._client = client
        with self.assertRaises(RuntimeError):
            provider.generate_text("hello")
        self.assertEqual(client.models.generate_content.call_count, 1)


if __name__ == "__main__":
    unittest.main()
