# Hark Browser Manager changelog

Patch version goes up with every tested fix (hark_manager/version.py). The app shows `vX.Y.Z (short SHA)` in the title bar and the sidebar.

- 1.0.7-getnote - (1.0.6 is taken by step1-team-mock-dispatch) Live Multi-View header: after the profile name only the newest saved Get Note reply (`ref 1 | <reply>`), no auto project title or prefix; each profile its own reply; empty when no note; full reply in the hover tooltip. No blank 'Hark Browser Manager' popup: rebuilt lists (Needs-reply panel, Profiles grid/rows, Team Dispatch) hide + deleteLater their widgets instead of setParent(None), so Qt's queued show can no longer turn a detached label into a captioned top-level window. Developer mode: switched on (valid pref MAC) before Cent starts, so Cent 5.3+ keeps the unpacked bridge enabled; Refresh recovers an open profile whose bridge was turned off (toggles Developer mode on that profile's own Extensions page, waits for a fresh heartbeat, restores the previous tab) and shows Bridge missing / Developer mode blocked by policy otherwise. Tests: tests/test_header_note.py, tests/test_no_blank_window.py, tests/stray_popup_real.py, tests/refresh_recovery_test.py.
- 1.0.5-getnote - Get Note: per-tile Get Note + Get Notes… checklist in Live Multi-View send one fixed prompt through the bridge Safe Dispatch (fresh tab verify, busy agent queued, one request per profile, dispatch ID never re-sent); only Hark's reply to that exact message is saved per profile + chat (project_notes.json); Multi-View header shows project · purpose; Closed list gets Last Project + pin (Launch unchanged). Bridge ext 1.0.19 (lastReply).
- 1.0.5 - Add Profile: Auto-fill date beside Birthday, with confirmed dates saved locally per account.
- 1.0.4 - SYNC_FROM_GITHUB.bat (safe sync of this folder's branch, SHA check against GitHub, launch from this folder); version + SHA shown in the app.
- 1.0.3 - 0ce8437 Live Multi-View: closed Cent window drops its pane, grid re-tiles, Open Profiles count updates; empty-grid fix.
- 1.0.2 - 45f3a48 Team Dispatch: Sent status survives restart; confirmed-failed worker retry after fresh Verify tabs.
- 1.0.1 - 238bef8 Team Dispatch: no card for the @planner block; Verify tabs + plan locked during Dispatch; prompt snapshot at the click.
- 1.0.0 - b7f1547 baseline.
