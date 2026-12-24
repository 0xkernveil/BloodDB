# Reporting a vulnerability

Please report suspected vulnerabilities privately through [GitHub Security Advisories for 0xkernveil/BloodDB](https://github.com/0xkernveil/BloodDB/security/advisories/new). If the form is unavailable, open a public issue asking **only** for a private security contact. Wait for a private channel before sharing details. See [GitHub's reporting guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately).

Include the affected version or commit, operating system, architecture, interface, impact and minimal steps using synthetic data. Remove credentials, private paths and identifying information. Never attach a real database, archive or backup. Please coordinate disclosure with the maintainer.

## What BloodDB protects

BloodDB v0.6.0-dev is experimental. It checks input, record integrity and publication state. Report unexpected data loss, acceptance of invalid committed data, memory safety failures or unintended filesystem access.

- Local databases, saved browser images, vectors and backups contain **plaintext**. Keep them in trusted directories. Never store credentials. Deletion retains history.
- Checksums detect accidental damage. They cannot authenticate a file. Only pass trusted paths and commands to native bindings.
- Cooperative locking allows one writer at a time. Physical power loss has not been tested. Keep independent backups.

See the [security model](docs/security-model.md) for the threat boundaries and resource limits, and [durability](docs/durability.md) for failure handling.
