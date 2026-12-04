import ast
import asyncio
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class GeminiTimeoutSafetyTests(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.tree = ast.parse(self.source)

    def function_source(self, name):
        node = next(
            item for item in self.tree.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
        )
        return ast.get_source_segment(self.source, node), node

    def test_sdk_is_pinned_to_comparison_version(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("google-genai==2.33.0", requirements)
        self.assertNotIn("google-genai>=", requirements)

    def test_kids_generation_uses_cancellable_async_sdk_and_disables_afc(self):
        source, node = self.function_source("generate_kids_activity_async")
        self.assertIn("await client.aio.models.generate_content", source)
        self.assertIn("AutomaticFunctionCallingConfig(disable=True)", source)
        self.assertNotIn("asyncio.to_thread", source)
        self.assertTrue(
            any(
                isinstance(item, ast.ExceptHandler)
                and isinstance(item.type, ast.Attribute)
                and item.type.attr == "CancelledError"
                and any(isinstance(child, ast.Raise) for child in ast.walk(item))
                for item in ast.walk(node)
            ),
            "CancelledError must be logged and re-raised",
        )

    def test_kids_timeout_is_explicit_and_logs_only_safe_metadata(self):
        source, node = self.function_source("generate_kids_activity_with_timeout")
        self.assertIn("asyncio.wait_for", source)
        self.assertIn("timeout_seconds: float = 40", source)
        self.assertIn("Kids Gemini generation timed out", source)
        self.assertIn("elapsed_ms=%s", source)
        self.assertNotIn("attempt_prompt", source)
        self.assertNotIn("error_message", source)

    def test_global_http_timeouts_and_sdk_retry_are_bounded(self):
        self.assertIn("GEMINI_CONNECT_TIMEOUT_SECONDS = 7.0", self.source)
        self.assertIn("GEMINI_READ_TIMEOUT_SECONDS = 35.0", self.source)
        self.assertIn("GEMINI_WRITE_TIMEOUT_SECONDS = 10.0", self.source)
        self.assertIn("GEMINI_POOL_TIMEOUT_SECONDS = 5.0", self.source)
        self.assertIn("GEMINI_REQUEST_TIMEOUT_MS = 35000", self.source)
        self.assertIn("GEMINI_TOTAL_TIMEOUT_SECONDS = 40.0", self.source)
        self.assertIn("types.HttpRetryOptions(attempts=1)", self.source)
        self.assertIn("httpx_client=_GeminiTimeoutSyncClient()", self.source)
        self.assertIn("httpx_async_client=_GeminiTimeoutAsyncClient()", self.source)

    def test_main_gemini_path_has_one_attempt_and_no_raw_exception_logging(self):
        source, _ = self.function_source("answer_with_gemini")
        self.assertIn("for attempt in range(1):", source)
        self.assertIn("timeout=GEMINI_TOTAL_TIMEOUT_SECONDS", source)
        self.assertNotIn("asyncio.to_thread", source)
        self.assertNotIn("await asyncio.sleep(2)", source)
        self.assertNotIn("message=%s", source)
        self.assertNotIn("logger.exception(", source)

    def test_kids_generation_does_not_retry_invalid_content(self):
        source, _ = self.function_source("generate_kids_activity_async")
        self.assertIn("for attempt in range(1):", source)

    def test_main_reply_uses_async_sdk_for_real_cancellation(self):
        source, node = self.function_source("generate_reply")
        self.assertIsInstance(node, ast.AsyncFunctionDef)
        self.assertIn("await client.aio.models.generate_content", source)
        self.assertNotIn("client.models.generate_content", source)

    def test_kids_request_logs_do_not_include_prompt_or_model_output(self):
        source, node = self.function_source("generate_kids_activity_async")
        self.assertIn("Kids Gemini request started", source)
        self.assertIn("Kids Gemini request failed", source)
        self.assertIn("Kids Gemini request succeeded", source)
        self.assertIn("exception_type=%s", source)
        self.assertNotIn("attempt_prompt=%s", source)
        log_calls = [
            ast.unparse(item) for item in ast.walk(node)
            if isinstance(item, ast.Call)
            and isinstance(item.func, ast.Attribute)
            and isinstance(item.func.value, ast.Name)
            and item.func.value.id == "logger"
        ]
        combined_logs = "\\n".join(log_calls)
        self.assertNotIn("attempt_prompt", combined_logs)
        self.assertNotIn("response.text", combined_logs)

    def test_main_handler_keeps_existing_safe_gemini_diagnostics(self):
        source, _ = self.function_source("answer_with_gemini")
        for marker in (
            "Gemini request started:",
            "Gemini request failed:",
            "elapsed_ms=%s",
            "exception_type=%s",
            "http_status=%s",
            "[REDACTED_API_KEY]",
        ):
            self.assertIn(marker, source)


class AsyncCancellationBehaviorTests(unittest.IsolatedAsyncioTestCase):
    async def test_wait_for_cancels_pending_async_request(self):
        cancelled = asyncio.Event()

        async def pending_request():
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(pending_request(), timeout=0.01)

        self.assertTrue(cancelled.is_set())


if __name__ == "__main__":
    unittest.main()
