import json
from unittest.mock import patch

from signal_hub.tpulse_profiles import (
    PROFILE_BASE,
    _post_id_from_href,
    discover_public_authors,
)


def _feed_html():
    state = {
        "stores": {
            "seoSsrData": {
                "pulseGetMainPage": {
                    "feed": {
                        "isError": False,
                        "data": {
                            "items": [
                                {"discriminator": "post", "owner": {
                                    "nickname": "author_one", "displayName": "Author One"
                                }},
                                {"discriminator": "post", "owner": {
                                    "nickname": "author_one", "displayName": "Author One"
                                }},
                                {"discriminator": "post", "owner": {
                                    "nickname": "author_two", "displayName": "Author Two"
                                }},
                                {"discriminator": "post", "owner": {
                                    "nickname": "closed_channel", "displayName": "Closed"
                                }},
                            ],
                            "hasNext": False,
                            "nextCursor": None,
                        },
                    }
                }
            }
        }
    }
    return (
        '<html><script id="__TRAMVAI_STATE__" type="application/json">'
        + json.dumps(state)
        + "</script></html>"
    )


class FakeResponse:
    status_code = 200
    url = "https://www.tbank-online.com/invest/pulse/"
    headers = {"Content-Type": "text/html"}

    def __init__(self, content):
        self.content = content.encode("utf-8")

    def raise_for_status(self):
        return None


def test_discover_public_authors_deduplicates_and_limits_profiles():
    with patch(
        "signal_hub.tpulse_profiles.requests.get",
        return_value=FakeResponse(_feed_html()),
    ):
        authors = discover_public_authors(limit=2)

    assert [item["nickname"] for item in authors] == ["author_one", "author_two"]
    assert authors[0]["author"] == "Author One"
    assert authors[0]["profile_url"] == PROFILE_BASE + "author_one/"


def test_post_id_extraction_accepts_only_matching_public_profile_paths():
    assert _post_id_from_href(
        "https://www.tbank-online.com/invest/social/profile/author_one/post-123/",
        "author_one",
    ) == "post-123"
    assert _post_id_from_href(
        "https://www.tbank-online.com/invest/social/profile/author_two/post-123/",
        "author_one",
    ) is None
    assert _post_id_from_href(
        "https://www.tbank-online.com/invest/pulse/closed_channel/private/",
        "author_one",
    ) is None
