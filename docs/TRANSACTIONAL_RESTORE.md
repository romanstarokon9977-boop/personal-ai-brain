# Transactional encrypted restore

The encrypted export command remains non-destructive. The separate restore command
requires the operator to type ВОССТАНОВИТЬ and re-enter the backup passphrase.

## Restore guarantees

- The authenticated archive and all included store schemas are validated before a live file is changed.
- Memory and task stores are restored together; module state is restored only when it is present in the archive.
- A private transaction directory stores mode-0600 rollback copies and a bounded journal under ~/.personal_ai_brain/restore_transactions.
- Each target is replaced atomically from a staging file in the target's own directory.
- A failure during the operation triggers rollback. A process interruption is detected at the next Brain startup, before memory or MCP services are loaded.
- Recovery accepts only the configured canonical memory, task and module-state paths. If a target was independently changed, recovery fails closed and preserves the rollback material.
- Successful completion removes the temporary plaintext rollback copies. They remain only if recovery cannot safely finish.

## Important limitations

The three filesystem replacements cannot be made physically atomic as one kernel operation. The journal, per-file atomic replacement, hash checks and rollback provide recoverable all-or-nothing behavior for detected failures. Do not move or edit the private transaction directory manually.

The restore command is deliberately separate from staging decryption. It never runs automatically and never overwrites live stores without the explicit confirmation phrase.


## Android shared-storage warning

If any restore target is under Android shared storage (for example
/storage/emulated/0/Documents), the API requires a second explicit
shared-storage confirmation. The CLI warns that its atomic staging file is
created beside the target and asks the operator to type
ПОДТВЕРЖДАЮ ОБЩЕЕ ХРАНИЛИЩЕ. This warning does not make shared storage private;
other apps with broad storage access or user-granted document access may still
be able to read it.
