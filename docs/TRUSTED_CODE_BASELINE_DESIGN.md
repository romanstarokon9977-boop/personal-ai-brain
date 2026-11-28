# Trusted Code Baseline — Design and Security Decision

## Current state

`integrity_audit.collect_integrity_report()` accepts an explicit mapping of code labels to
SHA-256 digests. With no mapping, it correctly reports
`CODE_BASELINE_NOT_CONFIGURED`. This warning must not be cleared by calculating hashes
from the working tree being checked.

The existing Golden references in `self_inspection.py` are useful historical drift
indicators, but they are not a complete trusted baseline:

- They cover only a subset of inspected files.
- Reference files and expected digests are stored in the same repository.
- Some entries are explicitly marked unverified.
- A party able to replace the repository contents may replace both a reference and
  its expected digest.

Therefore, Golden-reference MATCH is not equivalent to an independently authenticated
release baseline.

## Decision

The target design is a signed, versioned release manifest with an independently
provisioned trust anchor.

1. A release process creates a canonical manifest containing schema version, repository
   identity, release commit SHA, and SHA-256 digests for an explicit allowlist of
   security-relevant tracked files.
2. An offline release key signs the exact canonical manifest bytes (Ed25519 is the
   preferred signature scheme).
3. The verifier obtains the public key from a trust store provisioned separately from
   the repository and manifest. The trusted key fingerprint must be confirmed through
   an independent channel before first use.
4. Verification rejects unknown schema versions, duplicate paths, absolute paths,
   traversal, symlinks, unlisted required files, malformed digests, invalid signatures,
   repository identity mismatch, and release/manifest inconsistencies.
5. Only after signature verification may file digests be compared. A mismatch is
   reported as code drift/tampering; missing trust material remains UNKNOWN or
   WARNING, never silently trusted.
6. Key rotation requires an explicitly authenticated transition. A new key supplied
   only by the repository being checked is not trusted.
7. The audit remains read-only. It does not create, update, or bless manifests or keys.

## Trust-boundary limitations

A verifier running inside the same mutable Python checkout cannot, by itself, prove that
its own verification code has not been modified. A malicious actor who can replace the
verifier can make it lie. The signed manifest protects the authenticity of the expected
release data, but strong protection against a modified verifier additionally requires
an independently trusted execution path (for example, a separately installed verifier
whose digest/key is pinned outside the checkout).

A public key stored beside a manifest on ordinary writable shared storage is not an
independent trust anchor. Storing both in the repository is also insufficient.
Git commit IDs, unsigned tags, GitHub Actions success metadata, and SHA-256 sidecars
are useful integrity/provenance signals but are not substitutes for a signature
validated against an independently trusted key.

## Termux / Android deployment requirements

- Keep private signing material off the phone; the phone receives only the public key.
- Provision and pin the public-key fingerprint through a separate, user-confirmed step.
- Prefer Termux private home for the trust-store file and restrictive permissions;
  do not treat shared Android storage as protected from other apps.
- Missing or unreadable trust-store material must leave
  `CODE_BASELINE_NOT_CONFIGURED` (or a more specific UNKNOWN status) visible.
- Do not automatically enroll the current checkout, current Git HEAD, or downloaded
  manifest as trusted on first run.

## Implementation gates

Before implementing the verifier:

- Define the release manifest schema and canonical serialization.
- Select and pin the public-key fingerprint through an out-of-band process.
- Decide how the verifier itself is independently protected on POCO F6.
- Add tests for valid signatures, tampering, wrong keys, malformed manifests,
  path traversal, symlinks, missing files, key rotation, and read-only behavior.
- Validate cryptographic-library availability and version on the supported Termux
  Python runtime; do not silently fall back to unsigned verification.

Until these gates are satisfied, the current warning is the correct secure result.
