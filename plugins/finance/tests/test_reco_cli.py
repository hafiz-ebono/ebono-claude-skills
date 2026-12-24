import json
import re
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest
from PIL import Image

import reco

SCRIPT = Path(reco.__file__)
HEAD = ["Site ID", "Partner", "Vendor Category", "Origin", "Reference", "Invoice/Bill Date",
        "Invoice PDF URL", "Untaxed Amount Signed", "Tax", "Total", "Invoice lines/Product",
        "Invoice lines/Quantity", "Invoice lines/Unit Price", "Invoice lines/Taxes",
        "Invoice lines/CGST", "Invoice lines/SGST", "Invoice lines/Subtotal", "Invoice lines/Total"]


def make_input(root, name="a.xlsx", n=2):
    (root / "input").mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEAD)
    for i in range(n):
        ws.append(["S1", "Vendor X", "Cat", "PO1", f"BILL/{i}", "2026-01-05", f"http://x/{i}.pdf",
                   -100, 5, 105, "Widget", 2, 50, "GST 5%", 2.5, 2.5, 100, 105])
    wb.save(root / "input" / name)


def fake_fetch(url, dest):
    Image.new("RGB", (40, 30), "white").save(dest, "PDF")


@pytest.fixture
def calls(monkeypatch):
    c = []
    monkeypatch.setattr(reco, "fetch_pdf", lambda u, d: (c.append(u), fake_fetch(u, d)))
    return c


def run(*argv):
    return subprocess.run([sys.executable, str(SCRIPT), *argv], capture_output=True, text=True)


def test_prepare_creates_dirs_and_todo(tmp_path, calls):
    make_input(tmp_path)
    out = reco.prepare(tmp_path)
    for d in ("input", "output", "work"):
        assert (tmp_path / d).is_dir()
    assert not (tmp_path / "processed").exists()
    todo = out["inputs"][0]["todo"]
    assert out["inputs"][0]["bills"] == 2 and len(todo) == 2
    work = out["inputs"][0]["work"]
    for t in todo:
        b = reco.bill(work, t["idx"])
        assert b["images"] and Path(b["images"][0]).is_absolute()
        assert b["extraction"] == t["extraction"] and b["lines"][0]["product"] == "Widget"


def test_prepare_resume_reuses_existing(tmp_path, calls):
    make_input(tmp_path)
    reco.prepare(tmp_path)
    n = len(calls)
    (tmp_path / "work" / "a" / "1.json").write_text("{}")
    out = reco.prepare(tmp_path)
    assert len(calls) == n
    assert [t["idx"] for t in out["inputs"][0]["todo"]] == [2]


def test_download_failure_marks_bill(tmp_path, monkeypatch):
    make_input(tmp_path, n=1)

    def boom(u, d):
        raise OSError("404")

    monkeypatch.setattr(reco, "fetch_pdf", boom)
    out = reco.prepare(tmp_path)
    assert out["inputs"][0]["todo"] == []
    bills = json.loads((tmp_path / "work" / "a" / "bills.json").read_text())["bills"]
    assert bills[0]["download_error"].startswith("PDF download failed")
    reco.finalize(tmp_path)
    ws = openpyxl.load_workbook(next((tmp_path / "output").glob("*.xlsx")))["Results"]
    assert ws.cell(2, 11).value == "Invoice PDF Non readable"


def test_finalize_refuses_when_missing(tmp_path, calls):
    make_input(tmp_path)
    reco.prepare(tmp_path)
    r = run("finalize", str(tmp_path))
    assert r.returncode == 2 and json.loads(r.stdout)["error"] == "missing_extractions"
    assert (tmp_path / "input" / "a.xlsx").exists()
    assert not list((tmp_path / "output").glob("*.xlsx"))


def _extract_all(root, stem="a", n=2):
    for i in range(1, n + 1):
        (root / "work" / stem / f"{i}.json").write_text(json.dumps({"readable": False, "unreadable_reason": "blurry"}))


def test_finalize_writes_and_moves(tmp_path, calls):
    make_input(tmp_path)
    reco.prepare(tmp_path)
    _extract_all(tmp_path)
    out = reco.finalize(tmp_path)
    files = list((tmp_path / "output").glob("*.xlsx"))
    assert len(files) == 1 and re.fullmatch(r"a - Reco \d{4}-\d{2}-\d{2} \d{4}\.xlsx", files[0].name)
    assert out["outputs"][0]["counts"] == {"Invoice PDF Non readable": 2}
    assert (tmp_path / "input" / "a.xlsx").exists()
    assert not (tmp_path / "work" / "a").exists()
    assert not (tmp_path / "work").exists()


def test_malformed_json_errors(tmp_path, calls):
    make_input(tmp_path)
    reco.prepare(tmp_path)
    _extract_all(tmp_path)
    (tmp_path / "work" / "a" / "2.json").write_text("{nope")
    r = run("finalize", str(tmp_path))
    assert r.returncode == 2 and "2.json" in r.stdout


def _done_run(root):
    reco.prepare(root)
    _extract_all(root)
    return reco.finalize(root)


def test_reconciled_export_skipped_next_run(tmp_path, calls):
    make_input(tmp_path)
    _done_run(tmp_path)
    n = len(calls)
    out = reco.prepare(tmp_path)
    assert out["inputs"] == []
    assert out["already_done"][0]["stem"] == "a"
    assert out["already_done"][0]["report"].startswith("a - Reco ")
    assert len(calls) == n


def test_changed_export_same_name_runs_again(tmp_path, calls):
    make_input(tmp_path)
    _done_run(tmp_path)
    make_input(tmp_path, n=1)
    out = reco.prepare(tmp_path)
    assert [i["stem"] for i in out["inputs"]] == ["a"] and out["already_done"] == []


def test_deleting_report_reruns_export(tmp_path, calls):
    make_input(tmp_path)
    _done_run(tmp_path)
    for f in (tmp_path / "output").glob("*.xlsx"):
        f.unlink()
    out = reco.prepare(tmp_path)
    assert [i["stem"] for i in out["inputs"]] == ["a"]


def test_crop_rotate(tmp_path):
    src = tmp_path / "i.png"
    Image.new("RGB", (100, 50)).save(src)
    r = run("crop", str(src), "--out", str(tmp_path / "o.png"), "--rotate", "90")
    assert json.loads(r.stdout)["size"] == [50, 100]


def test_crop_box_width(tmp_path):
    src = tmp_path / "i.png"
    Image.new("RGB", (100, 50)).save(src)
    r = run("crop", str(src), "--out", str(tmp_path / "o.png"), "--box", "0,0,0.5,1", "--width", "100")
    assert json.loads(r.stdout)["size"] == [100, 100]


def test_output_not_overwritten(tmp_path, calls):
    for n in (1, 2):
        make_input(tmp_path, n=n)
        reco.prepare(tmp_path)
        _extract_all(tmp_path, n=n)
        reco.finalize(tmp_path)
    assert len(list((tmp_path / "output").glob("*.xlsx"))) == 2


def test_changed_input_rebuilds_prepare(tmp_path, calls):
    make_input(tmp_path, n=2)
    reco.prepare(tmp_path)
    _extract_all(tmp_path)
    make_input(tmp_path, n=3)
    out = reco.prepare(tmp_path)
    assert out["inputs"][0]["bills"] == 3 and len(out["inputs"][0]["todo"]) == 3


def test_changed_input_blocks_finalize(tmp_path, calls):
    make_input(tmp_path, n=2)
    reco.prepare(tmp_path)
    _extract_all(tmp_path)
    make_input(tmp_path, n=3)
    r = run("finalize", str(tmp_path))
    assert r.returncode == 2 and json.loads(r.stdout) == {"error": "input_changed", "stem": "a"}
    assert not list((tmp_path / "output").glob("*.xlsx"))


def test_stale_work_dir_skipped(tmp_path, calls):
    make_input(tmp_path, "a.xlsx")
    make_input(tmp_path, "b.xlsx")
    reco.prepare(tmp_path)
    _extract_all(tmp_path, "b")
    (tmp_path / "input" / "a.xlsx").unlink()
    out = reco.finalize(tmp_path)
    assert out["skipped"] == [{"stem": "a", "reason": "input missing"}]
    assert len(out["outputs"]) == 1 and out["outputs"][0]["file"].find("b - Reco") > 0


def test_fetch_pdf_rejects_non_http(tmp_path):
    for u in ("file:///etc/passwd", "ftp://x/a.pdf", ""):
        with pytest.raises(ValueError):
            reco.fetch_pdf(u, tmp_path / "x.pdf")


def test_rerun_retries_failed_downloads_only(tmp_path, monkeypatch):
    make_input(tmp_path)
    seen = []

    def flaky(u, d):
        seen.append(u)
        if u.endswith("/1.pdf"):
            raise OSError("blip")
        fake_fetch(u, d)

    monkeypatch.setattr(reco, "fetch_pdf", flaky)
    out = reco.prepare(tmp_path)
    assert [t["idx"] for t in out["inputs"][0]["todo"]] == [1]
    seen.clear()
    monkeypatch.setattr(reco, "fetch_pdf", lambda u, d: (seen.append(u), fake_fetch(u, d)))
    out = reco.prepare(tmp_path)
    assert seen == ["http://x/1.pdf"]
    assert sorted(t["idx"] for t in out["inputs"][0]["todo"]) == [1, 2]
    bills = json.loads((tmp_path / "work" / "a" / "bills.json").read_text())["bills"]
    assert bills[1]["download_error"] is None and bills[1]["images"]


GOOD_LINE = {"desc": "Widget", "qty_pcs": 2, "qty_as_printed": "2", "pack_size_note": None,
             "tax_rate_pct": 5, "taxable": 100.0, "tax_amount": 5.0, "total": 105.0, "bill_line": 0}


def _good_ext(**kw):
    e = {"readable": True, "unreadable_reason": None, "invoice_no": "BILL/0",
         "invoice_date": "2026-01-05", "seller_name": "Vendor X", "buyer_name": "EBONO PVT LTD",
         "po_no": "PO1", "po_source": "printed", "lines": [dict(GOOD_LINE)],
         "subtotal": 100.0, "tax_total": 5.0, "round_off": None, "grand_total": 105.0, "notes": []}
    e.update(kw)
    return e


@pytest.mark.parametrize("ext", [
    [],
    {"readable": "yes"},
    {"readable": False, "unreadable_reason": 5},
    _good_ext(lines=None),
    _good_ext(lines=["x"]),
    _good_ext(lines=[dict(GOOD_LINE, qty_pcs="2")]),
    _good_ext(lines=[dict(GOOD_LINE, taxable=True)]),
    _good_ext(lines=[dict(GOOD_LINE, bill_line=0.0)]),
    _good_ext(lines=[dict(GOOD_LINE, bill_line=True)]),
    _good_ext(lines=[dict(GOOD_LINE, desc=7)]),
    _good_ext(grand_total="105"),
    _good_ext(invoice_no=123),
    _good_ext(po_source=1),
    _good_ext(notes="smudged"),
])
def test_malformed_extraction_types_reported(tmp_path, calls, ext):
    make_input(tmp_path, n=1)
    reco.prepare(tmp_path)
    (tmp_path / "work" / "a" / "1.json").write_text(json.dumps(ext))
    r = run("finalize", str(tmp_path))
    out = json.loads(r.stdout)
    assert r.returncode == 2 and out["error"] == "missing_extractions"
    assert re.search(r"1\.json \(malformed JSON: .+\)$", out["missing"][0])


def test_valid_extraction_finalizes(tmp_path, calls):
    make_input(tmp_path, n=1)
    reco.prepare(tmp_path)
    (tmp_path / "work" / "a" / "1.json").write_text(json.dumps(_good_ext(round_off=0)))
    assert reco.finalize(tmp_path)["outputs"]


def test_network_blocked_flag(tmp_path, monkeypatch):
    make_input(tmp_path)

    def boom(u, d):
        raise OSError("<urlopen error [Errno 8] nodename nor servname provided>")

    monkeypatch.setattr(reco, "fetch_pdf", boom)
    assert reco.prepare(tmp_path)["inputs"][0]["network_blocked"] is True
    monkeypatch.setattr(reco, "fetch_pdf", lambda u, d: (u.endswith("/1.pdf") and boom(u, d), fake_fetch(u, d)))
    assert reco.prepare(tmp_path)["inputs"][0]["network_blocked"] is False


def test_network_blocked_false_when_ok(tmp_path, calls):
    make_input(tmp_path)
    assert reco.prepare(tmp_path)["inputs"][0]["network_blocked"] is False


def test_page_images_error_is_warning(tmp_path, calls, monkeypatch):
    import pypdf

    def bad(self):
        raise ValueError("unsupported filter")

    monkeypatch.setattr(pypdf.PageObject, "images", property(bad))
    make_input(tmp_path, n=1)
    inp = reco.prepare(tmp_path)["inputs"][0]
    b = reco.bill(inp["work"], inp["todo"][0]["idx"])
    assert len(inp["todo"]) == 1 and b["images"] == []
    assert b["warnings"] == ["page 1 images not extractable"]


class _Resp:
    def __init__(self, data=b"%PDF-1.7"):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        d, self.data = self.data, b""
        return d


def test_fetch_pdf_sends_named_user_agent(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(reco.urllib.request, "urlopen", lambda req, timeout: (sent.append(req), _Resp())[1])
    reco.fetch_pdf("https://h/x.pdf", tmp_path / "x.pdf")
    assert sent[0].get_header("User-agent").startswith("mrc-bill-reco")
    assert (tmp_path / "x.pdf").read_bytes() == b"%PDF-1.7"


def test_fetch_pdf_4xx_reports_status_and_body_without_retry(tmp_path, monkeypatch):
    import io
    import urllib.error

    calls = []

    def deny(req, timeout):
        calls.append(req)
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b"error code: 1010\n"))

    monkeypatch.setattr(reco.urllib.request, "urlopen", deny)
    with pytest.raises(RuntimeError, match=r"HTTP 403 from h: error code: 1010"):
        reco.fetch_pdf("https://h/x.pdf", tmp_path / "x.pdf")
    assert len(calls) == 1


def test_bill_cli_unknown_idx(tmp_path, calls):
    make_input(tmp_path, n=1)
    work = reco.prepare(tmp_path)["inputs"][0]["work"]
    r = run("bill", work, "9")
    assert r.returncode == 1 and json.loads(r.stdout)["error"] == "no_such_bill"
    assert json.loads(run("bill", work, "1").stdout)["header"]["reference"] == "BILL/0"


def test_prepare_downloads_in_parallel_and_saves_each(tmp_path, monkeypatch):
    import threading
    make_input(tmp_path, n=6)
    live, peak, lock = [0], [0], threading.Lock()

    def slow(u, d):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        import time
        time.sleep(0.05)
        fake_fetch(u, d)
        with lock:
            live[0] -= 1

    monkeypatch.setattr(reco, "fetch_pdf", slow)
    out = reco.prepare(tmp_path)
    assert peak[0] > 1 and len(out["inputs"][0]["todo"]) == 6


def test_interrupted_prepare_resumes_unfetched(tmp_path, monkeypatch):
    make_input(tmp_path, n=3)
    monkeypatch.setattr(reco, "WORKERS", 1)
    seen = []

    def die_on_third(u, d):
        if len(seen) == 2:
            raise KeyboardInterrupt  # run killed mid-download
        seen.append(u)
        fake_fetch(u, d)

    monkeypatch.setattr(reco, "fetch_pdf", die_on_third)
    with pytest.raises(KeyboardInterrupt):
        reco.prepare(tmp_path)
    seen.clear()
    monkeypatch.setattr(reco, "fetch_pdf", lambda u, d: (seen.append(u), fake_fetch(u, d)))
    out = reco.prepare(tmp_path)
    assert seen == ["http://x/2.pdf"]
    assert len(out["inputs"][0]["todo"]) == 3


def _check_one(tmp_path, ext):
    make_input(tmp_path, n=1)
    reco.prepare(tmp_path)
    (tmp_path / "work" / "a" / "1.json").write_text(json.dumps(ext) if not isinstance(ext, str) else ext)
    return reco.check(tmp_path)["inputs"][0]


def test_check_consistent_extraction_ok(tmp_path, calls):
    r = _check_one(tmp_path, _good_ext(round_off=0))
    assert r == {"stem": "a", "ok": 1, "pending": [], "redo": []}


def test_check_round_off_within_tolerance_ok(tmp_path, calls):
    # Bhawar BSAVD-26-1104382: line net amounts sum 24505.69, net payable 24506, no round-off printed
    line = dict(GOOD_LINE, taxable=21626.67, tax_amount=2879.02, total=24505.69)
    assert _check_one(tmp_path, _good_ext(lines=[line], grand_total=24506.0))["redo"] == []


def test_check_flags_line_arithmetic(tmp_path, calls):
    r = _check_one(tmp_path, _good_ext(lines=[dict(GOOD_LINE, total=150.0)], grand_total=150.0))
    assert r["redo"][0]["reasons"] == ["line 1: taxable 100.0 + tax 5.0 != total 150.0"]


def test_check_flags_grand_total(tmp_path, calls):
    r = _check_one(tmp_path, _good_ext(grand_total=1050.0))
    assert r["redo"][0]["reasons"] == ["lines add up to 105.00, grand total 1050.0 (off by -945.00)"]


def test_check_pending_and_malformed(tmp_path, calls):
    make_input(tmp_path, n=2)
    reco.prepare(tmp_path)
    (tmp_path / "work" / "a" / "1.json").write_text("{not json")
    r = reco.check(tmp_path)["inputs"][0]
    assert r["pending"] == [2] and r["redo"][0]["reasons"][0].startswith("malformed JSON")


def test_check_unreadable_not_redone(tmp_path, calls):
    r = _check_one(tmp_path, {"readable": False, "unreadable_reason": "blurred"})
    assert r["ok"] == 1 and r["redo"] == []


def test_check_counts_printed_rebates(tmp_path, calls):
    # Surya TRC98067: line 9342.00, rebate row -648.00, net 8694.00
    line = dict(GOOD_LINE, taxable=8897.14, tax_amount=444.86, total=9342.0)
    ext = _good_ext(lines=[line], other_adjustments=-648.0, grand_total=8694.0)
    assert _check_one(tmp_path, ext)["redo"] == []


def test_returned_must_be_bool(tmp_path, calls):
    make_input(tmp_path, n=1)
    reco.prepare(tmp_path)
    (tmp_path / "work" / "a" / "1.json").write_text(json.dumps(_good_ext(lines=[dict(GOOD_LINE, returned="yes")])))
    out = json.loads(run("finalize", str(tmp_path)).stdout)
    assert "returned must be true or false" in out["missing"][0]


def test_mtime_only_change_keeps_extractions(tmp_path, calls):
    # mtime moved, bytes identical: work must survive
    import os
    make_input(tmp_path, n=1)
    reco.prepare(tmp_path)
    (tmp_path / "work" / "a" / "1.json").write_text(json.dumps(_good_ext(round_off=0)))
    src = tmp_path / "input" / "a.xlsx"
    st = src.stat()
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 106))
    assert reco.prepare(tmp_path)["inputs"][0]["todo"] == []
    assert reco.finalize(tmp_path)["outputs"]


@pytest.mark.parametrize("changed", [False, True])
def test_run_started_on_old_version_keeps_extractions_unless_export_changed(tmp_path, calls, changed):
    # up to v0.1.7 sig was [size, mtime_ns]
    make_input(tmp_path, n=1)
    reco.prepare(tmp_path)
    work = tmp_path / "work" / "a"
    (work / "1.json").write_text(json.dumps(_good_ext(round_off=0)))
    st = (tmp_path / "input" / "a.xlsx").stat()
    data = json.loads((work / "bills.json").read_text())
    data["sig"] = [st.st_size + changed, st.st_mtime_ns]
    (work / "bills.json").write_text(json.dumps(data))
    assert len(reco.prepare(tmp_path)["inputs"][0]["todo"]) == changed
