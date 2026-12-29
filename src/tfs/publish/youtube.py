"""YouTube uploads (long form + Shorts) with native scheduling, thumbnails and AI disclosure.

Quota (Sep 2026): uploads use their own "Video Uploads per day" bucket (100/day by default);
thumbnails.set and videos.list use the regular 10,000 units/day. Our cadence (4 uploads/day) is far below both.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from ..config import now, require_env
from .unclear import Unclear, last_step

log = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    # playlists (create, add) and videos.update (hold/unschedule, title fixes) need this one (added 2026-11-26)
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def _creds() -> Credentials:
    return Credentials(None, refresh_token=require_env("YOUTUBE_REFRESH_TOKEN"),
                       token_uri="https://oauth2.googleapis.com/token",
                       client_id=require_env("YOUTUBE_CLIENT_ID"),
                       client_secret=require_env("YOUTUBE_CLIENT_SECRET"))
    # no scopes on refresh: Google then returns a token with everything the refresh token was granted. Asking for a
    # scope it lacks (e.g. force-ssl before the 2026-11-26 re-consent) would make the refresh fail and stop uploads.


@lru_cache
def api():
    return build("youtube", "v3", credentials=_creds(), cache_discovery=False)


@lru_cache
def analytics_api():
    return build("youtubeAnalytics", "v2", credentials=_creds(), cache_discovery=False)


def authorize() -> str:
    """One-time interactive consent; prints the refresh token to store as YOUTUBE_REFRESH_TOKEN."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_config({"installed": {
        "client_id": require_env("YOUTUBE_CLIENT_ID"), "client_secret": require_env("YOUTUBE_CLIENT_SECRET"),
        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"]}}, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    return creds.refresh_token


def clean_tags(tags: list[str]) -> list[str]:
    from .limits import youtube_tags
    return youtube_tags(tags)


def upload(video: Path, title: str, description: str, tags: list[str], publish_at: datetime,
           thumbnail: Path | None = None, category_id: str = "27") -> str:
    from .limits import youtube_description, youtube_tags, youtube_title

    status = {"selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    if publish_at > now():
        status |= {"privacyStatus": "private",
                   "publishAt": publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    else:
        status["privacyStatus"] = "public"
    body = {
        "snippet": {"title": youtube_title(title), "description": youtube_description(description),
                    "tags": youtube_tags(tags),
                    "categoryId": category_id, "defaultLanguage": "fil", "defaultAudioLanguage": "fil"},
        "status": status,
    }
    request = api().videos().insert(part="snippet,status", body=body, notifySubscribers=True,
                                    media_body=MediaFileUpload(str(video), mimetype="video/mp4",
                                                               chunksize=16 * 1024 * 1024, resumable=True))
    response, failures, lost = None, 0, False
    while response is None:
        try:
            _, response = request.next_chunk()
        except (OSError, ConnectionError, HttpError) as e:     # e.g. an SSL "EOF occurred in violation of protocol"
            status = int(getattr(getattr(e, "resp", None), "status", 500))
            failures += 1
            # YouTube makes the video when the last part is in, so an answer lost once the upload has begun (it has
            # its own address) can hide a finished video, whatever a later try says
            lost = lost or ((status >= 500 or status == 408) and getattr(request, "resumable_uri", "") is not None)
            if failures > 5 or status < 500:
                if lost:
                    raise Unclear("YouTube", type(e).__name__) from e
                raise
            log.warning("YouTube upload interrupted (%s); resuming in %ds", e, 10 * failures)
            time.sleep(10 * failures)                          # the resumable upload continues where it stopped
        except Exception as e:                                 # noqa: BLE001 - a library's own network errors
            if getattr(request, "resumable_uri", "") is None and not lost:
                raise
            raise Unclear("YouTube", type(e).__name__) from e
    with last_step("YouTube"):
        video_id = response["id"]
    if thumbnail:
        try:
            api().thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumbnail))).execute()
        except Exception as e:                                 # noqa: BLE001 - the video itself is on YouTube
            raise Unclear("YouTube's thumbnail step", f"video {video_id} is uploaded, {type(e).__name__}") from e
    return video_id


def video_status(video_id: str) -> dict:
    items = api().videos().list(part="status", id=video_id).execute().get("items", [])
    return items[0]["status"] if items else {}


def update_title(video_id: str, title: str) -> None:
    item = api().videos().list(part="snippet", id=video_id).execute()["items"][0]
    from .limits import youtube_title
    snippet = item["snippet"] | {"title": youtube_title(title)}
    api().videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()


def unschedule(video_id: str) -> None:
    """Keep an uploaded video private and cancel its scheduled publish (nothing is deleted)."""
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    api().videos().update(part="status", body={"id": video_id, "status": status}).execute()
