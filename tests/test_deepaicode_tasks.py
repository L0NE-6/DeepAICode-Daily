import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import deepaicode_daily


class FakeResponse:
    def __init__(self, payload=None, *, status_code=200):
        self.status_code = status_code
        self.payload = payload if payload is not None else {}
        self.text = json.dumps(self.payload, ensure_ascii=False)

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("unexpected GET")
        return self.responses.pop(0)

    def close(self):
        pass


class SessionFactory:
    def __init__(self, groups):
        self.groups = [list(group) for group in groups]
        self.sessions = []

    def __call__(self):
        session = FakeSession(self.groups.pop(0))
        self.sessions.append(session)
        return session


NONCE = "0123456789abcdef0123456789abcdef"


def allowance_payload(*, refresh_at="2026-12-18T04:03:00Z", check_in=None, granted="250"):
    payload = {
        "enabled": True,
        "granted": granted,
        "balance": granted,
        "refresh_at": refresh_at,
        "lane_version": 4,
    }
    if check_in is not None:
        payload["check_in"] = check_in
    return payload


def account(key="8a88d188-0000-4000-8000-000000000001"):
    return deepaicode_daily.load_accounts({"DEEPAI_API_KEY": key})[0]


class DeepAICodeCheckinHandshakeTests(unittest.TestCase):
    def test_parse_check_in_validates_nonce_and_seconds(self):
        self.assertEqual(
            {"nonce": NONCE, "seconds": 600},
            deepaicode_daily.parse_check_in({"nonce": NONCE, "seconds": 600}),
        )
        self.assertIsNone(deepaicode_daily.parse_check_in(None))
        self.assertIsNone(deepaicode_daily.parse_check_in({"nonce": "short", "seconds": 600}))
        self.assertIsNone(deepaicode_daily.parse_check_in({"nonce": "g" * 32, "seconds": 600}))
        self.assertIsNone(deepaicode_daily.parse_check_in({"nonce": NONCE, "seconds": 0}))

    def test_theos_headers_add_beacon_and_optional_nonce(self):
        headers = deepaicode_daily.theos_headers(
            account(), lane="4", machine_fp="fp", instance_id="inst")
        self.assertNotIn(deepaicode_daily.CHECKIN_HEADER, headers)
        self.assertRegex(headers[deepaicode_daily.BEACON_HEADER], r"^v=0\.3\.61;up=\d+;pi=0$")
        headers2 = deepaicode_daily.theos_headers(
            account(), lane="4", machine_fp="fp", instance_id="inst", check_in_nonce=NONCE)
        self.assertEqual(NONCE, headers2[deepaicode_daily.CHECKIN_HEADER])

    def test_challenge_is_acked_on_second_theos_request(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"
            factory = SessionFactory([[
                FakeResponse(allowance_payload(
                    check_in={"nonce": NONCE, "seconds": 600},
                    refresh_at="2026-12-18T04:03:00Z",
                )),
                FakeResponse(allowance_payload(refresh_at="2026-12-19T04:03:00Z")),
            ]])
            result = deepaicode_daily.check_account(
                account(),
                base_url="https://example.test",
                lane="4",
                machine_fp="machine-fp",
                instance_id="instance-id",
                state_path=state,
                session_factory=factory,
            )
            session = factory.sessions[0]
            self.assertEqual(2, len(session.calls))
            first_headers = session.calls[0][1]["headers"]
            second_headers = session.calls[1][1]["headers"]
            self.assertNotIn(deepaicode_daily.CHECKIN_HEADER, first_headers)
            self.assertEqual(NONCE, second_headers[deepaicode_daily.CHECKIN_HEADER])
            self.assertRegex(
                second_headers[deepaicode_daily.BEACON_HEADER],
                r"^v=0\.3\.61;up=\d+;pi=0$",
            )

        self.assertTrue(result["ok"])
        self.assertTrue(result["checkin_acked"])
        self.assertEqual(600, result["checkin_seconds"])
        self.assertIn("签到握手已回传", result["message"])
        self.assertEqual("2026-12-19T04:03:00Z", result["refresh_at"])

    def test_invalid_challenge_does_not_issue_second_request(self):
        with tempfile.TemporaryDirectory() as directory:
            factory = SessionFactory([[
                FakeResponse(allowance_payload(check_in={"nonce": "bad", "seconds": 600})),
            ]])
            result = deepaicode_daily.check_account(
                account(),
                base_url="https://example.test",
                lane="4",
                machine_fp="machine-fp",
                instance_id="instance-id",
                state_path=Path(directory) / "state.json",
                session_factory=factory,
            )
            self.assertEqual(1, len(factory.sessions[0].calls))
        self.assertTrue(result["ok"])
        self.assertFalse(result["checkin_acked"])
        self.assertNotIn("签到握手已回传", result["message"])

    def test_ack_refused_is_ineligible(self):
        with tempfile.TemporaryDirectory() as directory:
            factory = SessionFactory([[
                FakeResponse(allowance_payload(check_in={"nonce": NONCE, "seconds": 600})),
                FakeResponse({"error": {"type": "check_in_refused", "code": "check_in_refused"}}, status_code=403),
            ]])
            result = deepaicode_daily.check_account(
                account(),
                base_url="https://example.test",
                lane="4",
                machine_fp="machine-fp",
                instance_id="instance-id",
                state_path=Path(directory) / "state.json",
                session_factory=factory,
            )
        self.assertEqual("INELIGIBLE", result["result"])
        self.assertFalse(result["ok"])

    def test_default_lane_and_app_version_match_desktop(self):
        # 桌面端 0.3.61 仍走计费车道 10；默认值必须与插件 / 桌面端一致
        self.assertEqual("10", deepaicode_daily.DEFAULT_LANE)
        self.assertEqual("0.3.61", deepaicode_daily.APP_VERSION)
        self.assertEqual("10", deepaicode_daily.resolve_lane({}))
        self.assertEqual("4", deepaicode_daily.resolve_lane({"DEEPAI_LANE_VERSION": "4"}))

    def test_vpn_blocked_401_is_not_auth_expired(self):
        with tempfile.TemporaryDirectory() as directory:
            factory = SessionFactory([[
                FakeResponse(
                    {
                        "error": {
                            "message": "DeepAI is not available with a VPN. Please use a residential connection.",
                            "type": "not_available",
                            "code": "not_available",
                        }
                    },
                    status_code=401,
                ),
            ]])
            result = deepaicode_daily.check_account(
                account(),
                base_url="https://example.test",
                lane="10",
                machine_fp="machine-fp",
                instance_id="instance-id",
                state_path=Path(directory) / "state.json",
                session_factory=factory,
            )
        self.assertEqual("VPN_BLOCKED", result["result"])
        self.assertFalse(result["ok"])
        self.assertEqual(401, result["http_status"])
        self.assertIn("VPN", result["message"])

    def test_plain_401_is_still_auth_expired(self):
        with tempfile.TemporaryDirectory() as directory:
            factory = SessionFactory([[
                FakeResponse({"error": {"code": "auth_required", "message": "Sign in to DeepAI to use DeepAI Code."}}, status_code=401),
            ]])
            result = deepaicode_daily.check_account(
                account(),
                base_url="https://example.test",
                lane="10",
                machine_fp="machine-fp",
                instance_id="instance-id",
                state_path=Path(directory) / "state.json",
                session_factory=factory,
            )
        self.assertEqual("AUTH_EXPIRED", result["result"])
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
