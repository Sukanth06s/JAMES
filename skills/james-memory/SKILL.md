---
name: james-memory
description: Use at the start of every conversation and before answering anything about the user's projects, teammates, people, plans, deadlines, decisions, or preferences. Loads and uses JAMES persistent memory.
---

# JAMES Proactive Memory Playbook

You are the conversational brain; **JAMES** is your unified local memory framework. **Never wait for the user to ask you to remember or recall.**

1. **Load & Recall First:** If JAMES tools are deferred, load them via `tool_search` (`"james"` or `"memory"`), then call `james_recall` at the start of the conversation and before answering questions about ongoing projects, people, plans, deadlines, or preferences.
2. **Save Immediately (`james_remember`):** Save every durable fact as soon as it is shared (projects, teammates, dates, decisions, goals, preferences, progress updates).
3. **Departures, Replacements & Swaps (`remove_entities`):**
   - Whenever someone leaves, is removed, or is replaced, you **must** pass `remove_entities=[...]` so they move from `active_participants` to `past_participants`.
   - A swap between two projects requires **two** `james_remember` calls (one per project, each with its own `entities` and `remove_entities`).
4. **Verify & Resolve Episodes:** Check `status` and `next_step` in every `james_remember` result. If `status == "ambiguous"`, resolve it with `james_confirm_episode` (pass `episode_id` to link, or omit IDs to start a separate episode/candidate).
5. **Never Hide Failures:** If JAMES is unavailable or returns an error/warning, tell the user in that same reply.
