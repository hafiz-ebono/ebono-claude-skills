import argparse
import hashlib
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

INSTALL = "pip install openpyxl pypdf Pillow"


class Fail(Exception):
    def __init__(self, payload, code):
        self.payload, self.code = payload, code


UA = "mrc-bill-reco (+https://github.com/hafiz-ebono/ebono-claude-skills)"


def fetch_pdf(url: str, dest: Path) -> None:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError(f"unsupported URL scheme: {url[:40]!r}")
    # Cloudflare answers Python's default User-Agent with 403 "error code: 1010" from Claude's cloud workspace
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f)
            return
        except urllib.error.HTTPError as e:
            body = e.read(200).decode("utf-8", "replace").strip()
            last = RuntimeError(f"HTTP {e.code} from {urlparse(url).netloc}: {body or e.reason}")
            if e.code < 500:
                break
        except Exception as e:
            last = e
        time.sleep(attempt)
    raise last


def _sig(path: Path) -> list[int]:
    st = Path(path).stat()
    return [st.st_size, st.st_mtime_ns]


FP_TAG = "mrc-bill-reco:"


def _fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _done_reports(output: Path) -> dict:
    import openpyxl

    done = {}
    for f in sorted(output.glob("*.xlsx")):
        if f.name.startswith(("~$", ".")):
            continue
        try:
            subject = openpyxl.load_workbook(f, read_only=True).properties.subject or ""
        except Exception:
            continue
        if subject.startswith(FP_TAG):
            done[subject[len(FP_TAG):]] = f.name
    return done


def _unique(path: Path, stamp: str) -> Path:
    if not path.exists():
        return path
    cand = path.with_name(f"{path.stem} ({stamp}){path.suffix}")
    n = 1
    while cand.exists():
        n += 1
        cand = path.with_name(f"{path.stem} ({stamp}-{n}){path.suffix}")
    return cand


def _extract_images(pdf: Path, out_dir: Path) -> tuple[list[str], list[str]]:
    from pypdf import PdfReader

    out_dir.mkdir(parents=True, exist_ok=True)
    paths, warnings = [], []
    for n, page in enumerate(PdfReader(str(pdf)).pages, start=1):
        try:
            imgs = list(page.images)
            if not imgs:
                warnings.append(f"page {n} has no image")
            for k, im in enumerate(imgs, start=1):
                ext = Path(im.name).suffix or ".png"
                p = out_dir / f"p{n}_{k}{ext}"
                p.write_bytes(im.data)
                paths.append(str(p.resolve()))
        except Exception:
            warnings.append(f"page {n} images not extractable")
    return paths, warnings


def _fetch_bill(b: dict, work: Path) -> None:
    b["download_error"], b["images"], b["warnings"] = None, [], []
    pdf = Path(b["pdf"])
    try:
        if not b["header"]["pdf_url"]:
            raise ValueError("no Invoice PDF URL")
        fetch_pdf(str(b["header"]["pdf_url"]), pdf)
    except Exception as e:
        b["download_error"] = f"PDF download failed: {e}"
        return
    try:
        b["images"], b["warnings"] = _extract_images(pdf, work / str(b["idx"]))
    except Exception as e:
        b["download_error"] = f"PDF unreadable: {e}"


def _prepare_one(path: Path, work: Path) -> dict:
    from export import parse_export

    bj = work / "bills.json"
    if bj.exists() and json.loads(bj.read_text()).get("sig") != _sig(path):
        shutil.rmtree(work, ignore_errors=True)
    if bj.exists():
        data = json.loads(bj.read_text())
        for b in data["bills"]:
            if b["download_error"]:
                _fetch_bill(b, work)
    else:
        work.mkdir(parents=True, exist_ok=True)
        bills = parse_export(path)
        for b in bills:
            b["pdf"] = str((work / f"{b['idx']}.pdf").resolve())
            _fetch_bill(b, work)
        data = {"input": str(path.resolve()), "sig": _sig(path), "bills": bills}
    bj.write_text(json.dumps(data, default=str))
    bills = json.loads(bj.read_text())["bills"]
    todo = [
        {"idx": b["idx"], "pdf": b["pdf"], "images": b["images"], "warnings": b["warnings"],
         "extraction": str((work / f"{b['idx']}.json").resolve())}
        for b in bills if not b["download_error"] and not (work / f"{b['idx']}.json").exists()
    ]
    blocked = bool(bills) and all(b["download_error"] for b in bills)
    return {"stem": path.stem, "bills": len(bills), "network_blocked": blocked, "todo": todo}


def prepare(root: Path) -> dict:
    root = Path(root).resolve()
    try:
        import openpyxl, pypdf, PIL  # noqa: F401
    except ImportError:
        raise Fail({"error": "missing_dependency", "install": INSTALL}, 3)
    for d in ("input", "output", "work"):
        (root / d).mkdir(exist_ok=True)
    from export import list_inputs

    done = _done_reports(root / "output")
    inputs, already = [], []
    for p in list_inputs(root / "input"):
        report = done.get(_fingerprint(p))
        if report:
            already.append({"stem": p.stem, "report": report})
        else:
            inputs.append(_prepare_one(p, root / "work" / p.stem))
    return {"inputs": inputs, "already_done": already}


_NUM_LINE = ("qty_pcs", "taxable", "tax_amount", "total", "tax_rate_pct")
_STR_LINE = ("desc", "qty_as_printed", "pack_size_note")
_NUM_HEAD = ("subtotal", "tax_total", "round_off", "grand_total")
_STR_HEAD = ("unreadable_reason", "invoice_no", "invoice_date", "seller_name", "buyer_name",
             "po_no", "po_source")


def _num_ok(v) -> bool:
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))


def _check(e) -> str | None:
    if not isinstance(e, dict):
        return "not an object"
    if not isinstance(e.get("readable"), bool):
        return "readable must be true or false"
    for k in _STR_HEAD:
        if not (e.get(k) is None or isinstance(e[k], str)):
            return f"{k} must be a string or null"
    if not e["readable"]:
        return None
    for k in _NUM_HEAD:
        if not _num_ok(e.get(k)):
            return f"{k} must be a number or null"
    notes = e.get("notes")
    if notes is not None and not (isinstance(notes, list) and all(isinstance(x, str) for x in notes)):
        return "notes must be a list of strings"
    if not isinstance(e.get("lines"), list):
        return "lines must be a list"
    for i, l in enumerate(e["lines"]):
        if not isinstance(l, dict):
            return f"lines[{i}] not an object"
        for k in _NUM_LINE:
            if not _num_ok(l.get(k)):
                return f"lines[{i}].{k} must be a number or null"
        b = l.get("bill_line")
        if b is not None and (not isinstance(b, int) or isinstance(b, bool)):
            return f"lines[{i}].bill_line must be an integer or null"
        for k in _STR_LINE:
            if not (l.get(k) is None or isinstance(l[k], str)):
                return f"lines[{i}].{k} must be a string or null"
    return None


def _load_extractions(work: Path, bills: list[dict]) -> tuple[dict, list[str]]:
    exts, missing = {}, []
    for b in bills:
        if b["download_error"]:
            continue
        f = work / f"{b['idx']}.json"
        try:
            e = json.loads(f.read_text())
        except FileNotFoundError:
            missing.append(str(f))
            continue
        except ValueError as err:
            missing.append(f"{f} (malformed JSON: {err})")
            continue
        reason = _check(e)
        if reason:
            missing.append(f"{f} (malformed JSON: {reason})")
        else:
            exts[b["idx"]] = e
    return exts, missing


def finalize(root: Path) -> dict:
    from rules import reconcile
    from workbook import write_output

    root = Path(root).resolve()
    stems = sorted(p for p in (root / "work").glob("*") if (p / "bills.json").exists())
    loaded, skipped = [], []
    for work in stems:
        data = json.loads((work / "bills.json").read_text())
        src = Path(data["input"])
        if not src.exists():
            skipped.append({"stem": work.name, "reason": "input missing"})
            continue
        if data.get("sig") != _sig(src):
            raise Fail({"error": "input_changed", "stem": work.name}, 2)
        exts, missing = _load_extractions(work, data["bills"])
        if missing:
            raise Fail({"error": "missing_extractions", "missing": missing}, 2)
        loaded.append((work, data, exts))

    outputs = []
    for work, data, exts in loaded:
        src = Path(data["input"])
        bills = data["bills"]
        results = [reconcile(b, exts.get(b["idx"]), b["download_error"]) for b in bills]
        now = datetime.now()
        out = _unique(root / "output" / f"{src.stem} - Reco {now:%Y-%m-%d %H%M}.xlsx", f"{now:%Y%m%d-%H%M%S}")
        write_output(src, bills, results, out, FP_TAG + _fingerprint(src))
        counts = {}
        for r in results:
            for label in r["result"].split("; "):
                counts[label] = counts.get(label, 0) + 1
        shutil.rmtree(work, ignore_errors=True)
        outputs.append({"file": str(out), "counts": counts})
    try:
        (root / "work").rmdir()
    except OSError:
        pass
    res = {"outputs": outputs}
    if skipped:
        res["skipped"] = skipped
    return res


def crop(image: str, out: str, rotate: int = 0, box: str | None = None, width: int | None = None) -> dict:
    from PIL import Image

    im = Image.open(image)
    if rotate:
        im = im.rotate(-rotate, expand=True)
    if box:
        l, t, r, b = (float(x) for x in box.split(","))
        w, h = im.size
        im = im.crop((round(l * w), round(t * h), round(r * w), round(b * h)))
    if width:
        im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    return {"out": str(Path(out).resolve()), "size": list(im.size)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="MRC bill reconciliation helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare").add_argument("root")
    sub.add_parser("finalize").add_argument("root")
    c = sub.add_parser("crop")
    c.add_argument("image")
    c.add_argument("--out", required=True)
    c.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0,
                   help="degrees clockwise, applied before --box")
    c.add_argument("--box", help="l,t,r,b as 0-1 fractions of the rotated image")
    c.add_argument("--width", type=int, help="resize to this width keeping aspect")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "crop":
            res = crop(a.image, a.out, a.rotate, a.box, a.width)
        else:
            res = {"prepare": prepare, "finalize": finalize}[a.cmd](Path(a.root))
    except Fail as f:
        print(json.dumps(f.payload))
        return f.code
    except Exception as e:
        print(json.dumps({"error": "failed", "detail": f"{type(e).__name__}: {e}"}))
        return 1
    print(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
