# Ebono Claude Skills

Ready-made skills that teach Claude to do Ebono team tasks. Install once, then just ask Claude.

## Skills

| Team | Skill | What it does |
|------|-------|--------------|
| Finance | **mrc-bill-reco** | Checks Odoo MRC vendor bills against the vendor's invoice PDF. Flags wrong invoice details, quantity and price differences, and gives you an Excel report. [Details →](plugins/finance/README.md) |

## How to use

1. **Install** (once): in Claude Desktop go to **Customize → Plugins → Add marketplace**, enter `hafiz-ebono/ebono-claude-skills`, then install your team's plugin (e.g. `finance`) and turn on **auto-sync**.
2. **Use**: ask Claude in plain words, e.g. *"Run MRC bill reco"*, or follow your team's guide linked above.
3. **Update**: nothing to do with auto-sync on. Otherwise click **Check for updates** on the plugin.

Claude Code users: `/plugin marketplace add hafiz-ebono/ebono-claude-skills` then `/plugin install finance@ebono-claude-skills`.

## For maintainers

- Layout: `plugins/<team>/skills/<skill>/SKILL.md`, tests in `plugins/<team>/tests/`; kebab-case names.
- Bump `version` in `plugins/<team>/.claude-plugin/plugin.json` on every change so users get the update.
- Public repo: never commit real invoices, exports, vendor names or amounts.
