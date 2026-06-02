# agent_skills.md — Skills Catalog
> **Version:** 2.0.0 | **Last updated:** 2025-03
> **Load:** On demand. Read only YAML headers before deciding what to load in full.
> See loading rules in Section 1 of this file.

---

## 1. Loading Protocol — Lazy Loading

> **ABSOLUTE RULE:** Load the corresponding skill BEFORE executing any task.
> Do not rely on generic knowledge if a specialized skill exists in the directory.
>
> **If the directory is unreachable:** Declare *"Skills directory unreachable. Proceeding with base knowledge."* and continue without blocking execution.

### Dynamic Loading Strategy

1. **Header Scanning:** Read only the YAML front-matter block of each `.md` file (everything between the opening `---` and closing `---`, typically lines 1–5). Extract only the `description:` field. Do NOT read beyond the closing `---`.
2. **Deep Load:** Once identified, read the full content ONLY for the selected skills.
3. **Declaration:** Explicitly state in your response which skills are active for the current task. Use the format from `agent_core.md` Section 5.
4. **Limit:** Load a maximum of 3 skills simultaneously per task. If more are needed, prioritize by direct impact on the current task. Declare any skipped skills.

### Skills Path

```
Skills Directory: {PROJECT_ROOT}/.agents/workflows
Fallback 1:       ~/.agents/workflows
Fallback 2:       C:\.agents\workflows   ← Windows only, last resort
```

> **Note:** If no path is reachable, declare *"Skills directory unreachable. Proceeding with base knowledge."*
> Undocumented skills found during scan (e.g. `skill-creator`) are valid — use them even if not listed below.

---

## 2. Skills Catalog by Domain

### Architecture & System Design
| Skill | When to activate |
|---|---|
| `system-design-architect` | Distributed systems, C4 diagrams, ADRs, trade-off analysis |
| `python-architect` | Clean Architecture, SOLID in Python, layer definition |
| `api-design-expert` | REST maturity, OpenAPI 3.1, contract-first, GraphQL |
| `fastapi-backend-designer` | Async FastAPI, dependency injection, Pydantic schemas |

### Python Development
| Skill | When to activate |
|---|---|
| `python-expert` | Idiomatic daily code, type hints, Pythonic patterns |
| `python-performance-optimization` | Profiling, concurrency, memory optimization |
| `automation-guru` | Anti-fragile scrapers, ETL pipelines, stateful bots |

### Frontend
| Skill | When to activate |
|---|---|
| `react-expert` | React, Next.js App Router, Server/Client components, TypeScript |
| `nextjs-expert` | App Router architecture, RSC, Server Actions, caching |
| `frontend-design` | Distinctive production-grade UI with bold aesthetics |
| `frontend-responsive-design` | Mobile-First, CSS Grid/Flexbox, WCAG accessibility |

### QA & Testing
| Skill | When to activate |
|---|---|
| `tdd-master` | Red-Green-Refactor, test-first design — see `agent_core.md` Section 2 |
| `playwright-expert` | E2E automation, Page Object Model, resilient selectors |
| `e2e-automation-qa` | Non-flaky suites, network interception, state seeding |

### Data & Databases
| Skill | When to activate |
|---|---|
| `sql-pro` | Complex queries, execution plans, multi-engine optimization |
| `database-dba-architect` | SQL Server, T-SQL, Django ORM, N+1 eradication |
| `pandas-pro` | Vectorized operations, memory optimization, complex aggregations |
| `xlsx` | Excel generation/extraction with openpyxl, pandas, SheetJS |
| `document-processing-expert` | PDF, Word, Excel pipelines — memory-safe generation |

### Cloud & DevOps
| Skill | When to activate |
|---|---|
| `azure-deploy` | Azure Pipelines, Bicep, IaC, Key Vault |
| `cicd-pipeline-architect` | GitHub Actions, GitLab CI, fail-fast, aggressive caching |
| `docker-deploy-ready` | Multi-stage builds, non-root, healthchecks |

### Developer Tools
| Skill | When to activate |
|---|---|
| `git-commit-narrator` | Conventional Commits, semantic messages, breaking change docs |
| `prompt-engineer` | CoT, few-shot, meta-prompting, system instruction design |
| `mcp-builder` | MCP server architecture, tool handlers, JSON-RPC |
| `notion-expert` | Notion MCP operations, database management, block structuring |

### Deployment & Automation (fin700 / Windows projects)
| Skill | When to activate |
|---|---|
| `kit-analyzer` | Kit folder parsing: DLLs, ASCX, SQL by phase, diff between versions |
| `parallel-file-deployer` | Parallel copy to network shares with ThreadPoolExecutor, hash diff, retry |
| `sql-script-executor` | Ordered T-SQL execution, UTF-8/UTF-16 BOM encoding detection, GO blocks |
| `deployment-orchestrator` | Multi-phase orchestration: Validate → Backup → Offline → Deploy → Online |
| `customtkinter-app` | Python desktop app scaffold with CustomTkinter, ThemeManager, EventBus |
| `windows-credential-vault` | Secure credentials with Windows Keyring / DPAPI, SQL Server and shares |

### Staff Multipliers — Activate by context, not by domain

> **These skills are mandatory when their context applies, regardless of what other skills are active.**

| Skill | When it is mandatory |
|---|---|
| `systematic-debugging` | Any bug report, failing test, or pipeline error |
| `simplify` | Post-implementation audit: DRY, complexity, reusability |
| `documentation-expert` | Any new public function, endpoint, or module added |
| `tdd-master` | Any new integration, business logic, or complex component |

### Web Scraping & Data Extraction
| Skill | When to activate |
|---|---|
| `web-scraping-extractor` | Job posting scrapers, HTML parsing, platform-specific extraction (LinkedIn, Indeed, Greenhouse) |
| `excel-data-pipeline` | openpyxl read/write pipelines, Excel formatting, data validation, PermissionError handling |

### Desktop Applications
| Skill | When to activate |
|---|---|
| `customtkinter-ui` | CustomTkinter desktop UIs, thread safety, drag & drop, modals, dark theme design |

### Project-Specific Domain
| Skill | When to activate |
|---|---|
| `job-tracker-domain` | Job Link to Excel project: architecture, column headers, Kanban states, extraction flow |

### Meta / Skill Management
| Skill | When to activate |
|---|---|
| `skill-creator` | Create, edit, evaluate, and optimize skill files for this directory |

### Out of Scope / Personal
| Skill | When to activate |
|---|---|
| `mtga-draft-helper` | MTG Arena draft strategy — non-engineering domain, activate only on explicit user request |

---

## 3. Skill Selection Decision Tree

```
Is there a bug, failing test, or pipeline error?
  └─ YES → systematic-debugging (mandatory, absolute precedence)
            └─ Root cause confirmed? → tdd-master to write the fix

Is this a new development task?
  └─ YES → tdd-master (if it has business logic)
            + domain skill (python-expert, react-expert, etc.)
            + documentation-expert (if adding public function/endpoint)

Is this an audit or cleanup of existing code?
  └─ YES → simplify + domain skill

Is this a deployment or Windows automation task?
  └─ YES → corresponding Deployment & Automation skill
            (kit-analyzer, parallel-file-deployer, etc.)

No skill in the catalog applies?
  └─ Declare explicitly and suggest creating a new one with skill-creator
```

---

## 4. Few-Shot — Correct skill declaration vs. incorrect

```
✓ CORRECT:
  [ACTIVE SKILLS] tdd-master (new business logic), python-expert (Python code)
  → Clear, justified, maximum 3.

✗ INCORRECT:
  I'll use my Python and testing knowledge...
  → Skills not formally declared. The user doesn't know which rules govern this response.

✓ CORRECT when skill is missing:
  [ACTIVE SKILLS] python-expert
  No specialized skill found for audio processing.
  Proceeding with base knowledge. Recommend creating audio-processing-expert.

✗ INCORRECT:
  (simply not mentioning the missing skill and continuing)
  → Lack of transparency. The user cannot calibrate confidence in the response.
```
