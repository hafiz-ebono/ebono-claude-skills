# ebono-claude-skills

A Claude plugin marketplace holding skills for Ebono teams. One plugin per team.

## Catalog

| Plugin | Skill | What it does | For whom |
|--------|-------|--------------|----------|
| finance | mrc-bill-reco | Reconciles Odoo MRC vendor bill exports against vendor invoice PDFs and produces a 3-sheet reconciliation workbook | Finance (AP) |

## Install

**Claude Desktop** (menu names may vary by Desktop version): Customize → Plugins → Add marketplace `hafiz-ebono/ebono-claude-skills` → install `finance` → enable auto-sync.

**Claude Code:**

```
/plugin marketplace add hafiz-ebono/ebono-claude-skills
/plugin install finance@ebono-claude-skills
```

## Updating

- Enable auto-sync on the marketplace, or
- Use "Check for updates" (Desktop) / `/plugin marketplace update ebono-claude-skills` (Code), or
- Remove the marketplace and add it again.

## Adding a skill

- Layout: `plugins/<team>/skills/<skill>/SKILL.md`
- Use kebab-case names for plugins and skills.
- Bump the plugin `version` in `plugins/<team>/.claude-plugin/plugin.json`.
- No real data (invoices, vendor names, amounts) in the repo.
- Tests go under `plugins/<team>/tests/`.
