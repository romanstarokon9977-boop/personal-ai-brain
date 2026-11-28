# Safe removal

Personal AI Brain keeps source code, private runtime metadata and user data in
separate locations. Do not delete all of them together.

## Remove or disable the source checkout

1. Stop Brain with Ctrl+C.
2. Ensure no restore transaction is pending.
3. From Termux, inspect the project directory and any local changes.
4. If you want to keep a reversible copy, rename the checkout instead of
   deleting it:

       cd ~
       mv personal_ai_brain personal_ai_brain.disabled

5. To permanently remove only the source checkout after you have verified your
   backups, remove that directory manually.

## Preserve these locations unless you explicitly intend to remove the data

- The canonical memory file under Documents/AI_Brain.
- Encrypted backup files and any staging/restore files you still need.
- Local model files and model configuration.
- The private runtime directory ~/.personal_ai_brain, including audit journals
  and restore rollback material.
- API credentials stored outside the repository.

Do not delete ~/.personal_ai_brain while it contains a pending restore
transaction. Review its contents first. The project does not provide an
automatic destructive uninstaller because it cannot safely infer which files
the operator wants to retain.
