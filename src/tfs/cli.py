"""`tfs` command line. The GitHub Actions `run` workflow calls `tfs run`."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import db, pipeline


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="tfs", description="The Filipino Standard automation")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="one cloud run: restore state from R2, publish + produce, save state back")
    sub.add_parser("tick", help="scout if stale, plan upcoming slots, produce the next item")
    sub.add_parser("publish", help="publish every post whose slot has arrived")
    sub.add_parser("scout", help="run the trend scout now and print the ranked topics")
    sub.add_parser("plan", help="plan upcoming slots now")
    sub.add_parser("analyze", help="weekly growth analysis + agent notes + schedule retune")
    sub.add_parser("status", help="show items and posts")
    sub.add_parser("audit-carousels", help="check each platform shows the slides in the right order").add_argument(
        "items", nargs="*", default=[])
    sub.add_parser("creative-review", help="Creative Director now: review notes -> standing notes for the designers")
    sub.add_parser("backup", help="dated copy of the SQLite state in the private R2 bucket")
    sub.add_parser("sample", help="produce one piece now for review; never scheduled or posted").add_argument(
        "--kind", choices=["vertical", "carousel", "long_form"], default="vertical")
    pn = sub.add_parser("post-now", help="make one piece on a topic and publish it right away on all its platforms")
    # workflow inputs arrive as environment variables (never pasted into a shell command line)
    pn.add_argument("--kind", choices=["vertical", "carousel"], default=os.environ.get("TFS_KIND") or "carousel")
    pn.add_argument("--topic", default=os.environ.get("TFS_SAMPLE_TOPIC", ""))
    pn.add_argument("--note", default=os.environ.get("TFS_NOTE", ""), help="extra guidance for the editor and researcher")
    pn.add_argument("--look", choices=["", "atlas", "scenes"], default=(os.environ.get("TFS_LOOK") or "").strip().lower(),
                    help="a vertical's look (blank = the usual turn)")
    pn.add_argument("--here", action="store_true", help="make it in this process instead of queueing it for a run")
    sub.add_parser("publish-file", help="publish one approved, already-made video now (publish/<id> in R2)").add_argument(
        "--key", required=True)
    sub.add_parser("hold", help="stop posts that haven't gone live yet (one item, or all); never deletes").add_argument(
        "item_id", nargs="?", default="")
    nm = sub.add_parser("names", help="measure names read more than once in a piece; --try respellings; --apply "
                                      "SCENE=TEXT re-voices one line and re-queues the piece")
    nm.add_argument("item_id")
    nm.add_argument("--try", dest="tries", action="append", default=[])
    nm.add_argument("--apply", dest="applies", action="append", default=[])
    sub.add_parser("verify", help="check every configured credential works (prints names only, never secrets)")
    sub.add_parser("ig-check", help="read-only Instagram health check: token, link, quota, latest media (posts nothing)")
    sub.add_parser("telegram-setup", help="print the chat id(s) that messaged the bot; send a test message")
    for name in ("produce", "approve", "reject", "requeue"):
        sp = sub.add_parser(name)
        sp.add_argument("item_id")
    sub.add_parser("retry", help="re-queue a post (id), an item's held/failed posts (item id), or 'failed' = every failed post ahead; "
                   "checked:<id> = one that may have gone out, after a look at the platform"
                   ).add_argument("post_id")
    sub.add_parser("auth").add_argument("service", choices=["youtube"])
    pl = sub.add_parser("playlists", help="YouTube playlists: show scopes, playlists and every upload with its "
                                          "planned playlist; --apply also creates them and adds the videos")
    pl.add_argument("--apply", action="store_true")
    pl.add_argument("--delete-id", default="", help="delete this one playlist id (videos untouched); owner OK only")
    a = p.parse_args()

    match a.cmd:
        case "run":
            pipeline.cloud_run()
        case "tick":
            pipeline.tick()
        case "publish":
            pipeline.publish_due()
        case "scout":
            from .agents import trend_scout
            for t in trend_scout.run():
                print(f"{t['momentum_score']:>3}  [{t['pillar']}] {t['title']} — {t['predicted_peak']}")
        case "plan":
            print(pipeline.plan_upcoming())
        case "produce":
            pipeline.produce(a.item_id)
        case "approve":
            db.set_status(a.item_id, "approved", approved=True)
        case "reject":
            db.set_status(a.item_id, "skipped", "rejected by human")
        case "requeue":
            db.set_status(a.item_id, "planned")
        case "retry":
            from datetime import datetime

            from . import state
            from .config import now
            from .publish.unclear import MAYBE
            if state.enabled():
                state.pull()
            checked = a.post_id.startswith("checked:")   # someone looked at the platform and the post isn't there
            if checked:
                ids = [int(a.post_id.removeprefix("checked:"))]
            elif a.post_id == "failed":
                ids = [p["id"] for p in db.posts_with_status("failed") if datetime.fromisoformat(p["slot_at"]) > now()]
            elif a.post_id.isdigit():
                ids = [int(a.post_id)]
            else:                                    # an item id: its held (skipped) or failed posts go out again
                ids = [p["id"] for p in db.posts_for_item(a.post_id) if p["status"] in ("skipped", "failed")]
            maybe = {p["id"] for st in ("failed", "sending", "submitted", "published") for p in db.posts_with_status(st)
                     if st != "failed" or (p["error"] or "").startswith(MAYBE)}
            held = [] if checked else [pid for pid in ids if pid in maybe]
            ids = [pid for pid in ids if pid not in held]
            for pid in ids:
                db.retry_post(pid)
            if held:
                print(f"NOT re-queued, they are out or may be: {held}. Check the platform, and Post for "
                      "Me or YouTube Studio for one held for later; if a post is in neither, retry with checked:<post id>")
            print(f"re-queued posts: {ids}")
            if state.enabled():
                state.push()
        case "audit-carousels":
            from . import audit, state
            if state.enabled():
                state.pull()
            ids = a.items or os.environ.get("TFS_SAMPLE_TOPIC", "").split() or audit.recent_carousels()
            print("\n".join(audit.audit(ids)))
        case "creative-review":
            from . import state
            from .agents import creative
            if state.enabled():
                state.pull()
            result = creative.run(force=True)
            print(result.summary if result else "no reviewed pieces yet")
            if state.enabled():
                state.push()
        case "analyze":
            from .agents import analyst
            print(analyst.run().summary_markdown)
        case "telegram-setup":
            from .telegram_setup import run as tg
            tg()
        case "sample":
            from .sample import run as make_sample
            print(make_sample(a.kind))
        case "post-now":
            from . import post_now
            print(post_now.run(a.kind, a.topic, a.note, a.look) if a.here else post_now.request(a.kind, a.topic, a.note, a.look))
        case "publish-file":
            from .publish_file import run as publish_file
            publish_file(a.key)
        case "hold":
            from .hold import run as hold
            print("\n".join(hold("held by request", a.item_id)) or "nothing to hold")
        case "names":
            from .name_fix import run as names
            names(a.item_id, a.tries, a.applies)
        case "ig-check":
            from .ig_check import run as ig_check
            ig_check()
        case "verify":
            from .verify import run_all
            sys.exit(0 if run_all() else 1)
        case "backup":
            from . import state
            if not state.enabled():
                print("backup skipped: S3_BACKUP_BUCKET not configured")
                return
            state.daily_backup()
        case "auth":
            from .publish import youtube
            print("YOUTUBE_REFRESH_TOKEN=" + youtube.authorize())
        case "playlists":
            if a.delete_id:
                from .publish import youtube_playlists
                youtube_playlists.delete(a.delete_id)
                left = youtube_playlists.existing()
                print(f"deleted {a.delete_id}; playlists now: {', '.join(f'{t} ({i})' for t, i in left.items())}")
                sys.exit(0 if a.delete_id not in left.values() else 1)
            from .playlist_backfill import run as backfill
            sys.exit(backfill(apply=a.apply))
        case "status":
            from . import state
            if state.enabled():
                state.pull()
            for status in ("awaiting_approval", "planned", "approved", "scheduled", "failed", "skipped"):
                for it in db.items_with_status(status)[-15:]:
                    posts = {x["platform"]: x["status"] for x in db.posts_for_item(it["id"])}
                    print(f"{it['anchor_at'][:16]}  {status:<17} {it['id']:<22} "
                          f"{it['data'].get('title') or it['data'].get('working_title', '')[:60]}  "
                          f"{json.dumps(posts) if posts else ''}")
            for status in ("failed", "sending", "submitted", "published"):
                for post in db.posts_with_status(status)[-20:]:
                    print(f"  post {post['id']:>3} {post['item_id']:<18} {post['platform']:<18} {status:<9} "
                          f"{post['slot_at'][:16]}  {(post.get('error') or '')[:160]}")


if __name__ == "__main__":
    main()
