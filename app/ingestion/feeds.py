"""Newswire + sector RSS feed URLs (§9.3) — dead feeds are a one-line fix here.

Canadian PR wires used by virtually all juniors, plus the operator-validated
sector feed.
"""

NEWSWIRE_FEEDS = [
    "https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/GlobeNewswire%20-%20News%20about%20Public%20Companies",
    "https://www.newsfilecorp.com/rss/?op=headlines",
    "https://www.newswire.ca/rss/news-releases-list.rss",  # CNW
]

SECTOR_FEEDS = [
    "https://resourceclips.ca/feed/",
]
