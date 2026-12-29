"""Publish one finished, owner-approved video right away, outside the schedule (the posting workflows stay off).

Used for timely pieces the owner approves one by one (first: the ₱170,598 national-debt Short, 2026-11-25). The video and
its captions are uploaded to the private R2 state bucket under publish/<id>/ (video.mp4, post.json); a request file
publish-requests/<id>.json naming that key is committed, and .github/workflows/publish-file.yml runs
`tfs publish-file --key publish/<id>`. Each platform is tried on its own; one failure never stops the others.

post.json: {"title", "youtube_description", "tags", "facebook", "instagram", "tiktok",
            "platforms": ["youtube_shorts", "facebook_reel", "instagram_reel", "tiktok"]}
Threads is not supported here (the Threads publisher only posts image carousels).

A request is posted once. A platform that gave no clear answer may have the post, so it keeps its `started` and no
rerun tries it again (publish/unclear.py). Once the platform has been checked by hand, its entry in published.json is
set right: {"ok": true, "id", "link"} if the post is there, {"ok": false} if it isn't, and a rerun goes on from that.
<key>/published.json in the same bucket records each platform as it goes out
({"key", "complete", "updated", "platforms": {name: {"ok", "id", "link"}}}); see run().
"""
from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path

from . import notify, state
from .config import now

log = logging.getLogger(__name__)
DEFAULT = ["youtube_shorts", "facebook_reel", "instagram_reel", "tiktok"]


def _at(p: dict):
    """post.json "at" (ISO time with offset): Post for Me holds the post until then (owner, 2026-11-27: backlog
    Instagram posts go out one at a time). Missing or past: now."""
    from datetime import datetime
    at = datetime.fromisoformat(p["at"]) if p.get("at") else None
    return at if at and at > now() else now()


def _post(platform: str, video: Path, p: dict) -> tuple[str, str]:
    """Returns (remote id, public link)."""
    from .publish import meta, postforme, youtube
    if platform == "youtube_shorts":
        vid = youtube.upload(video, p["title"], p["youtube_description"], p.get("tags", []), now())
        from .publish import youtube_playlists          # never raises; post.json may carry "pillar"
        youtube_playlists.add_for(vid, "vertical", p.get("pillar"))
        return vid, f"https://youtube.com/shorts/{vid}"
    if platform == "facebook_reel":
        rid = meta.fb_reel(video, p["facebook"])
        return rid, f"https://www.facebook.com/reel/{rid}"
    if platform == "instagram_reel":
        from .config import channel
        if channel()["publishing"].get("overrides", {}).get("instagram_reel") == "postforme":
            rid = postforme.create_post("instagram_reel", p["instagram"], [video], _at(p))
        else:
            rid = meta.ig_reel(video, p["instagram"])
        return rid, "https://www.instagram.com/thefilipinostandard/"
    if platform == "tiktok":
        rid = postforme.create_post("tiktok", p["tiktok"], [video], _at(p), title=p["title"][:90])
        return rid, "https://www.tiktok.com/@thefilipinostandard"
    raise ValueError(f"unsupported platform {platform}")


MARKER = "published.json"      # <key>/published.json in the same private bucket: what has gone out for this request
GONE = {"NoSuchKey", "404", "NotFound"}


class MarkerError(RuntimeError):
    """The marker could not be read or written. Nothing more is posted, and the run ends as a failure."""


class ByHand(RuntimeError):
    """A post may have gone out without us knowing: the owner checks it by hand. The run fails."""


TOP, ENTRY = {"key", "complete", "updated", "platforms"}, {"ok", "id", "link", "error", "started"}


def _marker(s3, bucket: str, key: str) -> dict:
    """What was already posted for this request: {} when there is no marker. Any other failure to read it, or a
    marker that is not exactly the shape written here, stops the run: posting twice is worse than posting late.
    The shape: an object with `platforms` an object; `complete`, when there, a real true or false; each platform an
    object with a real true or false `ok`; no key spelled any other way."""
    try:
        body = s3.get_object(Bucket=bucket, Key=f"{key}/{MARKER}")["Body"].read()
    except Exception as e:                                   # noqa: BLE001 - told apart by the store's own code
        try:
            code = str(getattr(e, "response", None)["Error"]["Code"])
        except Exception:                                    # noqa: BLE001 - no code, or a reply of an odd shape
            code = ""
        if code in GONE:
            return {}
        raise MarkerError(f"{key}/{MARKER} could not be read ({type(e).__name__}: {str(e)[:200]}), so nothing was "
                          "posted") from e
    try:
        marker = json.loads(body)
    except ValueError:
        marker = None
    ok = (isinstance(marker, dict) and set(marker) <= TOP and isinstance(marker.get("platforms"), dict)
          and type(marker.get("complete", False)) is bool
          and all(isinstance(r, dict) and set(r) <= ENTRY and type(r.get("ok")) is bool
                  for r in marker["platforms"].values()))
    if not ok:
        raise MarkerError(f"{key}/{MARKER} is not a marker this code can read, so nothing was posted")
    return marker


def _mark(s3, bucket: str, key: str, platforms: dict, wanted: list[str]) -> None:
    done = all(platforms.get(pl, {}).get("ok") is True for pl in wanted)
    body = {"key": key, "complete": done, "updated": now().isoformat(), "platforms": platforms}
    s3.put_object(Bucket=bucket, Key=f"{key}/{MARKER}", ContentType="application/json",
                  Body=json.dumps(body, indent=1).encode("utf-8"))


def run(key: str) -> dict:
    """Post the video of one request to each platform it names, once. The marker is read first and written before
    and after every platform, so a request that was completed posts nothing, and a run that died midway posts only
    what is still missing when it is started again.

    A platform whose post was started and never recorded as done or failed, or that gave no clear answer, is not
    tried again: it may have gone out. Every run that finds one does the rest of its work, tells the owner which to check by hand, and fails
    (ByHand). When the marker or the result cannot be saved, the run stops there, tells the owner what went out,
    and fails (MarkerError)."""
    from .publish.unclear import Unclear
    s3, bucket = state._s3(), state._bucket()
    marker = _marker(s3, bucket, key)
    posted = dict(marker.get("platforms", {}))
    if marker.get("complete") is True:
        log.info("publish-file %s: already published (%s), nothing posted", key, MARKER)
        return posted
    before = [pl for pl, r in posted.items() if r["ok"]]     # out on an earlier run
    results, trouble, unclear = {}, "", []
    with tempfile.TemporaryDirectory() as td:
        video, meta_file = Path(td) / "video.mp4", Path(td) / "post.json"
        s3.download_file(bucket, f"{key}/post.json", str(meta_file))
        p = json.loads(meta_file.read_text(encoding="utf-8"))
        wanted = list(dict.fromkeys(p.get("platforms") or DEFAULT))      # a name given twice is posted once
        stuck = [pl for pl in wanted if not posted.get(pl, {}).get("ok") and posted.get(pl, {}).get("started")]
        todo = [pl for pl in wanted if not posted.get(pl, {}).get("ok") and pl not in stuck]
        if not todo and not stuck:
            log.info("publish-file %s: nothing left to post (%s), nothing posted", key, MARKER)
            return posted
        if todo:
            s3.download_file(bucket, f"{key}/video.mp4", str(video))
        for platform in todo:
            began = {"ok": False, "started": now().isoformat()}
            try:
                _mark(s3, bucket, key, posted | {platform: began}, wanted)
            except Exception as e:                           # noqa: BLE001 - nothing goes out without its record
                trouble = (f"{key}/{MARKER} could not be written before {platform} ({type(e).__name__}: "
                           f"{str(e)[:200]}), so it was not posted")
                break
            try:
                rid, link = _post(platform, video, p)
                results[platform] = {"ok": True, "id": rid, "link": link}
                log.info("published %s: %s", platform, link)
            except Unclear as e:                             # it keeps its `started`, so no rerun sends it again
                log.exception("no clear answer from %s", platform)
                results[platform] = began | {"error": str(e)[:500]}
                unclear.append(platform)
            except Exception as e:
                log.exception("publish failed on %s", platform)
                results[platform] = {"ok": False, "error": str(e)[:500]}
            posted[platform] = dict(results[platform])
            try:
                _mark(s3, bucket, key, posted, wanted)
            except Exception as e:                           # noqa: BLE001 - stop: the next post could not be tracked
                trouble = (f"{key}/{MARKER} could not be saved after {platform} ({type(e).__name__}: "
                           f"{str(e)[:200]})")
                break
    if not trouble and results:
        try:
            s3.put_object(Bucket=bucket, Key=f"{key}/result.json", ContentType="application/json",
                          Body=json.dumps(posted, indent=1).encode("utf-8"))
        except Exception as e:                               # noqa: BLE001
            trouble = f"{key}/result.json could not be saved ({type(e).__name__}: {str(e)[:200]})"
    went = [pl for pl, r in results.items() if r["ok"]]
    failed = [pl for pl, r in results.items() if not r["ok"] and pl not in unclear]
    where = " and among the held posts in Post for Me" if _at(p) > now() else ""
    lines = [f"? {pl}: MAY HAVE GONE OUT, a rerun will not try it: check it by hand{where}. {r['error'][:160]}"
             if pl in unclear else f"{chr(0x1F7E2) if r['ok'] else chr(0x274C)} {pl}: {r.get('link') or r.get('error', '')[:160]}"
             for pl, r in results.items()]
    if failed:
        lines.append(f"Failed: {', '.join(failed)}. A rerun will try only {'that one' if len(failed) == 1 else 'those'}.")
    lines += [f"? {pl}: {_why_stuck(posted[pl])}, not tried again: check it by hand"
              for pl in stuck]
    if trouble:
        lines.append(f"RECORD NOT SAVED: {trouble}. Went out on this run: {', '.join(went) or 'nothing'}. Went out "
                     f"before: {', '.join(before) or 'nothing'}. Check the platforms before any rerun.")
    if unclear and not went:
        head = "? Not sure if anything was posted"
    elif not went:
        head = f"{chr(0x274C)} Nothing new was posted"
    elif _at(p) > now():
        head = f"{chr(0x1F5D3)} Held by Post for Me until {p['at']}"
    else:
        head = f"{chr(0x1F4E3)} Published now"
    if results or stuck or before:                           # a first write that failed with nothing out is only raised
        notify.send(f"{head}: {p['title']}\n" + "\n".join(lines))
    print(json.dumps(results, indent=1))
    if trouble:
        raise MarkerError(trouble)
    if stuck or unclear:
        why = [f"{pl} {_why_stuck(posted[pl])}" for pl in stuck] + [f"{pl} gave no clear answer" for pl in unclear]
        raise ByHand(f"{key}: {', '.join(why)}; check by hand")
    return results


def _why_stuck(entry: dict) -> str:
    return "gave no clear answer on an earlier run" if entry.get("error") else "started on an earlier run and never recorded"
