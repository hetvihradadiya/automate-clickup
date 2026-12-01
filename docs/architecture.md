# Architecture

`ClickUpClient` performs read-only GET requests, timeouts, bounded retries, 429 backoff and complete pagination. `Store` owns SQLite snapshots, mappings, transitions, events, pending actions and audit rows. `Orchestrator` consumes complete snapshots or signed webhook transitions and queues actions before tracker side effects. An OS file lock allows one local agent writer. The mock tracker exercises the contract; the desktop adapter only diagnoses until real controls are verified.

Polling records observation time, not actual status entry time. It cannot see every intermediate transition or order simultaneous changes. Multiple entries in one cycle use lexical task ID as a stable fallback and log ambiguity. Webhook history dates provide source time when present. Before execution, queued switches are checked against current eligibility and the latest entry. When the active task exits, the timer stops; older In Progress tasks do not resume by default.

Pending actions and mappings make restart recovery conservative. The tracker is searched by ClickUp ID before creation. A failed or unverified stop blocks the next start. Manual stop or selection enters `MANUAL_OVERRIDE`; `pause` enters `PAUSED`; `resume` allows reconciliation. State values include `IDLE`, `STARTING`, `RUNNING`, `STOPPING`, `PAUSED`, `MANUAL_OVERRIDE`, `PENDING_RECONCILIATION`, and `ERROR`.

The mock has no cross-process persistence; only a verified TechTime adapter can provide real restart reconciliation. No officially supported TechTime API was confirmed. The project does not inspect TechTime traffic, storage or credentials.
