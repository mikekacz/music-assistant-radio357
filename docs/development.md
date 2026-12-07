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
