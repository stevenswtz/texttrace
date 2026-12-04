# Contributing to TextTrace

Thank you for helping improve TextTrace!

## Privacy & Data Rules
- **Never post private manuscripts, student work, secrets, or API keys** in issues, PRs, or test fixtures.
- Use minimal synthetic or clearly public-domain prose for bug reproductions.

## Local Setup & Tests
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest tests/test_next_engine_core.py tests/test_next_engine_http.py tests/test_workspace_state.py tests/test_writing_coach.py tests/test_upgrade_features.py
```

## Pull Request Guidelines
1. Keep the local-only privacy boundary intact (loopback-only server and LLM endpoints, no default telemetry).
2. Avoid unverified accuracy claims or fabricated authorship probabilities.
3. Add or update unit tests for every behavioral change.
4. Keep PRs focused and describe how you tested your change.
