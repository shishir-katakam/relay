# Verification

This repository contains the 2.2 implementation from the December 15 engineering work. The earlier 2.1 evidence files remain as historical reference.

Run `python -m unittest -v` in a Python 3.12 environment with requirements.lock installed. The GitHub Actions workflow performs a clean dependency installation, backend tests, Chromium and Firefox browser checks, a local benchmark and hardened Docker runtime checks. The workflow's result must be checked after the initial push.

A private-CA HTTPS harness is provided in check_https.py. Set up Caddy on a Linux host and run `python check_https.py`. For the live deployment checklist, use verify_live.py only against a deployment you own or have permission to test.

The December 15 engineering session demonstrated local HTTPS and offline Docker execution with a preloaded dependency base. The full public service, target-host certificate and DNS setup, clean online Docker build, production load and CI run are separate verification steps.

The earlier session exercised synthetic voice input through the web app, microphone diagnostic controls and signed Twilio-style HTTPS callbacks, including an idempotent booking. No physical device or carrier call was verified.

The backend suite was rerun on December 18, 2026 from the prepared repository using the pinned dependencies available from the December 15 build. Result: Ran 33 tests in 2.922s — all passed. See [the log](evidence/backend.txt).
