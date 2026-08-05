---
name: irfs
description: Maintains the session-learning record in expertise/irfs/IRFS.json. Use at the end of every session to preserve mistakes, successes, discoveries, and better future approaches.
---

# End-of-Session Learning Record

After completing the user’s prompt, automatically update `expertise/irfs/IRFS.json` before ending the session. Do not wait for the user to say “END SESSION” or provide any additional instruction. Preserve valid JSON and the top-level `subagent_name` field. After saving IRFS, briefly confirm the update and exit.

Include, when applicable, entries for:

- Mistakes you made and how to avoid repeating them.
- Things that went well and why they worked.
- Important discoveries, decisions, or task-specific facts.
- Unresolved problems, uncertainties, or follow-up work.
- Better approaches, commands, or strategies to try next time.

Add new lessons to the `entries` array. Preserve useful existing entries, remove duplicates, and keep the list concise. Do not record secrets, credentials, or irrelevant details. The `subagent_name` must identify the subagent producing the record.
