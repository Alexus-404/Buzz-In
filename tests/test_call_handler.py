import importlib
import json
import logging
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from xml.etree import ElementTree

from flask import Flask

from tests.fake_database import FakeDatabase


# Production initializes references at import time. Replace only the database
# boundary; Flask and Twilio's TwiML serializer remain real.
with patch("firebase_admin.db.reference"):
    call_handler = importlib.import_module("server.callHandler")


class CallHandlerTests(unittest.TestCase):
    def setUp(self):
        self.number = "14165550123"
        self.call_sid = "CA" + "1" * 32
        self.database = FakeDatabase({
            "permittedNumbers": {self.number: "resident"},
            "users": {"resident": {
                "Properties": {self.number: {"dtmf": 9, "is_ignore": False}},
                "CheckIns": {"visit": {
                    "name": "Guest Private Name",
                    "property": self.number,
                    "time": round(datetime.now(timezone.utc).timestamp() * 1000),
                }},
                "HistoricCallCount": 0,
            }},
        })
        self.user = self.database.data["users"]["resident"]
        self.addCleanup(patch.stopall)
        # assertLogs captures the diagnostic cases; keep other tests quiet.
        patch.object(logging.getLogger("buzz_in.calls"), "handlers", [logging.NullHandler()]).start()
        patch.object(call_handler.db, "reference", self.database.reference).start()
        patch.object(call_handler, "permittedNumbersRef",
                     self.database.reference("/permittedNumbers")).start()
        self.app = Flask(__name__)
        self.app.testing = True
        self.app.add_url_rule("/call", view_func=call_handler.inbound_call, methods=["POST"])
        self.client = self.app.test_client()

    def call(self, **overrides):
        data = {"From": "+" + self.number, "To": "+14165550456",
                "CallSid": self.call_sid, "CallStatus": "ringing"}
        data.update(overrides)
        return self.client.post("/call", data=data)

    def test_numeric_zero_is_emitted_as_a_door_tone(self):
        self.user["Properties"][self.number]["dtmf"] = 0
        response = self.call()
        tones = ElementTree.fromstring(response.data).findall("Play")
        self.assertEqual([tone.get("digits") for tone in tones], ["0"])

    def test_authorized_call_keeps_speech_and_records_authorization(self):
        response = self.call()
        verbs = ElementTree.fromstring(response.data)
        self.assertEqual([verb.tag for verb in verbs], ["Say", "Say", "Play"])
        self.assertEqual(verbs[-1].get("digits"), "9")
        self.assertEqual(self.user["HistoricCallCount"], 1)
        self.assertTrue(next(iter(self.user["CallLog"].values()))["success"])

    def test_missing_check_in_does_not_emit_a_door_tone(self):
        self.user["CheckIns"] = {}
        response = self.call()
        self.assertIsNone(ElementTree.fromstring(response.data).find("Play"))
        self.assertFalse(next(iter(self.user["CallLog"].values()))["success"])

    def test_ignore_mode_still_emits_a_door_tone(self):
        self.user["CheckIns"] = {}
        self.user["Properties"][self.number]["is_ignore"] = True
        response = self.call()
        self.assertEqual(ElementTree.fromstring(response.data).find("Play").get("digits"), "9")

    def test_property_delay_runs_after_speech_before_single_tone(self):
        self.user["Properties"][self.number]["dtmf_delay_seconds"] = 2
        verbs = ElementTree.fromstring(self.call().data)
        self.assertEqual([verb.tag for verb in verbs], ["Say", "Say", "Pause", "Play"])
        self.assertEqual(verbs[-2].get("length"), "2")
        self.assertEqual(verbs[-1].get("digits"), "9")

    def test_property_repeat_count_spaces_three_presses_one_second_apart(self):
        self.user["Properties"][self.number].update({
            "dtmf_delay_seconds": 2, "dtmf_repeat_count": 3,
        })
        verbs = ElementTree.fromstring(self.call().data)
        self.assertEqual([(verb.tag, dict(verb.attrib)) for verb in list(verbs)[2:]], [
            ("Pause", {"length": "2"}), ("Play", {"digits": "9"}),
            ("Pause", {"length": "1"}), ("Play", {"digits": "9"}),
            ("Pause", {"length": "1"}), ("Play", {"digits": "9"}),
        ])

    def test_repeat_without_initial_delay_works_in_override_mode_with_zero(self):
        self.user["CheckIns"] = {}
        self.user["Properties"][self.number].update({
            "is_ignore": True, "dtmf": 0, "dtmf_repeat_count": 2,
        })
        verbs = ElementTree.fromstring(self.call().data)
        self.assertEqual([verb.tag for verb in verbs], ["Say", "Play", "Pause", "Play"])
        self.assertEqual([verb.get("digits") for verb in verbs.findall("Play")], ["0", "0"])

    def test_timing_configuration_never_grants_an_unauthorized_call(self):
        self.user["CheckIns"] = {}
        self.user["Properties"][self.number].update({
            "dtmf_delay_seconds": 2, "dtmf_repeat_count": 3,
        })
        for caller in ("+" + self.number, "+14165550999"):
            with self.subTest(caller=caller):
                verbs = ElementTree.fromstring(self.call(From=caller).data)
                self.assertIsNone(verbs.find("Play"))
                self.assertIsNone(verbs.find("Pause"))

    def test_invalid_timing_settings_fall_back_to_one_immediate_press(self):
        for delay, count in ((-1, 0), (6, 4), (True, True), (2.5, 1.5),
                             ("2", "3"), (None, None), ({}, [])):
            with self.subTest(delay=delay, count=count):
                self.user["Properties"][self.number].update({
                    "dtmf_delay_seconds": delay, "dtmf_repeat_count": count,
                })
                verbs = ElementTree.fromstring(self.call().data)
                self.assertEqual([verb.tag for verb in verbs], ["Say", "Say", "Play"])

    def test_timing_settings_do_not_apply_to_another_property(self):
        self.user["Properties"]["14165550999"] = {
            "dtmf": 9, "dtmf_delay_seconds": 2, "dtmf_repeat_count": 3,
        }
        verbs = ElementTree.fromstring(self.call().data)
        self.assertEqual([verb.tag for verb in verbs], ["Say", "Say", "Play"])

    def test_diagnostics_correlate_each_database_operation_without_secrets(self):
        self.user["Properties"][self.number]["dtmf"] = "w987654#"
        with self.assertLogs("buzz_in.calls", level="INFO") as captured:
            response = self.call()
        self.assertEqual(response.status_code, 200)
        events = [json.loads(record.getMessage()) for record in captured.records]
        self.assertTrue(all(event["call_sid"] == self.call_sid for event in events))
        self.assertEqual(events[0]["event"], "call_started")
        self.assertEqual(events[-1]["event"], "call_response_ready")
        self.assertGreaterEqual(events[-1]["elapsed_ms"], 0)
        operations = [event for event in events if event["event"] == "firebase_completed"]
        self.assertEqual({event["operation"] for event in operations}, {
            "permitted_numbers_read", "check_ins_read", "ignore_read",
            "properties_read", "call_log_write", "call_counter_transaction",
        })
        self.assertTrue(all(event["duration_ms"] >= 0 for event in operations))
        joined = "\n".join(captured.output)
        self.assertNotIn(self.number, joined)
        self.assertNotIn("Guest Private Name", joined)
        self.assertNotIn("987654", joined)

    def test_database_failure_is_correlated_without_claiming_a_response(self):
        self.database.fail_on = "users/resident/HistoricCallCount"
        with self.assertLogs("buzz_in.calls", level="INFO") as captured:
            with self.assertRaises(TimeoutError):
                self.call()
        events = [json.loads(record.getMessage()) for record in captured.records]
        failure = next(event for event in events if event["event"] == "firebase_failed")
        self.assertEqual(failure["operation"], "call_counter_transaction")
        self.assertEqual(failure["call_sid"], self.call_sid)
        self.assertEqual(events[-1]["event"], "call_failed")
        self.assertNotIn("call_response_ready", [event["event"] for event in events])

    def test_missing_digits_are_visible_in_diagnostics(self):
        self.user["Properties"][self.number].pop("dtmf")
        with self.assertLogs("buzz_in.calls", level="INFO") as captured:
            response = self.call()
        self.assertIsNone(ElementTree.fromstring(response.data).find("Play"))
        events = [json.loads(record.getMessage()) for record in captured.records]
        self.assertIn("dtmf_missing", [event["event"] for event in events])

    def test_empty_or_false_configuration_does_not_become_a_door_tone(self):
        for digits in (None, "", False):
            with self.subTest(digits=digits):
                self.user["Properties"][self.number]["dtmf"] = digits
                response = self.call()
                self.assertIsNone(ElementTree.fromstring(response.data).find("Play"))

    def test_missing_caller_has_a_correlated_http_error(self):
        with self.assertLogs("buzz_in.calls", level="INFO") as captured:
            response = self.call(From="")
        self.assertEqual(response.status_code, 400)
        final = json.loads(captured.records[-1].getMessage())
        self.assertEqual(final["http_status"], 400)


if __name__ == "__main__":
    unittest.main()
