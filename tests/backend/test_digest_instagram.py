"""Offline tests for the digest Instagram collector.

FIXTURE NOTE: tests/backend/fixtures/digest_instagram.json is SYNTHETIC.  The
Apify account refused the live run (HTTP 403 "Too many outstanding invoices"),
so the items were hand-built in the shape the apify/instagram-api-scraper rows
have in this repo (ownerUsername, shortCode, url, caption, timestamp,
likesCount, commentsCount, type, displayUrl, error/errorDescription).
"""
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from backend.digest.collectors import CollectorError
from backend.digest.collectors import instagram as ig

FIXTURE = Path(__file__).parent / "fixtures" / "digest_instagram.json"
NOW = datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def items():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_parse_posts_shape_and_order(items):
    posts = ig.parse_posts(items, NOW, max_age_days=5)
    assert [p["url"].split("/")[-2] for p in posts] == ["SYN004", "SYN001", "SYN005", "SYN002", "SYN006"]
    first = posts[0]
    assert set(first) == {"handle", "url", "caption", "posted_at", "likes", "comments", "is_video", "image_url"}
    assert first["handle"] == "newinbarcelona"
    assert first["likes"] is None            # -1 (hidden) -> None
    assert first["comments"] == 5
    assert datetime.fromisoformat(first["posted_at"]).utcoffset() is not None
    assert posts[3]["is_video"] is True and posts[3]["url"].endswith("SYN002/")
    assert posts[-1]["handle"] == "sala_apolo"   # "+0100" offset parsed
    assert posts[1]["image_url"].startswith("https://")
    stamps = [p["posted_at"] for p in posts]
    assert stamps == sorted(stamps, reverse=True)


def test_age_cutoff(items):
    short = ig.parse_posts(items, NOW, max_age_days=2)
    assert {p["url"].split("/")[-2] for p in short} == {"SYN004", "SYN001", "SYN005"}
    assert all("SYN003" not in p["url"] for p in ig.parse_posts(items, NOW, max_age_days=5))
    assert any("SYN003" in p["url"] for p in ig.parse_posts(items, NOW, max_age_days=30))


def test_error_and_undated_rows_dropped(items):
    posts = ig.parse_posts(items, NOW, max_age_days=365)
    urls = " ".join(p["url"] for p in posts)
    assert "SYN007" not in urls                       # no timestamp
    assert all(p["handle"] and p["caption"] is not None for p in posts)
    assert len(posts) == 6


def test_empty_token_raises():
    async def run(token):
        async with httpx.AsyncClient() as client:
            await ig.collect_posts("barcelona", client, token)
    for token in ("", "   ", None):
        with pytest.raises(CollectorError, match="no Apify token configured"):
            asyncio.run(run(token))


def test_http_errors_map_to_collector_error():
    cases = [
        (401, {"error": {"type": "user-or-token-not-found", "message": "x"}}, "token"),
        (402, {"error": {"type": "payment-required", "message": "x"}}, "usage limit"),
        (403, {"error": {"type": "platform-feature-disabled", "message": "Too many outstanding invoices"}}, "blocked"),
    ]
    for status, body, word in cases:
        def handler(request, status=status, body=body):
            assert request.headers["authorization"] == "Bearer tok"
            assert "tok" not in str(request.url)
            return httpx.Response(status, json=body)

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await ig.collect_posts("barcelona", client, "tok", handles=["sala_apolo"])
        with pytest.raises(CollectorError, match=word):
            asyncio.run(run())


def test_collect_posts_with_mock_transport(items):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json=items)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await ig.collect_posts("barcelona", client, "tok", handles=["@Sala_Apolo"], per_account=2, max_age_days=3650)
    posts = asyncio.run(run())
    assert seen["body"]["resultsLimit"] == 2
    assert seen["body"]["directUrls"] == ["https://www.instagram.com/sala_apolo/"]
    assert seen["body"]["resultsType"] == "posts"
    assert len(posts) == 6


def test_barcelona_handles_clean():
    handles = ig.CITY_HANDLES["barcelona"]
    assert handles
    for h in handles:
        assert h == h.lower() and "@" not in h and h.strip() == h and " " not in h
    assert len(handles) == len(set(handles))
    assert not set(handles) & set(ig.CANDIDATE_HANDLES["barcelona"])


# ───────────── stories ─────────────
# Hand-built rows in the two shapes parse_stories accepts: camelCase, and the raw
# Instagram API names the stories actor returned in a live run on 2026-11-14.

STORY_ITEMS = [
    {"username": "PlanesEnBarcelona", "id": "111_999", "timestamp": "2026-11-12T08:00:00Z",
     "displayUrl": "https://cdn.example/a.jpg", "caption": "Mercat de Nadal avui 18h"},
    {"user": {"username": "barcelonasecreta"}, "pk": "222", "taken_at": 1794470400,   # 2026-11-12 08:00 UTC
     "image_versions2": {"candidates": [{"url": "https://cdn.example/b.jpg"}]}, "video_versions": [{"url": "x"}],
     "story_link_stickers": [{"story_link": {"url": "https://l.instagram.com/?u=https%3A%2F%2Fexample.com%2Fplan%3Futm%3D1&e=x"}}]},
    {"username": "sala_apolo", "id": "333", "timestamp": "2026-11-09T08:00:00Z", "displayUrl": "https://cdn.example/old.jpg"},
    {"username": "sala_apolo", "id": "444", "displayUrl": "https://cdn.example/undated.jpg"},
    {"username": "sala_apolo", "id": "555"},                                      # no image
    {"error": "not_found", "username": "ghost"},
    {"username": "planesenbarcelona", "id": "111_999", "displayUrl": "https://cdn.example/a.jpg"},   # duplicate
]


def test_parse_stories():
    stories = ig.parse_stories(STORY_ITEMS, NOW)
    assert {s["handle"] for s in stories} == {"planesenbarcelona", "barcelonasecreta", "sala_apolo"}
    assert len(stories) == 3 and all(s["kind"] == "story" and s["likes"] is None for s in stories)
    by = {s["handle"]: s for s in stories}
    assert by["planesenbarcelona"]["url"] == "https://www.instagram.com/stories/planesenbarcelona/111/"
    assert by["planesenbarcelona"]["caption"] == "Mercat de Nadal avui 18h"
    assert by["barcelonasecreta"]["caption"] == "link: https://example.com/plan"
    assert by["barcelonasecreta"]["is_video"] is True and by["barcelonasecreta"]["image_url"].endswith("b.jpg")
    assert by["sala_apolo"]["image_url"].endswith("undated.jpg")       # expired one dropped, undated kept


def test_parse_stories_caps_per_account():
    rows = [{"username": "a", "id": str(i), "displayUrl": "https://cdn.example/%d.jpg" % i} for i in range(9)]
    assert len(ig.parse_stories(rows, NOW, per_account=5)) == 5


def test_collect_stories_and_download(tmp_path):
    seen = {}

    def handler(request):
        if request.url.host == "api.apify.com":
            seen["url"] = str(request.url)
            body = json.loads(request.content)
            seen.setdefault("bodies", []).append(body)
            if body["usernames"] == ["crashes"]:
                return httpx.Response(400, json={"error": {"type": "run-failed", "message": "Actor run did not succeed"}})
            return httpx.Response(201, json=STORY_ITEMS)
        if request.url.path.endswith("b.jpg"):
            return httpx.Response(403)
        return httpx.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            stories = await ig.collect_stories("barcelona", client, "tok", handles=["@PlanesEnBarcelona", "crashes"])
            saved = await ig.download_story_images(stories, client, str(tmp_path / "stories"))
            return stories, saved
    stories, saved = asyncio.run(run())
    assert "muhammetakkurtt~instagram-scraper" in seen["url"] and "tok" not in seen["url"]
    assert seen["bodies"] == [{"usernames": ["planesenbarcelona"], "resultsType": "stories"},
                              {"usernames": ["crashes"], "resultsType": "stories"}]     # one run per handle
    assert saved == 2
    paths = [s.get("image_path") for s in stories]
    assert sum(p is not None for p in paths) == 2 and all(Path(p).read_bytes() for p in paths if p)


def test_collect_stories_raises_when_every_handle_fails():
    def handler(request):
        return httpx.Response(402, json={"error": {"type": "payment-required", "message": "x"}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await ig.collect_stories("barcelona", client, "tok", handles=["a", "b"])
    with pytest.raises(CollectorError, match="usage limit"):
        asyncio.run(run())


def test_buenos_aires_handle_lists_are_clean_and_consistent():
    handles = ig.CITY_HANDLES["buenos-aires"]
    everything = handles + ig.CANDIDATE_HANDLES["buenos-aires"]
    assert len(everything) == len(set(everything))              # no duplicates, no overlap
    for h in everything:
        assert h == h.strip().lower() and "@" not in h and " " not in h
    assert set(ig.GUIDE_HANDLES["buenos-aires"]) <= set(handles)
    assert set(ig.STORY_HANDLES["buenos-aires"]) <= set(handles)
    # look-alikes named in the source list must never be scraped
    assert not {"niceto.club", "niceto_club", "passline.pa", "movistararena", "fiestabresh"} & set(everything)
    # the kinds Gavin ruled out stay out of the default list
    assert not {"mateclubdeconversacion", "spanglishba", "paseosconchicos"} & set(handles)


def test_long_handle_lists_are_fetched_in_batches_and_survive_one_failed_batch():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if any("h00" in u for u in body["directUrls"]):
            return httpx.Response(402, json={"error": {"type": "x", "message": "usage limit"}})
        return httpx.Response(200, json=[])

    handles = ["h%02d" % i for i in range(40)]

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await ig.collect_posts("buenos-aires", client, "tok", handles=handles)

    assert asyncio.run(run()) == []
    assert [len(c["directUrls"]) for c in calls] == [16, 16, 8]
    assert all(c["resultsLimit"] == 3 for c in calls)           # long list: fewer posts each
    assert sorted(u for c in calls for u in c["directUrls"]) == sorted(ig._profile_url(h) for h in handles)


def test_stories_are_read_only_for_the_story_accounts_of_a_long_list():
    seen = []

    def handler(request):
        seen.extend(json.loads(request.content)["usernames"])
        return httpx.Response(200, json=[])

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await ig.collect_stories("buenos-aires", client, "tok")

    assert asyncio.run(run()) == []
    assert sorted(seen) == sorted(ig.STORY_HANDLES["buenos-aires"])
