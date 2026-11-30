"""The TFS b-roll library: honest, reviewed, full-screen Philippine photos the planner can always use (2026-11-30).

Why: the owner asked for "full vertical/full screen b-rolls ... often" (2026-11-30). The last eight Shorts had none:
the designer asked Commons for one office or building, the search returned a random street corner, and the photo
check rightly rejected it, so every slot became a pictogram card. The library is the fallback: a fixed set of strong
photos of recurring TFS subjects (Metro Manila, traffic, rail, floods, roads, farms, ports, markets, schools,
the Senate and other institutions), each with an honest label it is always shown with.

Same licence policy as media/broll.py (Commons only; public domain, CC0 or CC BY; government stills flagged; no
minors). Nothing is used until a person has looked at it: `harvest` downloads candidates and draws contact sheets,
a reviewer writes the picks into config/broll_library.yaml, and `build` grades the picks and writes the manifest.

    python tools/broll_library.py harvest D:/AI-Video/tfs-looks/library
    python tools/broll_library.py build   D:/AI-Video/tfs-looks/library
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tfs.media import broll  # noqa: E402

# topic -> Commons searches (places and things; never a living person as the subject)
TOPICS: dict[str, list[str]] = {
    "manila-skyline": ["Makati skyline", "Metro Manila skyline night", "Bonifacio Global City skyline"],
    "edsa-traffic": ["EDSA traffic", "Metro Manila traffic jam", "EDSA Carousel bus"],
    "jeepney": ["jeepney Manila street", "modern jeepney Philippines"],
    "rail": ["MRT Line 3 train", "LRT Line 1 Manila train", "Metro Manila Subway construction", "North South Commuter Railway"],
    "flood": ["flood Manila street", "flooded street Philippines typhoon", "flood control Pampanga river"],
    "road-works": ["road construction Philippines", "DPWH road widening", "bridge construction Philippines", "expressway Philippines"],
    "farm": ["rice field Philippines", "rice terraces Ifugao", "farmer carabao rice field"],
    "fishing": ["fishing boat Philippines bangka", "fish port Navotas"],
    "market": ["public market Philippines vegetables", "palengke Manila", "rice sacks market Philippines"],
    "port-sea": ["Manila Bay sunset", "Port of Manila container", "West Philippine Sea coast guard ship"],
    "airport": ["NAIA Terminal 3", "Ninoy Aquino International Airport departure"],
    "school": ["public school classroom Philippines", "school building Philippines"],
    "hospital": ["Philippine General Hospital", "hospital building Philippines"],
    "typhoon": ["typhoon damage Philippines houses", "Typhoon Haiyan aftermath Tacloban"],
    "power": ["power lines Philippines", "Meralco electric post"],
    "senate": ["Senate of the Philippines GSIS building", "Senate of the Philippines session hall"],
    "house": ["Batasang Pambansa Complex", "House of Representatives Philippines plenary"],
    "palace": ["Malacañang Palace", "Malacanang Palace facade"],
    "supreme-court": ["Supreme Court of the Philippines building Padre Faura"],
    "city-hall": ["Manila City Hall clock tower", "city hall Philippines building"],
    "flag": ["Philippine flag waving", "flag of the Philippines pole"],
    "church-heritage": ["Intramuros Manila Cathedral", "Paoay Church", "Fort Santiago Intramuros"],
    "provinces": ["Taal Volcano Tagaytay view", "Laguna de Bay", "Cebu City skyline", "Davao City skyline"],
    "construction": ["construction site Manila crane", "condominium construction Metro Manila"],
    "documents": ["government documents stack", "filing cabinet documents"],
}
# second harvest (2026-11-30): the institutions that check, the money, the flag
TOPICS2: dict[str, list[str]] = {
    "coa": ["Commission on Audit Philippines building", "Commission on Audit Quezon City"],
    "ombudsman": ["Office of the Ombudsman Philippines building", "Ombudsman Building Agham Road"],
    "sandiganbayan": ["Sandiganbayan building", "Sandiganbayan Centennial Building"],
    "court-of-appeals": ["Court of Appeals of the Philippines building", "Court of Appeals Manila Ma. Orosa"],
    "dbm-treasury": ["Department of Budget and Management Philippines building", "Bureau of the Treasury Philippines", "Bangko Sentral ng Pilipinas building"],
    "peso": ["Philippine peso coins", "Philippine peso banknotes New Generation Currency", "Philippine peso money"],
    "flag2": ["Flag of the Philippines Rizal Park", "Philippine flag Quirino Grandstand", "Philippine national flag flying"],
    "dpwh": ["Department of Public Works and Highways central office", "DPWH building Bonifacio Drive"],
}

# third harvest (2026-12-01): the first cloud trial, a Senate explainer, had one Senate photo and two long gaps
TOPICS3: dict[str, list[str]] = {
    "senate-building": ["GSIS Building Pasay", "Senate of the Philippines Pasay exterior", "Government Service Insurance System building Manila"],
    "old-senate-hall": ["National Museum of Fine Arts Manila old Senate session hall", "Old Legislative Building Manila", "National Museum of Fine Arts Manila facade"],
    "supreme-court-2": ["Supreme Court Philippines Padre Faura Street building", "Padre Faura Street Ermita Manila Supreme Court", "Supreme Court of the Philippines facade"],
    "courts": ["Hall of Justice Philippines building", "Regional Trial Court Philippines building", "Quezon City Hall of Justice", "Manila Hall of Justice"],
    "justice-department": ["Department of Justice Philippines building Padre Faura", "National Bureau of Investigation building Manila"],
    "house-2": ["Batasang Pambansa building exterior", "Batasan Road Quezon City", "House of Representatives Philippines building exterior"],
    "elections": ["Commission on Elections Palacio del Gobernador Intramuros", "polling precinct Philippines election", "Philippine election ballot box"],
    "city-halls": ["Quezon City Hall", "Makati City Hall", "municipal hall Philippines", "provincial capitol Philippines"],
    "barangay": ["barangay hall Philippines", "barangay street Philippines"],
    "law-books": ["law books shelf", "law library bookshelves", "judge gavel wooden"],
    "monuments": ["Rizal Monument Luneta", "Quezon Memorial Circle", "EDSA Shrine", "People Power Monument"],
    "manila-streets": ["Roxas Boulevard Manila", "Taft Avenue Manila", "Commonwealth Avenue Quezon City", "Quiapo Manila street"],
}


def harvest(out: Path, per_query: int = 6, topics: dict[str, list[str]] | None = None) -> None:
    from PIL import Image, ImageDraw
    out.mkdir(parents=True, exist_ok=True)
    cfile = out / "candidates.json"
    found: dict[str, list[dict]] = json.loads(cfile.read_text(encoding="utf-8")) if cfile.exists() else {}
    for topic, queries in (topics or TOPICS).items():
        seen, rows = set(), []
        for q in queries:
            try:
                cands = broll.search(q + " filetype:bitmap", limit=25)
            except Exception as e:                   # noqa: BLE001 - one bad search never stops the harvest
                print(f"{topic}: {q}: {e}")
                continue
            cands = [c for c in cands if c.kind == "photo" and not c.hints and c.title not in seen and c.width >= 1600]
            cands.sort(key=lambda c: -(c.width * c.height))
            for c in cands[:per_query]:
                seen.add(c.title)
                try:
                    f = broll.fetch(c, out / "raw" / topic)
                except Exception as e:               # noqa: BLE001
                    print(f"{topic}: {c.title}: {e}")
                    continue
                rows.append({"file": str(f.relative_to(out)).replace("\\", "/"), "title": c.title, "query": q,
                             "licence": c.licence, "licence_url": c.licence_url, "author": c.author,
                             "credit": c.credit_text, "page": c.page_url, "w": c.width, "h": c.height,
                             "government_origin": c.government_origin, "description": c.description[:240]})
        found[topic] = rows
        print(f"{topic}: {len(rows)}")
        if rows:                                     # contact sheet: 4 across, numbered
            tw, th = 420, 300
            sheet = Image.new("RGB", (tw * 4, th * ((len(rows) + 3) // 4)), "#222")
            d = ImageDraw.Draw(sheet)
            for i, r in enumerate(rows):
                im = Image.open(out / r["file"]).convert("RGB")
                im.thumbnail((tw - 8, th - 8))
                x, y = (i % 4) * tw, (i // 4) * th
                sheet.paste(im, (x + 4, y + 4))
                d.rectangle([x + 4, y + 4, x + 44, y + 34], fill="#000")
                d.text((x + 10, y + 10), str(i + 1), fill="#fff")
            (out / "sheets").mkdir(exist_ok=True)
            sheet.save(out / "sheets" / f"{topic}.jpg", quality=82)
    (out / "candidates.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")


def build(out: Path) -> None:
    """Grade the picks in config/broll_library.yaml and write library.json next to them (uploaded to the state
    bucket under broll-library/ once approved)."""
    import yaml
    picks = yaml.safe_load((ROOT / "config" / "broll_library.yaml").read_text(encoding="utf-8"))["photos"]
    cands = {r["file"]: r for rows in json.loads((out / "candidates.json").read_text(encoding="utf-8")).values()
             for r in rows}
    manifest = []
    for p in picks:
        c = cands[p["file"]]
        dst = out / "graded" / f"{p['id']}.jpg"
        g = broll.grade(out / p["file"], dst, "photo")
        manifest.append({**{k: p[k] for k in ("id", "label", "tags")}, "focus": p.get("focus", "50% 50%"),
                         "specific": bool(p.get("specific")),
                         "generic": bool(p.get("generic")),
                         "file": f"{p['id']}.jpg", "title": c["title"], "licence": c["licence"],
                         "licence_url": c["licence_url"], "author": c["author"], "credit": c["credit"],
                         "page": c["page"], "government_origin": c["government_origin"], "satavg": g["satavg"]})
    (out / "graded" / "library.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(manifest)} photos")


def upload(out: Path) -> None:
    """Upload graded/ to the state bucket (broll-library/), photos first and library.json last, then read every
    file back and compare its SHA-256. Never replaces a photo. library.json may change only when every photo it
    lists today stays listed; the old copy is kept as library-<hash>.json."""
    import hashlib

    from botocore.exceptions import ClientError

    from tfs import state
    from tfs.media.broll_library import PREFIX

    graded = out / "graded"
    rows = json.loads((graded / "library.json").read_text(encoding="utf-8"))
    names = [r["file"] for r in rows] + ["library.json"]
    s3, bucket = state._s3(), state._bucket()

    def remote(name: str) -> str | None:
        try:
            return hashlib.sha256(s3.get_object(Bucket=bucket, Key=PREFIX + name)["Body"].read()).hexdigest()
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return None
            raise

    want = {n: hashlib.sha256((graded / n).read_bytes()).hexdigest() for n in names}
    have = {n: remote(n) for n in names}
    clash = [n for n in names if n != "library.json" and have[n] not in (None, want[n])]
    if clash:
        raise SystemExit(f"different photos are already there, nothing uploaded: {clash}")
    if have["library.json"] not in (None, want["library.json"]):
        old = s3.get_object(Bucket=bucket, Key=PREFIX + "library.json")["Body"].read()
        gone = {(r["id"], r["file"]) for r in json.loads(old)} - {(r["id"], r["file"]) for r in rows}
        if gone:
            raise SystemExit(f"the new list drops photos, nothing uploaded: {sorted(gone)}")
        backup = f"library-{hashlib.sha256(old).hexdigest()[:12]}.json"
        s3.put_object(Bucket=bucket, Key=PREFIX + backup, Body=old, ContentType="application/json")
        if remote(backup) != hashlib.sha256(old).hexdigest():
            raise SystemExit("the backup of the old list reads back wrong, nothing else uploaded")
        print(f"kept the old list as {backup}")
    new = [n for n in names if have[n] != want[n]]
    for n in new:
        s3.upload_file(str(graded / n), bucket, PREFIX + n)
    bad = [n for n in names if remote(n) != want[n]]
    if bad:
        raise SystemExit(f"read back wrong: {bad}")
    print(f"{len(rows)} photos and library.json are in the bucket ({len(new)} files new or updated); every SHA-256 matches")


if __name__ == "__main__":
    cmd, where = sys.argv[1], Path(sys.argv[2])
    if cmd == "harvest2":
        harvest(where, topics=TOPICS2)
    elif cmd == "harvest3":
        harvest(where, topics=TOPICS3)
    else:
        {"harvest": harvest, "build": build, "upload": upload}[cmd](where)
