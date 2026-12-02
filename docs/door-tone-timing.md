# Per-property door-tone timing

The existing spoken prompts play before the configured door digit. The
new property settings add an optional delay after those prompts and a
bounded number of presses:

- **Wait before dial tone (seconds):** 0–5, default 0.
- **Dial tone presses (1 second apart):** 1–3, default 1.

After deploying both server and webapp, edit the 955 Bay property. Start
with a 2-second wait and 1 press of its configured digit (9), then test a
connected call at the entrance. If needed, test 3 presses separately.
For delay 2 and count 3, the sequence after speech is:

```text
wait 2 seconds → 9 → wait 1 second → 9 → wait 1 second → 9
```

These are separate presses, not one continuously held tone. Twilio executes
the pauses; the Python HTTP request does not sleep. No new authorization
path is introduced. Other properties retain their existing behavior unless
their own settings change. Invalid timing values fall back to delay 0 or
count 1 respectively. Set 0 and 1 to restore the original sequence.

The values are stored on each Firebase property as `dtmf_delay_seconds`
and `dtmf_repeat_count`. No live property has been changed or deployment
performed. This is a configurable timing experiment, not a confirmed fix:
the local tests verify the instructions, not 1VALET's physical response.
It cannot fix a first attempt that never reaches Twilio.

References: [Twilio Pause](https://www.twilio.com/docs/voice/twiml/pause)
and [Twilio Play](https://www.twilio.com/docs/voice/twiml/play).
