import copy
import io
import json
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path

from safe_update import HubSpotClient, SafeUpdateError, apply_changes, run

PLAN = json.loads((Path(__file__).parent.parent / "plan.example.json").read_text(encoding="utf-8"))


def make_flow():
    return {
        "id": "123", "name": "Workflow de exemplo", "revisionId": "7", "isEnabled": False,
        "type": "PLATFORM_FLOW", "createdAt": "a", "updatedAt": "b",
        "enrollmentCriteria": {"type": "MANUAL"},
        "actions": [
            {"actionId": "1", "type": "CUSTOM_CODE", "sourceCode": "const LIMIT = 10;\nrun(LIMIT);"},
            {"actionId": "2", "type": "SINGLE_CONNECTION"},
        ],
    }


class FakeClient:
    """Simula a API. on_get e on_put permitem criar falhas."""

    def __init__(self, on_get=None, on_put=None):
        self.flow, self.gets, self.puts = make_flow(), 0, []
        self.on_get, self.on_put = on_get, on_put

    def get(self, _flow_id):
        self.gets += 1
        if self.on_get:
            self.on_get(self)
        return copy.deepcopy(self.flow)

    def put(self, _flow_id, body):
        self.puts.append(copy.deepcopy(body))
        self.flow = {**copy.deepcopy(body), "revisionId": "8", "createdAt": "a", "updatedAt": "c"}
        if self.on_put:
            self.on_put(self)
        return self.flow


class SafeUpdateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.backups = Path(temp.name) / "backups"
        self.messages = []

    def execute(self, client, plan=PLAN, apply=True, flow_id="123"):
        return run(client, flow_id, plan, apply, self.backups, self.messages.append)

    def assert_blocked(self, client, text, **kwargs):
        with self.assertRaisesRegex(SafeUpdateError, text):
            self.execute(client, **kwargs)
        self.assertEqual(client.puts, [])

    def test_dry_run_shows_diff_and_writes_nothing(self):
        client = FakeClient()
        self.assertEqual(self.execute(client, apply=False), {"applied": False})
        self.assertIn("-const LIMIT = 10;\n+const LIMIT = 20;", self.messages[0])
        self.assertEqual(client.puts, [])
        self.assertFalse(self.backups.exists())

    def test_apply_backs_up_updates_and_verifies(self):
        client = FakeClient()
        result = self.execute(client)
        self.assertEqual(result["revision"], "8")
        self.assertEqual(json.loads(result["backup"].read_text(encoding="utf-8")), make_flow())
        self.assertEqual(stat.S_IMODE(result["backup"].stat().st_mode), 0o600)
        body = client.puts[0]
        self.assertEqual(body["revisionId"], "7")
        self.assertIs(body["isEnabled"], False)
        self.assertNotIn("createdAt", body)
        self.assertNotIn("updatedAt", body)

    def test_blocks_wrong_target_or_invalid_plan(self):
        self.assert_blocked(FakeClient(), "nome", plan={**PLAN, "expected_name": "Outro"})
        self.assert_blocked(FakeClient(), "revisão", plan={**PLAN, "expected_revision": "6"})
        self.assert_blocked(FakeClient(), "pelo menos uma", plan={**PLAN, "changes": []})
        self.assert_blocked(FakeClient(), "objeto JSON", plan=[])
        self.assert_blocked(FakeClient(), "apenas números", flow_id="123/../4")

    def test_old_text_must_appear_once_in_a_custom_code(self):
        for old, text in (("inexistente", "0 vezes"), ("LIMIT", "2 vezes")):
            with self.assertRaisesRegex(SafeUpdateError, text):
                apply_changes(make_flow(), [{"action_id": "1", "old": old, "new": "x"}])
        for action_id in ("2", "99"):
            with self.assertRaisesRegex(SafeUpdateError, "único Custom Code"):
                apply_changes(make_flow(), [{"action_id": action_id, "old": "a", "new": "b"}])

    def test_blocks_when_flow_changes_before_the_update(self):
        def change(client):
            if client.gets == 2:
                client.flow["revisionId"] = "8"
        self.assert_blocked(FakeClient(on_get=change), "mudou durante")

    def test_reports_unexpected_result_with_backup_path(self):
        client = FakeClient(on_put=lambda c: c.flow.update(isEnabled=True))
        with self.assertRaisesRegex(SafeUpdateError, "diferente do esperado.*Backup"):
            self.execute(client)

    def test_reports_uncertain_update_without_retrying(self):
        def fail(_client):
            raise SafeUpdateError("PUT falhou")
        client = FakeClient(on_put=fail)
        with self.assertRaisesRegex(SafeUpdateError, "Resultado incerto.*Backup"):
            self.execute(client)
        self.assertEqual(len(client.puts), 1)

    def test_http_client_builds_request_and_hides_error_body(self):
        seen = []

        def ok(request, timeout):
            seen.append((request.get_method(), request.full_url, timeout))
            return io.BytesIO(b'{"id": "123"}')

        self.assertEqual(HubSpotClient("fake", ok).get("123"), {"id": "123"})
        self.assertEqual(seen, [("GET", "https://api.hubapi.com/automation/v4/flows/123", 30)])

        def denied(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 403, "x", {}, io.BytesIO(b"dado privado"))

        with self.assertRaises(SafeUpdateError) as caught:
            HubSpotClient("fake", denied).get("123")
        self.assertEqual(str(caught.exception), "GET retornou HTTP 403")


if __name__ == "__main__":
    unittest.main()
