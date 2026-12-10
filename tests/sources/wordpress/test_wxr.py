from datetime import UTC, datetime
from pathlib import Path

import pytest

from revix_import.sources.wordpress.wxr import (
    Attachment,
    Export,
    PostRef,
    RefError,
    WxrError,
    parse_ref,
    read_export,
)

FIXTURE = Path(__file__).parents[2] / "fixtures" / "wordpress_export.xml"
WXR = (
    '<rss version="2.0" xmlns:wp="http://wordpress.org/export/1.2/">'
    "<channel>{link}{version}</channel></rss>"
)


@pytest.fixture(scope="module")
def export() -> Export:
    return read_export(FIXTURE)


def test_reads_the_site(export: Export) -> None:
    assert export.site.link == "https://blog.example"
    assert export.site.host == "blog.example"


def test_reads_a_published_post(export: Export) -> None:
    post = export.find(PostRef("id", "28"))

    assert post is not None
    assert post.post_id == 28
    assert post.title == "Third time\u2019s not the charm"
    assert post.link == "https://blog.example/2021/02/07/skull-mesa-again/"
    assert post.published_at == datetime(2021, 2, 7, 23, 4, tzinfo=UTC)
    assert post.tags == ("Cave Creek", "Hiking & walking")
    assert post.thumbnail_id == 80
    assert post.content.startswith("<!-- wp:paragraph -->\n<p>Third time")


def test_reads_attachments_with_their_alt_text(export: Export) -> None:
    assert export.attachments[77] == Attachment(
        77, "https://blog.example/wp-content/uploads/2021/09/creek-scaled.png", "A trickle of water"
    )
    assert export.attachments[76].alt is None
    assert set(export.attachments) == {76, 77, 80, 90}


@pytest.mark.parametrize(
    "ref",
    [
        PostRef("id", "28"),
        PostRef("slug", "skull-mesa-again"),
        PostRef("url", "https://blog.example/2021/02/07/skull-mesa-again/"),
        PostRef("url", "https://blog.example/2021/02/07/skull-mesa-again"),
        PostRef("url", "https://blog.example/?p=28"),
        PostRef("url", "http://blog.example/2021/02/07/skull-mesa-again/"),
    ],
)
def test_finds_a_post_by_id_slug_permalink_or_guid(export: Export, ref: PostRef) -> None:
    post = export.find(ref)

    assert post is not None
    assert post.post_id == 28


@pytest.mark.parametrize(
    "ref",
    [
        PostRef("id", "41"),  # draft
        PostRef("id", "42"),  # private
        PostRef("id", "43"),  # password-protected
        PostRef("id", "44"),  # a page
        PostRef("id", "76"),  # an attachment
        PostRef("id", "999"),
        PostRef("slug", "just-us"),
        PostRef("url", "https://other.example/2021/02/07/skull-mesa-again/"),
        PostRef("url", "https://blog.example/?p=41"),
        PostRef("slug", "no-such-post"),
        PostRef("url", "https://blog.example/no/such/post/"),
    ],
)
def test_finds_only_published_public_posts(export: Export, ref: PostRef) -> None:
    assert export.find(ref) is None


def test_lists_published_posts_newest_first(export: Export) -> None:
    assert export.post_refs() == [PostRef("id", "40"), PostRef("id", "28")]


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("28", PostRef("id", "28")),
        (" skull-mesa-again ", PostRef("slug", "skull-mesa-again")),
        ("https://blog.example/?p=28", PostRef("url", "https://blog.example/?p=28")),
        ("http://blog.example/x/", PostRef("url", "http://blog.example/x/")),
    ],
)
def test_parses_a_ref(text: str, ref: PostRef) -> None:
    assert parse_ref(text) == ref


@pytest.mark.parametrize("text", ["", "  ", "not a slug!", "ftp://blog.example/x"])
def test_refuses_what_isnt_a_post_ref(text: str) -> None:
    with pytest.raises(RefError, match="not a WordPress post id, slug, or URL"):
        parse_ref(text)


def test_refuses_a_file_that_isnt_a_wordpress_export(tmp_path: Path) -> None:
    for content in (
        "<rss><nope",
        "<rss version='2.0'></rss>",
        "<rss version='2.0'><channel></channel></rss>",
        WXR.format(link="", version="<wp:wxr_version>1.2</wp:wxr_version>"),
        WXR.format(link="<link>https://x.example</link>", version=""),
    ):
        path = tmp_path / "bad.xml"
        path.write_text(content)

        with pytest.raises(WxrError, match="not a WordPress export"):
            read_export(path)


def test_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(WxrError, match="can't read"):
        read_export(tmp_path / "missing.xml")


def test_refuses_entity_expansion(tmp_path: Path) -> None:
    path = tmp_path / "bomb.xml"
    path.write_text(
        '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
        "<rss><channel><link>https://x.example</link><title>&b;</title></channel></rss>"
    )

    with pytest.raises(WxrError, match="not a WordPress export"):
        read_export(path)
