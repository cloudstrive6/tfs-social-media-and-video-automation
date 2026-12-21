# One-off publish requests (see src/tfs/publish_file.py). Each file is committed only after the owner approves the post in chat.

A post for later: commit it to scheduled/<id>.json with an "at" time (UTC offset). The cloud timer .github/workflows/publish-due.yml
posts it within about 15 minutes of that time and moves it to scheduled/done/ (see scripts/publish_due.py). Nothing depends on a home PC.
