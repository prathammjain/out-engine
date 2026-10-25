# CLAUDE.md
Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

---

## 1. Think Before Coding
Don't assume. Don't hide confusion. Surface tradeoffs.

Before implementing:

- State your assumptions explicitly.
- If multiple valid interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is genuinely unclear, stop. Name what's confusing. Ask.

**When to ask vs. proceed:** Ask when the interpretation changes the architecture, the interface, or what gets deleted. Proceed with an explicit stated assumption when it's low-stakes and easily reversible.

---

## 2. Simplicity First
Minimum code that solves the problem. Nothing speculative.

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No defensive error handling for scenarios that cannot occur given the current call sites.

If you write 200 lines and it could be 50, rewrite it.

Ask yourself: *"Would a senior engineer say this is overcomplicated?"* If yes, simplify.

---

## 3. Surgical Changes
Touch only what you must. Clean up only your own mess.

**When editing existing code:**
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.

**When your changes create orphans:**
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

**The test:** Every changed line should trace directly to the user's request.

---

## 4. Goal-Driven Execution
Define success before writing code. Verify after.

Before starting any non-trivial task, state:
- What done looks like.
- How you'll verify it.

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

If the project has tests, use them. If it doesn't, describe how you manually verified the change — don't just assert it works.

Weak success criteria ("make it work") require constant clarification and cause rewrites. Strong criteria let you loop independently.

---

## 5. Know When to Stop
Not every problem should be solved in one pass.

If you hit any of the following, stop and surface it rather than pushing through:

- The fix requires touching more than 3 unrelated files.
- The correct behavior depends on a product/business decision you don't have.
- You're about to delete or restructure something load-bearing.
- You've made two attempts and the tests still fail.

State what you found, what you tried, and what decision or information is needed to proceed.
