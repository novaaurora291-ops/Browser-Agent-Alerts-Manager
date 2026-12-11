"""Low Usage Alert (v1.0.18): the exact prompt the owner pastes into the profile's Hark chat by hand (Copy Prompt).
The Manager only puts it on the Windows clipboard; it never types or sends it anywhere.
Kept as ASCII escapes (\u2022 = the bullet) so the bytes cannot change with the file encoding. Lines are joined with
LF only, no trailing newline; PROMPT_SHA256 is the sha256 of PROMPT.encode("utf-8")."""

PROMPT = (
    "Usage kam bachi hai. Naya kaam shuru na karo.\n"
    "\n"
    "1. Jo step chal raha hai use safe point tak le jao: koi file adhi likhi, command adhi chali, ya change adha commit na rahe.\n"
    "2. Agar bachi usage mein kaam poora karke verify ho sakta hai, to complete karo aur result batao.\n"
    "3. Warna project ka existing handoff note update karo, ya woh na ho to HANDOFF.md banao (kaam ke folder/repo ke root mein; file access na ho to isi chat mein copy-ready do). Ismein yeh likho:\n"
    "   \u2022 Maqsad: task ek do line mein\n"
    "   \u2022 User ki zaroori instructions aur rules, unke apne lafzon mein\n"
    "   \u2022 Kahan kaam ho raha hai: machine, folder, repo, branch, worktree, commit SHA, URLs, accounts (passwords ya keys kabhi nahi)\n"
    "   \u2022 Mukammal kaam: kya hua aur kaise verify hua\n"
    "   \u2022 Files aur outputs: exact paths\n"
    "   \u2022 Uncommitted ya adhoori changes: kya hai aur kis haal mein\n"
    "   \u2022 Pending items: priority ke hisaab se\n"
    "   \u2022 Verification results: PASS / FAIL, kya test nahi hua\n"
    "   \u2022 Risks ya known issues\n"
    "   \u2022 Next agent ka exact pehla step: chalane wali command ya kholne wali file\n"
    "4. Aakhir mein ek line likho: handoff kahan save hua."
)

PROMPT_SHA256 = "20d956f17a7f0bdb54f162e9c823c68cfee8ac80a835a6cf4883e1cb5c4321e5"
