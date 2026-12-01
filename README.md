# automate-clickup

This repository is the starting point for the ClickUp automation project. The application requirements and implementation will be added after the task is defined.

## Development setup

1. Clone this repository.
2. Install [ECC](https://github.com/affaan-m/ECC) for Codex using its native plugin:

   ```sh
   codex plugin marketplace add affaan-m/ECC
   codex plugin add ecc@ecc
   ```

3. Open this repository in Codex. The project guidance is in `AGENTS.md`.

ECC is installed in each developer's Codex environment; its files are not copied into this repository. Add language dependencies and run commands when the ClickUp automation requirements are known.

## Credentials

Keep ClickUp tokens and other secrets in local environment variables. Do not commit `.env` files or credentials.
