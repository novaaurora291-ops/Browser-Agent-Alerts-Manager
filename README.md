# Hark Browser Manager

Windows desktop app (Python + PySide6) that manages **Cent Browser** profiles (each with its own `--user-data-dir`) and alerts you when a Hark agent is waiting for your reply. Google Chrome, Edge and Brave are never scanned, matched, launched or touched: a window counts only when its process is the configured Cent `chrome.exe` (full path) running one of the managed profiles' data folders.

## Features
- **Profiles**: every managed Cent profile with name, live preview and status (Needs reply / Working / Idle / Closed). Add Profile, Search, Status filter, Grid/List, Launch, Focus Window (brings that profile's existing window forward).
- **Alerts**: a small bridge extension (in `extension/`) watches hark.com tabs, including background tabs. Each new Hark question gives one desktop notification and one Telegram message with the profile name and the exact question. Open Task opens the right Hark conversation in the right profile. An alert turns Resolved once you reply in Hark. Alerts are keyed by the Hark message id, so restarts never repeat them.
- **Settings**: preview refresh, start with Windows, minimize to tray, notifications, Telegram bot token (stored in Windows Credential Manager, never in files or logs) and Chat ID, optional proxy for Telegram only (Proxy type Auto / HTTP/HTTPS / SOCKS5; accepts `IP:PORT:USERNAME:PASSWORD`, `user:pass@host:port` or `socks5://` / `http://` URLs; kept in Credential Manager and masked in logs), Send test alert (runs getMe, then a test message).
- **Get Note** (Live Multi-View): each tile's Get Note button (or Get Notesâ€¦ beside Tile All, with a checklist of open profiles) asks that profile's active Hark chat, through the bridge's Safe Dispatch: "Is project ka maqsad kya hai? English mein 9 ya 10 words ki ek line mein jawab do." The tab is re-verified right before sending (same profile, same chat, composer empty, agent idle; a busy agent keeps the request queued). Only Hark's reply to that exact message is saved, per profile + chat, in `%APPDATA%\HarkBrowserManager\project_notes.json`. The tile header shows only the newest saved Get Note reply after the profile name (`ref 1 | <reply>`, nothing when no note is saved, full reply on hover); Closed > Last Project keeps it after the browser closes or the Manager restarts, with a pin to keep a profile on top.
- **Last Used** (Profiles > Closed, in place of the old Browser column): when a profile's browser closes, the close time is saved under its profile ID in `project_notes.json` and shown in Windows local time as `4:42 PM Â· 10 Dec`, live (no Refresh) and after a restart. A profile that closed while the Manager was not running gets the bridge's last report time from that run (the tooltip says so); a profile never seen closing shows `â€”`. The Closed list is sorted pinned first, then newest Last Used.
- **Shared Repo Team** (Settings > Shared Repo Team, or Team Dispatch > Edit team): one local git repo, one base commit, a Planner (ChatGPT) profile and worker profiles, each with an `@alias` and its exact `https://hark.com/project/<id>` URL. Saving creates (or reuses) one git worktree + branch per worker (`agent-<alias>`, from the same base SHA; git runs with argument lists, no shell). The Profiles grid links the team's cards with lime lines to a `Repo: <name> (N Linked â€¢ Worktrees Ready)` badge. Multi-View never switches the Planner's tab.
- **Team Plan & Safe Dispatch** (right panel drawer): paste the ChatGPT plan; `@alias` blocks are parsed (unknown, duplicate and empty blocks are flagged) and every worker card shows its project, branch, worktree and the full final prompt (worktree path, branch and base SHA come first). Dispatch re-verifies right then: worktree (repo, path, branch, clean, not busy) and the exact active project tab of that authenticated profile with a ready, empty composer. Only verified workers get the prompt; "Sent" shows only when the new user message appears in the page, otherwise "Unconfirmed" (never re-sent). Each send has an expiring dispatch ID and is refused if repeated.

Telegram calls use a small built-in HTTPS client that splits the TLS ClientHello, which gets through networks that reset connections to api.telegram.org.

- **Live Usage Monitor** (Settings): ON checks every open signed-in profile's Hark usage right away and then every 60 s; OFF still checks on Refresh. Shown as `Daily x% â€¢ Monthly y% left` on the profile card and `D x% â€¢ M y% left` in the Multi-View header (click: both reset times + Last checked); `Usage â€”` when there is no reading. Only the numbers and reset times are stored.
- **Referral link** (Add Profile, optional): `hark.com/r/CODE` starts the signup from that invite in the new profile; after sign-in, 'Hi' is sent once in Hark Chat and the row shows `PASS Â· Setup mukammal` only when it is confirmed (Retry on failure, never a second 'Hi').

## Run from source
```
pip install -r requirements.txt
python run.py
```
## Build the EXE
```
pip install pyinstaller
build.bat
```
Output: `dist\HarkBrowserManager.exe` (green grid icon, extension bundled inside). Put the EXE in the tool folder next to `BrowserProfiles`; on another PC only the EXE plus Cent Browser are needed.

## Bridge extension
Profiles page > profile menu > Install bridge (loads the profile's own copy of `extension/` unpacked through chrome://extensions, Developer mode). It only talks to `127.0.0.1:47823`. No cookies are read. Every request carries the profile's managed ID and its own secret token (generated by the Manager, kept in Windows Credential Manager and in that profile's `_hbm_bridge/tag.json`); anything else is refused. Running bridges reload themselves when their files differ from the Manager's (extension version `1.0.19`, equal to `core.EXT_VERSION`). Cent 5.3+ disables unpacked extensions unless Developer mode is on: the Manager switches it on before launching a profile, and Profiles > Refresh recovers an open profile whose bridge was turned off (or shows Bridge missing / Developer mode blocked by policy).

## Refresh: Developer mode recovery

If a profile's Hark Bridge is off because Cent's Developer mode is OFF, the Refresh button turns it ON for that profile only: it uses an Extensions tab you already have open (left open), or opens chrome://extensions/ in a temporary window and closes it afterwards. Your Hark tabs and sessions stay as they are. If the toggle is locked by policy or the bridge does not report in time, the exact reason shows on that profile and the button goes back to Refresh.
