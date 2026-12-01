# Troubleshooting

- Missing token or IDs: configure and load `.env`; use `test-clickup` for user and workspace IDs.
- `401` or `403`: verify token and permissions. Tokens are never printed.
- `429`: increase `POLL_INTERVAL_SECONDS` or narrow allowed IDs. The client backs off using rate-limit headers.
- Page cap reached: increase `MAX_TASK_PAGES`; no partial snapshot is applied.
- Another agent owns the database: stop the duplicate process. Only one worker may drive the desktop.
- AT-SPI unavailable: use system Python or recreate the venv with system site packages. This alone does not enable live controls.
- TechTime process absent: start it in the employee's graphical session and rerun `inspect-tracker`.
- `MANUAL_OVERRIDE`: inspect the actual timer and use `resume` only when safe.
- `ERROR` or pending action: inspect actual TechTime state before retrying; do not blindly toggle or create.
