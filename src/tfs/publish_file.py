"""Publish one finished, owner-approved video right away, outside the schedule (the posting workflows stay off).

Used for timely pieces the owner approves one by one (first: the ₱170,598 national-debt Short, 2026-11-25). The video and
its captions are uploaded to the private R2 state bucket under publish/<id>/ (video.mp4, post.json); a request file
publish-requests/<id>.json naming that key is committed, and .github/workflows/publish-file.yml runs
`tfs publish-file --key publish/<id>`. Each platform is tried on its own; one failure never stops the others.

post.json: {"title", "youtube_description", "tags", "facebook", "instagram", "tiktok",
            "platforms": ["youtube_shorts", "facebook_reel", "instagram_reel", "tiktok"]}
Threads is not supported here (the Threads publisher only posts image carousels).

A request is posted once. <key>/published.json in the same bucket records each platform as it goes out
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
    """The marker could not be read or written, so nothing is posted."""


def _marker(s3, bucket: str, key: str) -> dict:
    """What was already posted for this request: {} when there is no marker. Any other failure to read it, or a
    marker that is not the shape written here, stops the run: posting twice is worse than posting late."""
    try:
        body = s3.get_object(Bucket=bucket, Key=f"{key}/{MARKER}")["Body"].read()
    except Exception as e:                                   # noqa: BLE001 - told apart by the store's own code
        code = str((getattr(e, "response", None) or {}).get("Error", {}).get("Code", ""))
        if code in GONE:
            return {}
        raise MarkerError(f"{key}/{MARKER} could not be read ({type(e).__name__}: {str(e)[:200]}), so nothing was "
                          "posted") from e
    try:
        marker = json.loads(body)
        ok = isinstance(marker, dict) and isinstance(marker.get("platforms", {}), dict) and all(
            isinstance(r, dict) for r in marker.get("platforms", {}).values())
    except ValueError:
        ok = False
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
    what is still missing when it is started again. A platform whose post was started and never recorded as done
    or failed is not tried again: it may have gone out, and the owner checks it by hand."""
    s3, bucket = state._s3(), state._bucket()
    marker = _marker(s3, bucket, key)
    posted = dict(marker.get("platforms", {}))
    if marker.get("complete") is True:
        log.info("publish-file %s: already published (%s), nothing posted", key, MARKER)
        return posted
    with tempfile.TemporaryDirectory() as td:
        video, meta_file = Path(td) / "video.mp4", Path(td) / "post.json"
        s3.download_file(bucket, f"{key}/post.json", str(meta_file))
        p = json.loads(meta_file.read_text(encoding="utf-8"))
        wanted = list(p.get("platforms") or DEFAULT)
        todo = [pl for pl in wanted if posted.get(pl, {}).get("ok") is not True and not posted.get(pl, {}).get("started")]
        if not todo:
            log.info("publish-file %s: nothing left to post (%s), nothing posted", key, MARKER)
            return posted
        s3.download_file(bucket, f"{key}/video.mp4", str(video))
        results = {}
        for platform in todo:
            try:
                posted[platform] = {"ok": False, "started": now().isoformat()}
                _mark(s3, bucket, key, posted, wanted)       # a failure here stops the run before anything goes out
            except Exception as e:
                raise MarkerError(f"{key}/{MARKER} could not be written before {platform} ({type(e).__name__}: "
                                  f"{str(e)[:200]}), so it was not posted") from e
            try:
                rid, link = _post(platform, video, p)
                results[platform] = {"ok": True, "id": rid, "link": link}
                log.info("published %s: %s", platform, link)
            except Exception as e:
                log.exception("publish failed on %s", platform)
                results[platform] = {"ok": False, "error": str(e)[:500]}
            posted[platform] = dict(results[platform])
            _mark(s3, bucket, key, posted, wanted)
    s3.put_object(Bucket=bucket, Key=f"{key}/result.json", ContentType="application/json",
                  Body=json.dumps(posted, indent=1).encode("utf-8"))
    lines = [f"{chr(0x1F7E2) if r['ok'] else chr(0x274C)} {pl}: {r.get('link') or r.get('error', '')[:160]}"
             for pl, r in results.items()]
    lines += [f"? {pl}: started on an earlier run and never recorded, not tried again: check it by hand"
              for pl in wanted if pl not in results and posted.get(pl, {}).get("started")]
    head = f"{chr(0x1F5D3)} Held by Post for Me until {p['at']}" if _at(p) > now() else f"{chr(0x1F4E3)} Published now"
    notify.send(f"{head}: {p['title']}\n" + "\n".join(lines))
    print(json.dumps(results, indent=1))
    return results
