---
name: mrc-bill-reco
description: "Reconcile Odoo MRC vendor bill exports in input/ against their invoice PDFs and write a reconciliation workbook to output/. Use when asked to run MRC bill reconciliation / vendor bill reco."
---

# MRC bill reconciliation

The bundled CLI does all parsing, downloading, maths, workbook writing and file moves.
Your job: run it as the **master agent**: start one subagent per bill to read its invoice and
write one extraction JSON, then check and finalize. Keep your own context small: never read
`bills.json`, invoice images or extraction JSONs yourself; subagents and the CLI do that.

`RECO` below means `python3 <this skill's folder>/scripts/reco.py`.
`GUIDE` means `<this skill's folder>/extraction-guide.md`. Use absolute paths.
Every CLI call prints one JSON object on stdout; read it.

## Hard rules

- Never edit, rename, move or delete files in `input/` or `output/` by hand. Exports stay in
  `input/`; a report in `output/` is what marks an export as done.
- If you work on copies of the user's folder, copy every new file the CLI writes to `output/`
  back to the user's `output/` folder before replying.
- Never invent or guess numbers. Unreadable means null or `readable: false`, per GUIDE.
- Never write or edit the output workbook yourself; only `finalize` writes it.
- Write nothing under `work/` except the extraction JSONs named in `todo[].extraction`
  and crop images in the bill's image folder.
- Quote every path (folder names contain spaces).

## Procedure

### 1. Prepare

1. Root = the folder the user granted or opened. If it contains `input/`, or is meant to,
   use it. Do not create a nested folder.
2. Run `RECO prepare <root>`.
   - Exit 3, `{"error": "missing_dependency", "install": ...}`: run the `install` command
     once (use `python3 -m pip install ...` if `pip` is not found), then rerun prepare.
     If it fails with `externally-managed-environment`, retry once with
     `python3 -m pip install --user --break-system-packages openpyxl pypdf Pillow`.
     Still failing: tell the user the install failed and stop.
   - Exit 1, `{"error": "failed", "detail": ...}`: tell the user the detail and stop.
   - `"inputs": []` and `"already_done": []`: prepare has created `input/ output/ work/`.
     Tell the user "No exports in input/. Put the Odoo export (.xlsx) in input/ and run again." Stop.
   - `"inputs": []` but `already_done` is not empty: nothing new. Go straight to step 5.
3. Output: `{"already_done": [{"stem", "report"}], "inputs": [{"stem", "bills", "work", "network_blocked",
   "todo": [{"idx", "extraction"}]}]}`. Bills whose PDF failed to download are not in `todo`; finalize marks
   them Non readable on its own. Bills already extracted (earlier run) are not in `todo` either.
   PDFs download in parallel and progress is saved per bill: if prepare is cut off, run it again.
   `already_done` lists exports that already have a report in `output/` (same file content);
   they are skipped.
4. Network check: if any input has `network_blocked: true`, tell the user Claude couldn't
   download any invoice PDF, quote the `download_error` from `RECO bill <work> 1`, and stop.
   A host-not-found or proxy/connection error usually means `services.ebono.com` is not in the
   allowed websites; an `HTTP 4xx` with a server message means the server refused the request.
   Do not finalize. Nothing to delete: the next prepare retries failed downloads.
   Otherwise carry on; finalize marks bills with a `download_error` Invoice PDF Non readable.

### 2. Extract (one subagent per bill)

Put every `todo` item of every input in one queue. Dispatch one subagent per bill, up to 10
at a time; when one replies, start the next, until the queue is empty. If you cannot dispatch
subagents, do the same work yourself, one bill at a time, re-reading GUIDE for each.

Subagent brief (fill every `<...>`; nothing else, so your context stays small for 200 bills):

```
Read one vendor invoice and write one extraction JSON.

1. Run: python3 <skill folder>/scripts/reco.py bill "<input.work>" <todo.idx>
   It prints this bill as JSON: pdf, images, warnings, header and lines of the Odoo bill,
   and extraction (the file to write).
2. Follow this guide exactly: <GUIDE absolute path>
   Read the invoice images; if warnings is non-empty, read those pages from the PDF directly.
   Crop tool: python3 <skill folder>/scripts/reco.py crop ... (see guide).
   Use the Odoo bill only to pair invoice lines with bill lines (bill_line = the line's "idx").
3. Write the result to exactly the `extraction` path. Write only that file (crops may go in
   the images' folder). Do not touch any other file.
<only on a redo: "A previous reading failed these checks: <reasons>. Re-crop and re-read
those figures; if the invoice really prints them that way, keep them and add a note.">

Never guess digits: anything you cannot read with confidence is null, per the guide.
Copy what the invoice prints; never copy values from the Odoo bill.
Reply with one line: written, or not readable and why.
```

If `todo` is empty for every input, skip to step 3.

### 3. Check extractions

Run `RECO check <root>`. Output: `{"inputs": [{"stem", "ok", "pending": [idx], "redo": [{"idx",
"extraction", "reasons"}]}]}`.

- `pending`: no extraction yet; dispatch those bills again (brief as above).
- `redo`: the reading breaks the invoice's own arithmetic (line taxable + tax != total, or lines
  don't add up to the grand total), or the JSON is malformed. Dispatch each once more with the
  redo line filled from `reasons`; the subagent overwrites the file.
- Run `RECO check` again. Redo each bill at most once; whatever still fails goes to finalize as is.

### 4. Finalize

Run `RECO finalize <root>`.

- Exit 2, `{"error": "missing_extractions", "missing": [paths]}`: redo extraction for
  those bills (the path's `<n>.json` is the bill `idx`; a `(malformed JSON: <reason>)` suffix means
  rewrite it), then finalize again. Failing a second time: tell the user which bills could
  not be extracted and stop; the input stays in `input/`, so the next run resumes.
- Exit 2, `{"error": "input_changed", "stem": ...}`: the export changed after prepare.
  Run prepare again (it rebuilds that input), redo extraction for its new `todo`, finalize again.
  Happening a second time: tell the user the export keeps changing (close it in Excel) and stop.
- Exit 1: tell the user the `detail` and stop.
- Success: `{"outputs": [{"file", "counts"}], "skipped": [...]?}`. finalize has written
  the workbook(s) to `output/`. Exports stay in `input/`.

### 5. Reply

Nothing else:

```
New:
<stem>: <bills> bills
  All Pass: n, Quantity Issue: n, ...   (from counts)
  Output: <file>
Skipped (already reconciled): <stem> → <report>      (one line per already_done entry)
Finished exports can be deleted from input whenever you like.
```

Leave out the `New:` block if nothing was new, and the `Skipped` lines if `already_done` is empty.

`bills` is from prepare's output for that stem. A bill can carry several labels, so counts
may add up to more than the bill count. If `skipped` is present, add one line:
"Skipped (export no longer in input/): <the `stem` of each `skipped` entry>".
