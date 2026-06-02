# Project TODO & Status Tracker
> **Legend:** `[ ]` Pending · `[/]` In progress / blocked · `[x]` Complete (all Quality Gates passed)
> **Rule:** The agent reads this file at the start of each session. Only the last `## Active Task` block with `[ ]` or `[/]` items is current work. `[x]` blocks are history — do not modify.

---

## Active Task — [Current task name]
> started: YYYY-MM-DD | due: YYYY-MM-DD | priority: high / medium / low

- [ ] Implement [concrete task description]

### Execution Plan (TDD + Quality Gates)
*The agent completes these items in sequential order:*

- [ ] **Red:** Failing test written — `tdd-master` skill active
- [ ] **Green:** Minimal implementation to pass the test
- [ ] **Refactor:** Clean, decoupled code with SOLID principles applied
- [ ] **Simplify:** DRY, complexity, and readability audit — `simplify` skill
- [ ] **Docs:** README, docstrings, or OpenAPI updated — `documentation-expert` skill

### Active blockers
> (empty — document here if blocked with `[/]` and the pending question to the user)

### UI smoke testing notes
> (manual checklist if the project uses CustomTkinter or another non-headless framework)

---

## Backlog (Upcoming Tasks)
- [ ] Upcoming feature or fix 1...
- [ ] Upcoming feature or fix 2...
- [ ] Technical Debt: [describe what debt to resolve and when]

---

## Completed (History)
> Completed tasks are moved here when all their items are `[x]`. Do not delete.

- [x] Project initial setup (Completed: YYYY-MM-DD)
