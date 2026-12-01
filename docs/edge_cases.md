# Edge cases and limits

- Failed or incomplete polls leave snapshots unchanged. Missing tasks do not prove deletion because permission and scope changes can hide them.
- The first poll never starts existing tasks. Recently created tasks with a creation timestamp after the previous poll may start; older newly visible tasks require opt-in.
- Polling cannot identify actors or every intermediate transition. Strict actor matching is rejected for polling configuration.
- Only tasks assigned solely to the employee are eligible by default. Multiple assignees require explicit opt-in.
- Failed or unverified stops block new starts. Pending switches are checked against fresh eligibility and latest transition.
- Rename does not switch timers. Mapping stores the new title; TechTime rename requires verified UI support.
- Duplicate or ambiguous tracker rows require human resolution. After a crash, search by canonical ClickUp ID before creation.
- Manual stop or switch enters manual override. Breaks use pause.
- Live TechTime controls are unavailable because no process, accessibility tree or approved interface was available. Timer progress, title-and-URL parsing, disabled controls, auto-stop behavior, lock state and scaling remain unverified.
- Production webhook mode needs an approved central HTTPS receiver, authenticated agent delivery, secret rotation and recovery operations.
