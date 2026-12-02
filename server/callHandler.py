"""
Purpose:
- Verify identity of incoming number and that it is permitted
- Verify that a valid check-in exists within the grace period
- Grant access through the door
- Record call into call log of database for client security

"""

from flask import request
from firebase_admin import db

from datetime import datetime
import pytz

import os

#Dependency Imports
from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse
from server.callDiagnostics import call_event, timed_firebase, trace_inbound_call

# Initialize Twilio client with custom authentication key, hidden with env variables
client = Client(os.getenv('TWILIO_ACCOUNT_SID'), os.getenv('TWILIO_AUTH_TOKEN'))

# Firebase reference for permitted numbers
permittedNumbersRef = db.reference('/permittedNumbers')

# Grace time in seconds (2 hours)
GRACE_TIME = 2 * 3600

# Ensure timezone is UTC -- which is the global standard.
# Simplifies timezone conversions rather than using local timezones
tz = pytz.timezone("UTC")

def get_incoming_number() -> str:
    """
    Extract and normalize the incoming phone number from the request.
    Removes any leading '+' and filters out non-digit characters.
    """
    raw_number = request.form.get("From", "")
    if raw_number.startswith('+'):
        raw_number = raw_number[1:]
    return ''.join(filter(str.isdigit, raw_number))

@trace_inbound_call
def inbound_call():
    """
    Handles an inbound call:
    - Normalizes the caller's number.
    - Checks if the number is permitted.
    - Verifies if a valid check-in exists within the grace period.
    - Opens the door (by playing DTMF tones) if the check-in is valid.
    - Records the call details in the user's call log.
    
    Returns:
        A TwiML (XML) string response.
    """
    # Gets the normalized incoming phone number.
    incoming_number = get_incoming_number()
    if not incoming_number:
        call_event("call_denied", reason="missing_caller")
        return "Error: Incoming number not provided.", 400

    # Retrieves list of permitted numbers in Firebase
    with timed_firebase("permitted_numbers_read"):
        permitted_numbers = permittedNumbersRef.get() or {}

    # Create Twilio VoiceResponse object
    response = VoiceResponse()

    # Rejects call if number is not permitted

    if incoming_number not in permitted_numbers:
        call_event("call_denied", reason="unregistered_caller")
        response.say("You are not a registered property. Rejecting.")
        response.reject(reason="Not permitted.")
        return str(response)

    # Retrieve the user ID associated with incoming number
    user_id = permitted_numbers[incoming_number]

    # Check if user has valid check-in within the grace period
    check_in = get_check_in(user_id, incoming_number)
    is_ignore = get_ignore(user_id, incoming_number)

    if is_ignore:
        call_event("access_authorized", reason="ignore_enabled")
        response.say("Access granted.")
        open_door(user_id, incoming_number, response)
    elif check_in:
        call_event("access_authorized", reason="valid_check_in")
        response.say(f"You are on time, {check_in.get('name', 'user')}.")
        response.say("Access granted.")
        open_door(user_id, incoming_number, response)
    else:
        call_event("call_denied", reason="no_valid_check_in")
        response.say("You are not on time.")
        response.say("Access not granted.")

    # Record call details (if check-in is successful or exists)
    record_call(user_id, incoming_number, success=((check_in is not None) or is_ignore))

    return str(response)


def get_check_in(user_id: str, incoming_number: str):
    """
    Retrieves the user's check-in record that corresponds to the given incoming number.
    
    A check-in is only valid if:
    - The check-in's 'property' field matches the incoming number.
    - The check-in time is within the defined GRACE_TIME window.
    """
    now = datetime.now(tz)
    with timed_firebase("check_ins_read"):
        check_ins = db.reference(f"/users/{user_id}/CheckIns").get() or {}
    call_event("check_ins_loaded", count=len(check_ins))

    for check_in in check_ins.values():
        # Convert timestamp from millis to seconds.
        time_ms = int(check_in.get("time", 0))
        check_in_time = datetime.fromtimestamp(time_ms / 1000.0, tz)
        diff_in_seconds = abs((check_in_time - now).total_seconds())

        # Only return check-in if it is a valid property and matches grace time
        if check_in.get("property") == incoming_number and diff_in_seconds < GRACE_TIME:
            return check_in

    return None

def get_ignore(user_id: str, incoming_number: str):
    with timed_firebase("ignore_read"):
        is_ignore = db.reference(f"/users/{user_id}/Properties/{incoming_number}/is_ignore").get() or False
    return is_ignore


def open_door(user_id: str, incoming_number: str, response: VoiceResponse):
    """
    Opens the door for the user by playing the corresponding DTMF tones.
    """

    #Get dtmf tone for corresponding property
    with timed_firebase("properties_read"):
        properties = db.reference(f"/users/{user_id}/Properties").get() or {}
    property_data = properties.get(incoming_number)

    #If it exists, then play the dtmf and grant access to apartment
    if property_data:
        dtmf_digits = property_data.get("dtmf")
        # The property form stores a number; zero is a valid door tone.
        if dtmf_digits or type(dtmf_digits) is int:
            delay = property_data.get("dtmf_delay_seconds", 0)
            repeats = property_data.get("dtmf_repeat_count", 1)
            # Bound configuration from Firebase as well as the property form.
            if type(delay) is not int or not 0 <= delay <= 5:
                delay = 0
            if type(repeats) is not int or not 1 <= repeats <= 3:
                repeats = 1
            # Twilio performs these pauses after the existing spoken prompt.
            # Never sleep in the HTTP handler: it must return TwiML promptly.
            if delay:
                response.pause(length=delay)
            for attempt in range(repeats):
                if attempt:
                    response.pause(length=1)
                response.play(digits=str(dtmf_digits))
            call_event("dtmf_prepared", digit_count=len(str(dtmf_digits)),
                       delay_seconds=delay, repeat_count=repeats)
            return
    call_event("dtmf_missing", reason="missing_property_or_digits")

def increment_counter(current_value):
    if current_value is None:
        return 1
    return current_value + 1

def record_call(user_id: str, incoming_number: str, success: bool):
    """
    Records the call details in the user's call log in Firebase.
    
    Each log entry is stored under a timestamp key (in milliseconds).
    The record includes the caller's number and whether the call was successful.
    """
    # Current timestamp in milliseconds.    
    timestamp_ms = round(datetime.now(tz).timestamp()) * 1000
    call_log_ref = db.reference(f"/users/{user_id}/CallLog/{timestamp_ms}")
    with timed_firebase("call_log_write"):
        call_log_ref.set({
            "caller": incoming_number,
            "success": success
        })
    historic_call_count_ref = db.reference(f"/users/{user_id}/HistoricCallCount")
    with timed_firebase("call_counter_transaction"):
        historic_call_count_ref.transaction(increment_counter)
