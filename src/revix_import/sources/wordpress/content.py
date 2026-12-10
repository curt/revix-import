"""Turns a post's Gutenberg HTML into Markdown for Revix. Pure: no file or network.

Each photo becomes `![alt](attachment:<id>)` alone in its paragraph, which Revix
shows inline. Map shortcodes become the post's location or are reported; so are
reusable blocks and photos that aren't the site's own attachments.
"""

import re
import shlex
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag
from markdownify import markdownify

from revix_import.sources.wordpress.wxr import Attachment, Site

type Note = tuple[str, str, str]

SHORTCODE_BLOCK = re.compile(r"<!-- wp:shortcode -->(.*?)<!-- /wp:shortcode -->", re.S)
SHORTCODE = re.compile(r"\[([a-z][a-z0-9_-]*)([^\]]*)\]")
REUSABLE_BLOCK = re.compile(r'<!-- wp:block \{"ref":(\d+)\} /-->')
WP_IMAGE_CLASS = re.compile(r"^wp-image-(\d+)$")
# A resized or scaled copy: name-1024x768.jpg, name-scaled.jpg.
SIZED = re.compile(r"-(?:\d+x\d+|scaled)(?=\.[A-Za-z0-9]+$)")
PLACEHOLDER = "RVXIMAGE{}RVX"


@dataclass(frozen=True)
class InlineImage:
    attachment: Attachment
    alt: str | None
    caption: str | None
    caption_text: str  # the caption without markup, for deriving ids


@dataclass(frozen=True)
class Location:
    lat: float
    lon: float


@dataclass(frozen=True)
class Converted:
    markdown: str
    images: tuple[InlineImage, ...]
    location: Location | None
    notes: tuple[Note, ...]


def convert(
    html: str,
    site: Site,
    attachments: Mapping[int, Attachment],
    image_id: Callable[[InlineImage], str],
    refused: Callable[[Attachment], str | None] = lambda _: None,
) -> Converted:
    """`refused` says why an attachment can't be sent, if it can't; its photo
    becomes its alt text and an image note."""
    notes: list[Note] = []
    html, location = take_shortcodes(html, notes)
    html = take_reusable_blocks(html, notes)

    # markdownify drops HTML comments, Gutenberg's block markers among them.
    soup = BeautifulSoup(html, "html.parser")
    absolutize_links(soup, site)

    images: list[InlineImage] = []
    for img in soup.find_all("img"):
        place_image(soup, img, site, attachments, refused, images, notes)

    markdown = to_markdown(str(soup))
    for index, image in enumerate(images):
        line = f"![{escape_alt(image.alt or '')}](attachment:{image_id(image)})"
        markdown = markdown.replace(PLACEHOLDER.format(index), line)

    return Converted(markdown, tuple(images), location, tuple(notes))


def take_shortcodes(html: str, notes: list[Note]) -> tuple[str, Location | None]:
    location: Location | None = None

    def take(match: re.Match[str]) -> str:
        nonlocal location
        codes = [(name, attributes(rest)) for name, rest in SHORTCODE.findall(match.group(1))]
        found = marker_location(codes)
        if found is not None:
            location = location or found
        else:
            notes.append(shortcode_note(codes))
        return ""

    return SHORTCODE_BLOCK.sub(take, html), location


def attributes(text: str) -> dict[str, str]:
    try:
        parts = shlex.split(text)
    except ValueError:  # unbalanced quotes
        parts = text.split()
    pairs = (part.partition("=") for part in parts)
    return {name: value for name, _, value in pairs}


def marker_location(codes: list[tuple[str, dict[str, str]]]) -> Location | None:
    """A marker's coordinates, or its map's; a map without a marker isn't a location."""
    markers = [attrs for name, attrs in codes if name == "leaflet-marker"]
    if not markers:
        return None
    maps = [attrs for name, attrs in codes if name == "leaflet-map"]
    return next(filter(None, (coordinates(attrs) for attrs in [*markers, *maps])), None)


def coordinates(attrs: dict[str, str]) -> Location | None:
    try:
        return Location(float(attrs["lat"]), float(attrs["lng"]))
    except KeyError, ValueError:
        return None


def shortcode_note(codes: list[tuple[str, dict[str, str]]]) -> Note:
    for name, attrs in codes:
        if name == "leaflet-gpx":
            return ("gpx", attrs.get("src", ""), "GPX track")
    for name, attrs in codes:
        if name == "leaflet-marker" and "address" in attrs:
            return ("map", attrs["address"], "placed by address, not coordinates")
    return ("shortcode", codes[0][0] if codes else "", "not supported")


def take_reusable_blocks(html: str, notes: list[Note]) -> str:
    def take(match: re.Match[str]) -> str:
        notes.append(("block", match.group(1), "reusable block"))
        return ""

    return REUSABLE_BLOCK.sub(take, html)


def absolutize_links(soup: BeautifulSoup, site: Site) -> None:
    for link in soup.find_all("a", href=True):
        link["href"] = urljoin(site.link + "/", str(link["href"]))


def place_image(
    soup: BeautifulSoup,
    img: Tag,
    site: Site,
    attachments: Mapping[int, Attachment],
    refused: Callable[[Attachment], str | None],
    images: list[InlineImage],
    notes: list[Note],
) -> None:
    figure = img.find_parent("figure")
    container = figure if figure is not None else img
    src = str(img.get("src", ""))
    alt = blank(str(img.get("alt", "")))
    attachment = find_attachment(img, src, site, attachments)

    reason = refused(attachment) if attachment is not None else None
    replacement = soup.new_tag("p")
    if attachment is None:
        notes.append(("image", src, "not an attachment of this site"))
        replacement.string = alt or ""
    elif reason is not None:
        notes.append(("image", str(attachment.post_id), reason))
        replacement.string = alt or attachment.alt or ""
    else:
        caption_tag = figure.find("figcaption") if figure is not None else None
        caption, caption_text = captions(caption_tag)
        images.append(InlineImage(attachment, alt or attachment.alt, caption, caption_text))
        replacement.string = PLACEHOLDER.format(len(images) - 1)
    container.replace_with(replacement)


def find_attachment(
    img: Tag, src: str, site: Site, attachments: Mapping[int, Attachment]
) -> Attachment | None:
    for name in img.get_attribute_list("class"):
        match = WP_IMAGE_CLASS.match(name or "")
        if match and int(match.group(1)) in attachments:
            return attachments[int(match.group(1))]
    if urlsplit(src).hostname != site.host:
        return None
    original = SIZED.sub("", src)
    return next(
        (a for a in attachments.values() if SIZED.sub("", a.url) == original),
        None,
    )


def captions(tag: Tag | None) -> tuple[str | None, str]:
    if tag is None:
        return None, ""
    text = " ".join(tag.get_text().split())
    return blank(" ".join(to_markdown(tag.decode_contents()).split())), text


def to_markdown(html: str) -> str:
    markdown = markdownify(html, heading_style="ATX", bullets="-")
    return re.sub(r"\n{3,}", "\n\n", markdown).strip()


def escape_alt(alt: str) -> str:
    return re.sub(r"([\\\[\]])", r"\\\1", alt)


def blank(text: str) -> str | None:
    return text if text.strip() else None
