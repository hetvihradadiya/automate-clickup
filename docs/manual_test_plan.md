# Manual acceptance checklist

Use company authorization and a non-payroll test TechTime account. Do not capture unrelated screen content.

- [ ] Confirm TechTime 0.1.26 process, window, framework, accessibility tree, account and login state.
- [ ] Identify task input, search, rows, start/stop controls and recording indicator with AT-SPI. Check scaling and displays.
- [ ] Test `TITLE: https://app.clickup.com/t/ID`; verify whether the URL is stored separately. Verify plus versus play behavior and disabled input while recording.
- [ ] Start a second test task; observe whether TechTime stops the first automatically. Verify timer progress with two read-only observations.
- [ ] Start A, B, C from ClickUp; verify only C records and editing A does not switch.
- [ ] Complete C; verify stop without fallback. Re-enter A; verify row reuse.
- [ ] Manually stop and switch; verify override until explicit resume.
- [ ] Disconnect network, close TechTime, restart the agent; verify no duplicate tasks or time entries.
- [ ] Measure polling latency over repeated transitions and record min/median/max. Test webhook ordering and retry with the company receiver.
