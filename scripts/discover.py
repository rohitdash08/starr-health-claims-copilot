"""Run locally from repository root with PyMuPDF 1.25.5 and Pillow 13."""

import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

import pymupdf as pdf
from PIL import Image, ImageDraw, ImageOps, ImageStat

root = Path("1797832538736-starr_claims_v1")
out = Path(".discovery")
subprocess.run(["git", "check-ignore", "-q", "--", ".discovery/"], check=True)
out.mkdir(exist_ok=True)


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


claims = read("claims_index.json")
gold = read("gold_set_20.json")
refs = [root / "claims" / c["claim_id"] / f for c in claims for f in c["files"]]
files = sorted(p for p in (root / "claims").rglob("*") if p.is_file())
result = {
    "missing": list(map(str, set(refs) - set(files))),
    "extra": list(map(str, set(files) - set(refs))),
    "files": {},
    "errors": {},
}
pages = []


def digest(data):
    return hashlib.sha256(data).hexdigest()


def record(im, txt="", images=0, rotation=0):
    gray = im.convert("L")
    gray.thumbnail((400, 500))
    row = {
        "text": txt,
        "images": images,
        "rotation": rotation,
        "contrast": round(ImageStat.Stat(gray).stddev[0]),
        "mean": round(ImageStat.Stat(gray).mean[0]),
        "pixels": digest(str(im.size).encode() + im.tobytes()),
    }
    pages.append(row)
    im.thumbnail((140, 170))
    sheet.paste(im, (i % 10 * 145, i // 10 * 188))
    return row


sheet = Image.new("RGB", (1450, 188 * ((len(files) + 9) // 10)), "white")
for i, p in enumerate(files):
    info = result["files"][str(p)] = {"hash": digest(p.read_bytes()), "pages": []}
    try:
        if p.suffix.lower() == ".pdf":
            with pdf.open(p) as doc:
                info["repaired"] = doc.is_repaired
                for page in doc:
                    pix = page.get_pixmap(matrix=pdf.Matrix(1, 1))
                    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    info["pages"].append(
                        record(
                            im, page.get_text(), len(page.get_images()), page.rotation
                        )
                    )
        elif p.suffix.lower() == ".jpg":
            with Image.open(p) as src:
                info.update(size=src.size, orientation=src.getexif().get(274, 1))
                info["pages"].append(
                    record(ImageOps.exif_transpose(src).convert("RGB"))
                )
        ImageDraw.Draw(sheet).text(
            (i % 10 * 145, i // 10 * 188 + 170), str(i), fill="black"
        )
    except (
        OSError,
        ValueError,
        RuntimeError,
        pdf.FileDataError,
        Image.DecompressionBombError,
    ) as exc:
        result["errors"][str(p)] = str(exc)
sheet.save(out / "sheet.jpg")
(out / "inventory.json").write_text(json.dumps(result), encoding="utf8")
items = list(result["files"].values())


def duplicates(values):
    return sorted(n for n in Counter(values).values() if n > 1)


print(
    len(claims),
    len({c["policy_number"] for c in claims}),
    Counter(len(c["files"]) for c in claims),
    len(refs),
    len(files),
    Counter(f.suffix for f in files),
    {k: len(result[k]) for k in ["missing", "extra", "errors"]},
)
print(
    "pages incl photos",
    len(pages),
    "text",
    sum(bool(p["text"].strip()) for p in pages),
    "images",
    Counter(p["images"] for p in pages),
    "repair",
    sum(bool(f.get("repaired")) for f in items),
    "duplicates",
    duplicates(f["hash"] for f in items),
    duplicates(p["pixels"] for p in pages),
)
photos = [f for f in items if "size" in f]
print(
    Counter(f["size"] for f in photos).most_common(10),
    Counter(f["orientation"] for f in photos),
)
for key in ["mean", "contrast"]:
    vals = sorted(f["pages"][0][key] for f in photos if f["pages"])
    if vals:
        print(key, vals[0], vals[len(vals) // 2], vals[-1])
print(Counter(g["decision"] for g in gold))
