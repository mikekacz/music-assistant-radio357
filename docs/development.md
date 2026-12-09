# Development notes

## ruff formatter corrupts multi-exception `except` tuples

`ruff format` (at least 0.16.5 through 0.17.6) rewrites a parenthesised multi-exception
clause to the Python-2 form, producing code that does not parse:

```python
# written
except (ValueError, TypeError):
    ...

# what ruff format produces  (SyntaxError on Python 3)
except ValueError, TypeError:
    ...
```

This is a formatter bug (it emits invalid Python). It only fires on multi-exception
tuples **without** an `as` clause, and it is silent — `ruff format --check` reports the
line as "would be reformatted" rather than flagging the result as broken.

Workaround used in this repo: a `# fmt: skip` marker on the `except` line (with an
explaining comment on the line above), which stops the formatter from touching that line.
There are two such sites: `radio357/api.py` (`jwt_expiry`) and
`radio357/helpers.py` (`parse_published`).

Do not remove those markers or let a future ruff version "helpfully" strip them until the
formatter is confirmed fixed; a `ruff format` run that drops them will silently corrupt the
repo. Re-test with:

```sh
printf 'def f():\n    try:\n        pass\n    except (ValueError, TypeError):\n        pass\n' > /tmp/x.py
uv run ruff format /tmp/x.py && python3 -c "import ast; ast.parse(open('/tmp/x.py').read())"
```

If the marker is ever removed by a future ruff and the formatter still misbehaves, the code
will fail `ast.parse`, `mypy` and `pytest` at once — the failures are loud.

## Verifying against a real server

Tests import `music_assistant_models`, so they run inside the server image rather than a
plain venv:

```sh
docker run --rm -v "$PWD":/src -w /src --entrypoint sh ghcr.io/music-assistant/server:nightly -c \
  '/app/venv/bin/uv pip install --python /app/venv/bin/python -q pytest==9.1.1 pytest-timeout==2.4.0 mypy==2.3.0 \
   && PYTHONPATH=/src /app/venv/bin/python -m pytest -q && /app/venv/bin/python -m mypy'
```

`scripts/run.sh` starts a dev server that loads this folder, for manual testing.

## Probing the live API

`scripts/r357.py` is the stdlib-only, read-only client that mapped the API in
`docs/research-notes.md`. It logs in with your own account, keeps the refresh
token in a private state file and never stores the password:

```sh
python3 scripts/r357.py login          # read credentials, save tokens, print account state
python3 scripts/r357.py account        # refresh if needed, GET /account
python3 scripts/r357.py likes          # the nine liked programmes with episode counts
python3 scripts/r357.py catalog --access patron --limit 20
python3 scripts/r357.py probe          # status of the known endpoints
python3 scripts/r357.py url 636354     # resolve a gated episode without downloading it
python3 scripts/r357.py cookie-jar /tmp/r357-cookies.txt   # Netscape jar for curl/yt-dlp
python3 scripts/r357.py logout         # delete the local session
```

Credentials come from `~/.config/radio357/credentials` (mode `600`, template in
`scripts/credentials.example`) or from `R357_EMAIL` / `R357_PASSWORD`. Session
state lives in `~/.local/state/radio357/session.json` (mode `600`) and holds only
the tokens; output redacts the e-mail and never prints a token.

Run it after any Radio 357 redesign — it is the fastest way to see which of the
endpoints in `docs/api-and-fragility.md` still answer. Tests for the local logic
(parsing, token expiry, redaction, file modes) are in `tests/test_r357.py`.

If Cloudflare challenges the login, do not retry: sign in through the browser at
`https://konto.radio357.pl/logowanie`, copy the `token` and `refresh_token`
cookies for `.radio357.pl`, and seed the session without sending the password:

```sh
python3 scripts/r357.py seed --access-token-file F --refresh-token-file F2
```

### Ground rules

- Only an account you own. No credential sharing, no scraping other users' data.
- Personal, read-only exploration; do not republish catalogue content or use this
  to bypass the paywall for anyone else.
- Keep the request rate low (the client sleeps between probe calls) and check
  Radio 357's terms before automating anything beyond a handful of requests.
- The password never goes into this repository, a shell history or a chat message.
