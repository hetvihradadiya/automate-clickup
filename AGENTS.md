# Project guidance

This repository implements a local Python ClickUp to TechTime RPA agent. ClickUp is read-only. The TechTime desktop controls are unverified and must fail closed until observed in an authorized test account.

Use the installed [ECC Codex plugin](https://github.com/affaan-m/ECC) where its planning, implementation, review, and verification guidance is relevant. Keep project decisions and commands documented here or in the README as they become concrete.

For future changes:

- Inspect the existing code and requirements before choosing an implementation.
- Plan meaningful work, implement it, review the result, and run checks appropriate to the change.
- Keep credentials out of Git; use environment variables and provide a safe example file if configuration is needed.
- Record setup and usage instructions for any new dependencies or external services.
