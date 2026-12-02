# Macademia

A social feed where only verified professional publishers post: YouTube channels, news sites, podcasts and professional Substacks.

- Live site: GitHub Pages for this repo.
- `build/fetch_feeds.py` pulls every publisher feed into `feed.json`. A GitHub Action runs it every 3 hours and redeploys.
- Add or remove publishers in the `PUBLISHERS` list at the top of `build/fetch_feeds.py`.
- AI summaries and chat use each viewer's own Anthropic API key, saved only in their browser (You → AI key).
