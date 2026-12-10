from pathlib import Path

import pytest

from revix_import.core.payloads import PostPayload
from revix_import.sources.wordpress.mapper import post_id
from revix_import.sources.wordpress.runner import WordpressSource
from revix_import.sources.wordpress.wxr import PostRef, read_export

FIXTURE = Path(__file__).parents[2] / "fixtures" / "wordpress_export.xml"


@pytest.fixture(scope="module")
def source() -> WordpressSource:
    return WordpressSource(read_export(FIXTURE), "America/Chicago")


def test_maps_a_post_by_ref(source: WordpressSource) -> None:
    item = source.item("post", PostRef("slug", "bear-mountain"))

    assert item.id == post_id("blog.example", 40)
    assert isinstance(item.payload, PostPayload)
    assert item.payload.published_tz == "America/Chicago"


def test_a_missing_or_unpublished_post_is_not_found(source: WordpressSource) -> None:
    for ref in (PostRef("id", "41"), PostRef("url", "https://other.example/?p=28")):
        with pytest.raises(LookupError, match=r"^not found, or not published$"):
            source.item("post", ref)


def test_lists_posts_newest_first_and_labels_them(source: WordpressSource) -> None:
    assert source.refs("post") == [PostRef("id", "40"), PostRef("id", "28")]
    assert source.label(PostRef("url", "https://blog.example/?p=28")) == (
        "https://blog.example/?p=28"
    )
    assert source.name == "wordpress"
