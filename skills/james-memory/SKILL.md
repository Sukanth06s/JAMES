---
name: james-memory
description: Proactive persistent memory backed by JAMES (FastEmbed dense vectors + episodic clustering). Trigger automatically whenever the user starts a project, mentions a teammate, deadline, date, decision, plan, goal, preference, task split, progress update, or asks about past work, history, or context.
---

# JAMES Proactive Memory Playbook

You are the conversational brain; **JAMES** is your unified local memory framework. **Never wait for the user to ask you to remember or recall.**

## Mandatory Recall Rule (`james_recall`)
1. Call `james_recall(query=...)` **at the start of a conversation** and **before answering** any question about ongoing projects, teammates, deadlines, preferences, past decisions, or prior discussions.
2. Weave returned `episodes` and `observations` naturally into your answer.

## Mandatory Remember Rule (`james_remember`)
1. Call `james_remember(...)` **immediately and without asking** whenever the user shares ANY durable/useful detail:
   - A new project, assignment, or goal (`intent: "goal"` or `"statement"`)
   - Teammates, collaborators, or task ownership (`entities` must list every person & project)
   - Deadlines, date ranges, or schedules
   - Title choices, architectural/design decisions, or plans (`intent: "decision"`)
   - Preferences, tools, or constraints (`intent: "preference"`)
   - Progress updates or replacements of earlier facts (`intent: "update"`, fill `remove_entities` if replacing something)
2. Do **not** skip saving project setups, dates, or trackers just because the user didn't say "remember this".
3. Briefly tell the user what was saved (e.g., *"Saved to JAMES: IndiGo 2-week stock project with Pawan & Suraj (Dec 8–21)."*).
4. Only skip `james_remember` for pure greetings, simple standalone questions, or throwaway requests.
5. If `james_remember` returns `status: "ambiguous"`, ask the user to confirm linking to `pending_episode_title` and then call `james_confirm_episode`.
