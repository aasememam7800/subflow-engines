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
