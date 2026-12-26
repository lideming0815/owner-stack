# Set up pstack

Install the complete skill set using the [owner-stack instructions](../../.github/README.md).
Keep the skills together so that playbooks and their delegated workers can read the same files.

## Choose a platform

Use [setup-owner-stack](../../skills/setup-owner-stack/SKILL.md) to set the preferred platform.
The [delegation guide](../../skills/poteto-mode/references/delegation.md) explains role selection and what happens when the platform cannot be reached.

## Set up verification

If the project lacks a way to exercise the application, run [create-verification-skill](../../skills/create-verification-skill/SKILL.md).
For concurrency, retries or other critical invariants, consider [create-formal-verification-skill](../../skills/create-formal-verification-skill/SKILL.md).
See [Verify and ship](./06-verify-and-ship.md) for examples.

## Keep the cost in check

pstack spends extra tokens on subagents and review panels. That's the price of the rigor. To spend fewer:

- Choose eligible workers that fit the task's cost and capability requirements.
- Limit the number of candidates when fewer independent attempts suffice.
- Save `/poteto-mode` for work that needs rigor. A small, obvious edit doesn't.

## Run your first task

Pick something real but small, and describe it the way you'd describe it to a colleague:

```text
/poteto-mode add a --json flag to this command. text output stays byte-identical. verify both.
```

Watch the todo list. Its first items are the matched playbook's steps copied in, the Feature playbook for this prompt.

From here you can type normal follow-ups. To keep `/poteto-mode` on for the whole chat, pick it from the `/` menu with Option+Enter (Mac) or Alt+Enter (Windows) instead of Enter. That makes it a [Custom Mode](https://cursor.com/docs/skills#using-a-skill-as-a-custom-mode), which stays in context on every turn until you exit it. Custom Modes are available in the Agents Window and the CLI. Plain Enter attaches the skill to one message, and it fades as the chat moves on.

Next: [Route work through `/poteto-mode`](./02-poteto-mode.md).
