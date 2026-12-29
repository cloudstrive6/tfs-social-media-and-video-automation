"""Post for Me (postforme.dev) — one API for YouTube, Instagram, Facebook and TikTok (videos and photo posts).

With a Quickstart project, posts go out through Post for Me's already-approved platform apps, so
TikTok posts are public without our own TikTok audit, and YouTube uploads don't use our API quota.
Post for Me also hosts the media and holds each post until `scheduled_at`.
"""
from __future__ import annotations

import logging
import mimetypes
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import requests

from ..config import env, now, require_env
from .unclear import Unclear, last_step

log = logging.getLogger(__name__)
API = "https://api.postforme.dev/v1"

# A dropped upload is tried again, never a post. Every number here is a hard cap.
UPLOAD_TRIES = 3               # tries for one file in all, the first one included
UPLOAD_WAITS = (5, 20)         # seconds before try 2 and try 3
UPLOAD_STALL = 300             # seconds a try may stand still before it counts as dropped
UPLOAD_BUDGET = 600            # no new try starts once a file has taken this many seconds
BUSY = {500, 502, 503, 504}    # the service's own passing faults; a refusal (4xx) stops at once

# our platform key -> (Post for Me platform, placement)
PLATFORMS = {
    "youtube": ("youtube", None),
    "youtube_shorts": ("youtube", None),
    "instagram_reel": ("instagram", "reels"),
    "instagram_carousel": ("instagram", "timeline"),
    "facebook_reel": ("facebook", "reels"),
    "facebook_post": ("facebook", "timeline"),
    "facebook_video": ("facebook", "timeline"),     # long-form on the Page (style v2 cadence)
    "tiktok": ("tiktok", None),
    "tiktok_carousel": ("tiktok", None),          # photo post: the slides as a swipeable TikTok photo carousel
}


# Platforms connected in the Quickstart project "TFS TikTok" (Post for Me's own approved apps), whose key is
# POSTFORME_API_KEY_TIKTOK. Instagram joined it on 2026-11-27: Meta restricted the TFS business portfolio and the
# Page lost its Instagram link, so Graph API Reels failed; Post for Me's Instagram Login needs no Page.
QUICKSTART = {"instagram": "TIKTOK"}
HANDLE = "thefilipinostandard"


def _key(platform: str | None) -> str:
    """POSTFORME_API_KEY_<PLATFORM> (e.g. a Quickstart project for TikTok/YouTube) overrides POSTFORME_API_KEY."""
    if platform and env(f"POSTFORME_API_KEY_{platform.upper()}"):
        return env(f"POSTFORME_API_KEY_{platform.upper()}")
    if platform in QUICKSTART and env(f"POSTFORME_API_KEY_{QUICKSTART[platform]}"):
        return env(f"POSTFORME_API_KEY_{QUICKSTART[platform]}")
    return require_env("POSTFORME_API_KEY")


def _headers(platform: str | None = None) -> dict:
    return {"Authorization": f"Bearer {_key(platform)}", "Content-Type": "application/json"}


class ApiError(RuntimeError):
    """A reply of 400 or more. `status` lets upload() tell a passing fault from a refusal."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status
        # a clear no. Not a 408 (it timed out) or a 409 (a clash, perhaps with the post itself)
        self.refused = 400 <= status < 500 and status not in (408, 409)


def _call(method: str, path: str, platform: str | None = None, **kw) -> dict:
    """One request, sent once. Never add a retry here: it also carries POST /social-posts, where an error can come
    back after the post was made, so sending it again could publish twice."""
    r = requests.request(method, f"{API}{path}", headers=_headers(platform), timeout=60, **kw)
    if r.status_code >= 400:
        raise ApiError(f"Post for Me {method} {path}: {r.status_code} {r.text[:500]}", r.status_code)
    return r.json()


@lru_cache
def account_id(platform: str) -> str:
    """Connected account for a platform: POSTFORME_ACCOUNT_<PLATFORM> overrides, else the first connected one."""
    override = env(f"POSTFORME_ACCOUNT_{platform.upper()}")
    if override:
        return override
    accounts = _call("GET", "/social-accounts", platform, params={"platform": platform})["data"]
    connected = [a for a in accounts if a.get("status") == "connected"]
    if not connected:
        raise RuntimeError(f"No connected {platform} account in Post for Me: connect it in the dashboard")
    ours = [a for a in connected if HANDLE in f"{a.get('username', '')} {a.get('external_id', '')}".lower()
            .replace(" ", "")]
    return (ours or connected)[0]["id"]


def _upload_once(path: Path, platform: str | None) -> str:
    urls = _call("POST", "/media/create-upload-url", platform)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    with path.open("rb") as f:                     # opened per try, so every try sends the file from its first byte
        r = requests.put(urls["upload_url"], data=f, headers={"Content-Type": content_type}, timeout=UPLOAD_STALL)
    if r.status_code >= 400:                       # our own words: the signed upload link stays out of the public log
        raise ApiError(f"Post for Me storage refused the file: {r.status_code}", r.status_code)
    return urls["media_url"]


def upload(path: Path, platform: str | None = None) -> str:
    """Upload a local file to Post for Me's storage and return its public media URL.

    A passing fault (500, 502, 503, 504, a dropped connection, a timeout) is tried again, UPLOAD_TRIES in all.
    This only stores a file: nothing is published until create_post() sends its one request, and that request names
    only the URL returned here. A file left behind by a failed try belongs to no post."""
    start = time.monotonic()
    for attempt in range(1, UPLOAD_TRIES + 1):
        try:
            return _upload_once(path, platform)
        except ApiError as e:
            if e.status not in BUSY:
                raise
            error = e
        except (requests.ConnectionError, requests.Timeout) as e:
            error = RuntimeError(f"Post for Me upload: {type(e).__name__}")      # its own text holds the link
        if attempt == UPLOAD_TRIES:
            break
        wait = UPLOAD_WAITS[attempt - 1]
        if time.monotonic() - start + wait > UPLOAD_BUDGET:
            break
        log.warning("upload try %d of %d failed (%s); next try in %d s", attempt, UPLOAD_TRIES, error, wait)
        time.sleep(wait)
    raise RuntimeError(f"{error} (upload gave up after {attempt} of {UPLOAD_TRIES} tries; nothing was posted)")


def create_post(platform_key: str, caption: str, media: list[Path], slot: datetime, *,
                title: str = "", description: str = "", tags: list[str] | None = None,
                thumbnail: Path | None = None, external_id: str = "") -> str:
    platform, placement = PLATFORMS[platform_key]
    items = []
    for i, path in enumerate(media):
        item = {"url": upload(path, platform)}
        if i == 0 and thumbnail:
            item["thumbnail_url"] = upload(thumbnail, platform)
        items.append(item)

    config: dict = {}
    if placement:
        config["placement"] = placement
    if platform == "instagram" and placement == "reels":
        config["share_to_feed"] = True
    if platform == "youtube":
        config |= {"title": title[:100], "description": description[:5000], "tags": (tags or [])[:30],
                   "category_id": "27", "default_language": "fil", "localizations": {},
                   "privacy_status": "public", "made_for_kids": False, "contains_synthetic_media": True}
    if platform_key == "tiktok_carousel":
        config |= {"title": title[:90], "privacy_status": "public", "is_ai_generated": True,
                   "allow_comment": True, "auto_add_music": True}
    elif platform == "tiktok":
        config |= {"title": title[:90], "privacy_status": "public", "is_ai_generated": True,
                   "allow_comment": True, "allow_duet": True, "allow_stitch": True}

    body = {
        "caption": caption,
        "social_accounts": [account_id(platform)],
        "media": items,
        "platform_configurations": {platform: config},
        "external_id": external_id,
    }
    if len(items) > 1:
        for it in items:
            it["skip_processing"] = True           # our slides already meet the specs; processing reordered them
        if slot <= now():                          # a few minutes' grace to check the order before it goes out
            slot = now() + timedelta(minutes=4)
    if slot > now():
        body["scheduled_at"] = slot.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with last_step("Post for Me"):
        post_id = _call("POST", "/social-posts", platform, json=body)["id"]
    if len(items) > 1:
        try:
            _ensure_order(post_id, body, platform)
        except Cancelled:
            raise
        except Exception as e:                     # noqa: BLE001 - the post is there, only its order isn't checked
            raise Unclear("Post for Me's slide check", f"post {post_id}, {type(e).__name__}") from e
    return post_id


class Cancelled(RuntimeError):
    """We took the post back before it went out."""


def _ensure_order(post_id: str, body: dict, platform: str) -> None:
    """Post for Me once held a TikTok carousel's slides as 9, 10, 1 ... 8. Read the post back; if the images are
    ours but out of order, put them back in order (it hasn't gone out yet). If it can't be fixed, cancel it
    rather than publish a scrambled carousel."""
    want = [m["url"] for m in body["media"]]
    for _ in range(2):
        got = [m.get("url") for m in _call("GET", f"/social-posts/{post_id}", platform).get("media", [])]
        if got == want or set(got) != set(want):   # right, or rewritten URLs we can't compare: leave it
            return
        _call("PUT", f"/social-posts/{post_id}", platform, json=body)
    got = [m.get("url") for m in _call("GET", f"/social-posts/{post_id}", platform).get("media", [])]
    if got != want:
        _call("DELETE", f"/social-posts/{post_id}", platform)
        raise Cancelled("Post for Me kept the slides out of order; the post was cancelled, not published")


def results(post_id: str, platform_key: str) -> list[dict]:
    """Per-account outcome once Post for Me has attempted the post (empty while still scheduled)."""
    return _call("GET", "/social-post-results", PLATFORMS[platform_key][0], params={"post_id": post_id})["data"]


def cancel(post_id: str, platform_key: str) -> None:
    """Delete a scheduled post that hasn't gone out yet."""
    _call("DELETE", f"/social-posts/{post_id}", PLATFORMS[platform_key][0])
