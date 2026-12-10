Atlas API tests (run from this folder)
  export ATLAS_API_KEY="atlas_test_..."        # never commit a key
  python3 rest_tests.py     # REST cases for every endpoint
  python3 ws_tests.py       # WebSocket streaming cases   (needs: pip install websockets requests)
  python3 agent_eval.py     # voice-agent scenarios: Listen -> LLM+tools -> Speak (needs ffmpeg only for rest_tests)
atlas_api_test_report.csv is the full result list from the run on 2026-12-10.
