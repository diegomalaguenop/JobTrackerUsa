# Project Lessons & Anti-Patterns
> **Agent Directive:** ALWAYS check this file before writing code to avoid repeating historical mistakes.
> Ordered by date descending — most recent lessons first.

---

## Entry Format

```markdown
## YYYY-MM-DD — [Short bug/issue title]
* **Symptom:** What happened?
* **Root Cause (RCA):** Why did it happen?
* **Resolution/Prevention:** How to avoid it forever?
* **Related Skill:** `systematic-debugging` / `python-expert` / etc.
```

---

## Universal Lessons — Base Stack

> These lessons apply from day one, before any project-specific bug occurs.

---

## Python / asyncio

### Nested asyncio.run() blocks the event loop
* **Symptom:** Async function hangs indefinitely with no clear error.
* **Root Cause:** `asyncio.run()` creates a new event loop; calling it from within an already-running loop blocks it.
* **Resolution/Prevention:** Use `asyncio.to_thread()` to run sync code inside an async context. Never nest `asyncio.run()`.
* **Related Skill:** `systematic-debugging`, `python-performance-optimization`

### asyncio.gather without error handling fails silently
* **Symptom:** One of N tasks fails; the others continue but the error is lost.
* **Root Cause:** `asyncio.gather()` without `return_exceptions=True` can suppress exceptions in concurrent tasks.
* **Resolution/Prevention:** Use `asyncio.gather(*tasks, return_exceptions=True)` and check each result individually.
* **Related Skill:** `python-performance-optimization`

---

## Python / Pydantic

### Deprecated methods in Pydantic v2
* **Symptom:** `DeprecationWarning` or runtime error with `model.dict()` or `model.json()`.
* **Root Cause:** Pydantic v2 deprecated the legacy v1 methods.
* **Resolution/Prevention:** `model.dict()` → `model.model_dump()`. `model.json()` → `model.model_dump_json()`. Check version in requirements.txt before choosing the API.
* **Related Skill:** `python-expert`

---

## Testing / pytest

### Tests touching the real filesystem are fragile
* **Symptom:** Tests pass locally, fail in CI due to different permissions or paths.
* **Root Cause:** Tests creating/reading files at hardcoded or CWD-relative paths.
* **Resolution/Prevention:** Always use pytest's `tmp_path` fixture for I/O. Never touch the real filesystem in tests.
* **Related Skill:** `tdd-master`

### Mocking internal logic invalidates the test
* **Symptom:** Test always passes even when the logic is broken.
* **Root Cause:** A function internal to the module under test is mocked instead of the external boundary.
* **Resolution/Prevention:** Mock only external boundaries (APIs, DB, filesystem, LLM clients). The logic of the module under test must execute for real.
* **Related Skill:** `tdd-master`

---

## CustomTkinter (if applicable)

### Widgets are not thread-safe
* **Symptom:** App freezes or raises RuntimeError when updating UI from a secondary thread.
* **Root Cause:** CustomTkinter (and Tkinter) do not allow UI operations outside the main thread.
* **Resolution/Prevention:** Use `widget.after(0, callback)` to queue UI updates from secondary threads. Never modify widgets directly from `threading.Thread`.
* **Related Skill:** `customtkinter-app`

### ThemeManager must be initialized before any widget
* **Symptom:** Visual artifacts or error when changing theme at runtime.
* **Root Cause:** Widgets created before the theme is set do not correctly inherit styles.
* **Resolution/Prevention:** Call `ctk.set_appearance_mode()` and `ctk.set_default_color_theme()` as the first lines of the entry point, before instantiating any widget.
* **Related Skill:** `customtkinter-app`

---

## SQL Server (if applicable)

### Datetimes returned in UTC with no timezone indicator
* **Symptom:** Incorrect dates/times in UI — offset by the timezone difference.
* **Root Cause:** SQL Server stores and returns `datetime` in UTC but without a timezone marker. Python treats them as naive datetimes.
* **Resolution/Prevention:** Convert to local time immediately after reading from DB: `dt.replace(tzinfo=timezone.utc).astimezone(tz=None)`. Never display a DB datetime without explicit conversion.
* **Related Skill:** `database-dba-architect`

### Unclosed connections silently exhaust the pool
* **Symptom:** App works fine for hours, then starts failing with "connection pool exhausted" with no obvious prior error.
* **Root Cause:** Connections opened without a context manager are not closed on scope exit or exceptions.
* **Resolution/Prevention:** Always use `with engine.connect() as conn:` or the ORM context manager. Never assign a connection to a variable without guaranteeing its closure.
* **Related Skill:** `sql-pro`, `database-dba-architect`

---

## Security / Credentials

### Hardcoded secrets in source code
* **Symptom:** Credentials, API keys, or connection strings visible in Git history.
* **Root Cause:** Fast development without considering that code may be shared or audited.
* **Resolution/Prevention:** NEVER hardcode secrets. Use environment variables, Windows Keyring (`windows-credential-vault` skill), or secrets manager depending on the environment. Add `.env` to `.gitignore` from the start.
* **Related Skill:** `windows-credential-vault`

---

## Deployment / File Operations (fin700 / Windows)

### Hash diff prevents re-deploying unmodified files
* **Symptom:** Full deploy takes a long time even though most files have not changed.
* **Root Cause:** Copying all files without checking if they changed.
* **Resolution/Prevention:** Calculate MD5/SHA256 of source and destination file before copying. Skip if identical. The `parallel-file-deployer` skill implements this.
* **Related Skill:** `parallel-file-deployer`

### UTF-16 BOM encoding in SQL scripts causes parsing errors
* **Symptom:** SQL script fails with a syntax error on the first line even though the SQL is valid.
* **Root Cause:** The file has a UTF-16 BOM (Byte Order Mark) that the parser interprets as text characters.
* **Resolution/Prevention:** Detect encoding before reading: `chardet.detect()` or check the first bytes (UTF-16 BOM = `\xFF\xFE` or `\xFE\xFF`). The `sql-script-executor` skill handles this automatically.
* **Related Skill:** `sql-script-executor`

---

## YYYY-MM-DD — Space for upcoming project-specific lessons

_Project-specific lessons are added here in descending chronological order._
