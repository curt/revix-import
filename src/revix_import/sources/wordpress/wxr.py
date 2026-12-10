"""Reads a WordPress export (WXR) file: the site, its posts, and its attachments.

Only published, public posts can be found; drafts, private and
password-protected posts, and pages are not importable.
"""

import html
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import parse

NS = {
    "wp": "http://wordpress.org/export/1.2/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}
SLUG = re.compile(r"^[a-z0-9][a-z0-9_%-]*$")


class WxrError(Exception):
    """The file can't be read as a WordPress export."""


class RefError(ValueError):
    """Text that doesn't name a WordPress post."""


@dataclass(frozen=True)
class Site:
    link: str

    @property
    def host(self) -> str:
        return urlsplit(self.link).hostname or ""


@dataclass(frozen=True)
class Attachment:
    post_id: int
    url: str
    alt: str | None


@dataclass(frozen=True)
class WpPost:
    post_id: int
    title: str
    slug: str
    link: str
    published_at: datetime | None
    content: str
    tags: tuple[str, ...]
    thumbnail_id: int | None
    importable: bool


@dataclass(frozen=True)
class PostRef:
    kind: Literal["id", "slug", "url"]
    value: str


@dataclass(frozen=True)
class Export:
    site: Site
    posts: dict[int, WpPost]
    attachments: dict[int, Attachment]

    def find(self, ref: PostRef) -> WpPost | None:
        post = self.lookup(ref)
        return post if post is not None and post.importable else None

    def lookup(self, ref: PostRef) -> WpPost | None:
        match ref.kind:
            case "id":
                return self.posts.get(int(ref.value))
            case "slug":
                return next((p for p in self.posts.values() if p.slug == ref.value), None)
            case _:  # "url"
                return self.lookup_url(ref.value)

    def lookup_url(self, url: str) -> WpPost | None:
        parts = urlsplit(url)
        if parts.hostname != self.site.host:
            return None
        [post_id] = parse_qs(parts.query).get("p", [""])
        if post_id.isdigit():
            return self.posts.get(int(post_id))
        path = parts.path.rstrip("/")
        return next(
            (p for p in self.posts.values() if urlsplit(p.link).path.rstrip("/") == path), None
        )

    def post_refs(self) -> list[PostRef]:
        """Every importable post, newest first."""
        posts = [p for p in self.posts.values() if p.importable and p.published_at]
        posts.sort(key=lambda p: (p.published_at, p.post_id), reverse=True)
        return [PostRef("id", str(p.post_id)) for p in posts]


def parse_ref(text: str) -> PostRef:
    text = text.strip()
    if text.isdigit():
        return PostRef("id", text)
    if urlsplit(text).scheme in ("http", "https") and urlsplit(text).hostname:
        return PostRef("url", text)
    if SLUG.match(text):
        return PostRef("slug", text)
    raise RefError(f"{text!r} is not a WordPress post id, slug, or URL")


def read_export(path: Path) -> Export:
    try:
        root = parse(path).getroot()
    except OSError as error:
        raise WxrError(f"can't read {path}: {error}") from error
    except (ParseError, DefusedXmlException) as error:
        raise WxrError(f"{path} is not a WordPress export: {error}") from error

    channel = root.find("channel")
    link = channel.findtext("link", "").strip() if channel is not None else ""
    if channel is None or not link or channel.find("wp:wxr_version", NS) is None:
        raise WxrError(f"{path} is not a WordPress export")

    items = channel.findall("item")
    return Export(
        site=Site(link.rstrip("/")),
        posts={p.post_id: p for p in (read_post(i) for i in items if kind(i) == "post")},
        attachments={
            a.post_id: a for a in (read_attachment(i) for i in items if kind(i) == "attachment")
        },
    )


def kind(item: Element) -> str:
    return text(item, "wp:post_type")


def read_post(item: Element) -> WpPost:
    published_at = gmt(text(item, "wp:post_date_gmt"))
    meta = postmeta(item)
    thumbnail = meta.get("_thumbnail_id", "")
    return WpPost(
        post_id=int(text(item, "wp:post_id")),
        title=html.unescape(text(item, "title")),
        slug=text(item, "wp:post_name"),
        link=text(item, "link"),
        published_at=published_at,
        content=text(item, "content:encoded"),
        tags=tuple(
            html.unescape((c.text or "").strip())
            for c in item.findall("category")
            if c.get("domain") == "post_tag"
        ),
        thumbnail_id=int(thumbnail) if thumbnail.isdigit() else None,
        importable=(
            text(item, "wp:status") == "publish"
            and not text(item, "wp:post_password")
            and published_at is not None
        ),
    )


def read_attachment(item: Element) -> Attachment:
    alt = postmeta(item).get("_wp_attachment_image_alt", "").strip()
    return Attachment(int(text(item, "wp:post_id")), text(item, "wp:attachment_url"), alt or None)


def postmeta(item: Element) -> dict[str, str]:
    return {
        text(meta, "wp:meta_key"): text(meta, "wp:meta_value")
        for meta in item.findall("wp:postmeta", NS)
    }


def text(item: Element, path: str) -> str:
    return (item.findtext(path, "", NS) or "").strip()


def gmt(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except ValueError:  # drafts carry 0000-00-00 00:00:00
        return None
