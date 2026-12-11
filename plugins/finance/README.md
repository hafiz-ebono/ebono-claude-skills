# Finance skills

| Skill | Use it when |
|-------|-------------|
| **mrc-bill-reco** | You want to check MRC vendor bills in Odoo against the vendor's invoice before approving them. |

---

## mrc-bill-reco — MRC vendor bill reconciliation

You give Claude an Odoo export of vendor bills. Claude opens each bill's invoice PDF, reads it, compares it with the bill, and gives you an Excel report saying which bills are fine and which need a look.

```mermaid
flowchart LR
    A[Odoo bill export<br/>.xlsx] --> B[Put it in<br/>input folder]
    B --> C[Click Run<br/>in Claude]
    C --> D[Claude reads every<br/>invoice PDF and compares]
    D --> E[Excel report in<br/>output folder]
```

### 1. Set up (once)

```mermaid
flowchart TD
    S1[Install the finance plugin] --> S2[Create folder 'MRC Bill Reco']
    S2 --> S3[Allow services.ebono.com<br/>in network settings]
    S3 --> S4[Create a saved task<br/>that you run manually]
```

1. **Install** — Claude Desktop → **Customize → Plugins → Add marketplace** → `hafiz-ebono/ebono-claude-skills` → install **finance** → turn on **auto-sync**. *(Menu names may differ slightly by version.)*
2. **Folder** — create a folder called `MRC Bill Reco` (e.g. on your Desktop). Claude adds `input`, `output` and `processed` folders inside it on the first run.
3. **Network** — in Claude's network settings allow `services.ebono.com`, so Claude can download the invoice PDFs.
4. **Saved task** — create a task, frequency **Manually**, folder `MRC Bill Reco`, prompt:
   `Use the mrc-bill-reco skill to reconcile every export in input/.`

### 2. Use it (every time)

1. Export the bills from Odoo (up to ~25 bills per file).
2. Drop the `.xlsx` into `MRC Bill Reco/input`.
3. Open the saved task and click **Run**.
4. Open the report in `MRC Bill Reco/output`. The export is moved to `processed`, so it won't be checked twice.

### 3. Read the report

The report has 3 sheets: **Input** (your export), **Results** (one row per bill) and **line items discrepencies** (only lines that differ).

```mermaid
flowchart TD
    P{Can the invoice<br/>be read?} -- No --> NR[Invoice PDF Non readable]
    P -- Yes --> C1[Check invoice no, date,<br/>vendor, billed to<br/>Ebono / Savomart, PO]
    C1 --> C2[Check each line:<br/>quantity, price, GST]
    C2 --> R[Result: one or more labels]
```

| Result | What it means | What to do |
|--------|---------------|------------|
| **All Pass** | Invoice matches the bill | Approve |
| **Minor Price Issue** | Small price differences, every line within 2% | Round off and approve |
| **Major Price Issue** | A line is off by more than 2%, or the GST rate differs | Check with the stakeholder |
| **Quantity Issue** | Quantities differ, or a line is missing / extra | Check with the stakeholder |
| **Precheck Failed** | Invoice no, date or vendor doesn't match, not billed to Ebono Private Limited / Savomart, or PO missing / different | Check with the stakeholder |
| **Invoice PDF Non readable** | Page missing, blurry photo or download failed | Get a clear PDF and run again |

A bill can have more than one result (e.g. `Precheck Failed; Quantity Issue`). The **Remarks** column says exactly what differs. Differences of ₹1 or less are ignored as rounding.

### 4. Updates

With auto-sync on, you always have the latest version. Otherwise click **Check for updates** on the finance plugin. If it still looks old, remove the plugin and install it again.

### Problems?

| You see | Do this |
|---------|---------|
| Claude can't download the PDFs | Allow `services.ebono.com` in network settings, run again |
| Claude stopped half-way | Just run again — it continues where it stopped |
| "Export keeps changing" | Close the file in Excel, run again |
| "No exports in input/" | Put the Odoo `.xlsx` in the `input` folder |

<details>
<summary>For maintainers</summary>

Scripts live in `skills/mrc-bill-reco/scripts/` (`reco.py prepare | crop | finalize`); Claude follows `SKILL.md` and `extraction-guide.md`. Tests: `python3 -m pytest plugins/finance/tests`. Bump `version` in `.claude-plugin/plugin.json` on every change.
</details>
