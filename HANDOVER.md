# Handover

## Pushing from the working copy

A push that fails with `could not read Username for 'https://github.com'` means no
credential was requested, not that one was lost: the vault writes the token file on
demand, so the fix is to request it (`tools vault write-file` for the item "GitHub
token (Instinct agent: sardoon + subflow-engines, 90d)", key password), push with a
one-line credential helper that cats that path, and delete the copy immediately after
the push. The path is
`/home/sandbox/.vault/github-token-instinct-agent-sardoon-subflow-engines-90d-2584de/password`.
A token left on disk between pushes is a token in every archive and every backup of
that sandbox: it exists for the length of one push and no longer, and its value is
never printed, logged or put in a message.

## Writing a measurement step in the Windows workflow

Prefer a driver written to a file over an argument assembled on a command line. Two steps in the
ocr job measured nothing on 2026-12-28 for that reason, and both looked like results:

- `pytest --faulthandler-timeout=300` exits 4 on pytest 8, which removed the option. The step's only
  output was its own elapsed line, `0.3 s`.
- `Start-Process -ArgumentList @('-c', $code, ...)` re-tokenises the argument list, so python
  received `-c import` and raised `SyntaxError: invalid syntax` in 0 s.

The rule that comes out of it: the step prints the bound and the elapsed time it actually spent, and
a step that did not run must not be able to print a duration that reads like one. Writing the driver
with `Set-Content -Value @(...)` and running it in the foreground has no quoting to get wrong.
