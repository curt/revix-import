from revix_import.sources.wordpress.content import Converted, InlineImage, Location, convert
from revix_import.sources.wordpress.wxr import Attachment, Site

SITE = Site("https://blog.example")
MESA = Attachment(76, "https://blog.example/wp-content/uploads/2021/09/mesa.jpg", None)
CREEK = Attachment(
    77, "https://blog.example/wp-content/uploads/2021/09/creek-scaled.png", "Water in a creek"
)
ATTACHMENTS = {76: MESA, 77: CREEK}


def image_id(image: InlineImage) -> str:
    return f"ID{image.attachment.post_id}x{len(image.caption or '')}"


def md(html: str) -> Converted:
    return convert(html, SITE, ATTACHMENTS, image_id)


def figure(attachment_id: int, src: str, alt: str = "", caption: str | None = None) -> str:
    figcaption = f"<figcaption>{caption}</figcaption>" if caption is not None else ""
    return (
        f'<!-- wp:image {{"id":{attachment_id},"sizeSlug":"large"}} -->\n'
        f'<figure class="wp-block-image size-large"><img src="{src}" alt="{alt}" '
        f'class="wp-image-{attachment_id}"/>{figcaption}</figure>\n'
        "<!-- /wp:image -->"
    )


def paragraph(html: str) -> str:
    return f"<!-- wp:paragraph -->\n<p>{html}</p>\n<!-- /wp:paragraph -->"


def test_turns_paragraphs_links_and_emphasis_into_markdown() -> None:
    html = "\n\n".join(
        [
            paragraph('One <a href="https://elsewhere.example/x">link</a> and <em>stress</em>.'),
            paragraph("Two, with 2*3 and snake_case."),
        ]
    )

    assert md(html).markdown == (
        "One [link](https://elsewhere.example/x) and *stress*.\n\nTwo, with 2\\*3 and snake\\_case."
    )


def test_makes_relative_links_absolute_against_the_site() -> None:
    html = paragraph('See <a href="/2021/01/30/defeat/">last week</a>.')

    assert md(html).markdown == "See [last week](https://blog.example/2021/01/30/defeat/)."


def test_drops_the_more_marker_and_block_comments() -> None:
    html = "\n\n".join(
        [
            paragraph("Before"),
            "<!-- wp:more -->\n<!--more-->\n<!-- /wp:more -->",
            paragraph("After"),
        ]
    )

    converted = md(html)

    assert converted.markdown == "Before\n\nAfter"
    assert converted.notes == ()


def test_keeps_headings_lists_quotes_and_tables() -> None:
    html = (
        '<!-- wp:heading -->\n<h2 class="wp-block-heading">Getting there</h2>\n<!-- /wp:heading -->'
        "\n\n<ul><li>Water</li><li>Poles</li></ul>"
        "\n\n<blockquote><p>Never again.</p></blockquote>"
        '\n\n<figure class="wp-block-table"><table><thead><tr><th>Day</th><th>Miles</th></tr>'
        "</thead><tbody><tr><td>Sat</td><td>12</td></tr></tbody></table></figure>"
    )

    assert md(html).markdown == (
        "## Getting there\n\n"
        "- Water\n- Poles\n\n"
        "> Never again.\n\n"
        "| Day | Miles |\n| --- | --- |\n| Sat | 12 |"
    )


def test_puts_each_photo_on_its_own_line_where_it_was() -> None:
    html = "\n\n".join(
        [
            paragraph("Before"),
            figure(
                76,
                "https://blog.example/wp-content/uploads/2021/09/mesa-1024x768.jpg",
                alt="The [far] mesa",
                caption='Dawn, <a href="/about/">us</a> &amp; <em>it</em>',
            ),
            paragraph("After"),
        ]
    )

    converted = md(html)

    caption = "Dawn, [us](https://blog.example/about/) & *it*"
    assert converted.images == (InlineImage(MESA, "The [far] mesa", caption, "Dawn, us & it"),)
    assert converted.markdown == (
        f"Before\n\n![The \\[far\\] mesa](attachment:ID76x{len(caption)})\n\nAfter"
    )


def test_falls_back_to_the_attachments_alt_text() -> None:
    converted = md(figure(77, CREEK.url))

    assert converted.images == (InlineImage(CREEK, "Water in a creek", None, ""),)
    assert md(figure(76, MESA.url, alt=" ")).images == (InlineImage(MESA, None, None, ""),)
    assert converted.markdown == "![Water in a creek](attachment:ID77x0)"


def test_finds_the_attachment_by_its_sized_file_when_the_class_is_missing() -> None:
    html = (
        '<figure class="wp-block-image"><img src="https://blog.example/wp-content/uploads/'
        '2021/09/creek-1024x768.png" alt=""/></figure>'
    )

    assert md(html).images[0].attachment == CREEK


def test_leaves_out_a_photo_that_isnt_an_attachment_of_the_site() -> None:
    html = figure(99, "https://cdn.example/elsewhere.jpg", alt="A photo from elsewhere")

    converted = md(html)

    assert converted.images == ()
    assert converted.markdown == "A photo from elsewhere"
    assert converted.notes == (
        ("image", "https://cdn.example/elsewhere.jpg", "not an attachment of this site"),
    )


def test_a_map_with_a_marker_becomes_the_location() -> None:
    html = (
        paragraph("Start")
        + "\n\n<!-- wp:shortcode -->\n[leaflet-map lat=33.914684 lng=-111.9169994]\n"
        "[leaflet-marker]\n<!-- /wp:shortcode -->\n\n" + paragraph("End")
    )

    converted = md(html)

    assert converted.location == Location(33.914684, -111.9169994)
    assert converted.markdown == "Start\n\nEnd"
    assert converted.notes == ()


def test_reports_a_gpx_track_and_other_shortcodes() -> None:
    html = (
        '<!-- wp:shortcode -->\n[leaflet-map fitbounds]\n[leaflet-gpx src="https://blog.example/'
        'wp-content/uploads/2021/09/hike.gpx" color=red]\n<!-- /wp:shortcode -->\n\n'
        "<!-- wp:shortcode -->\n[leaflet-map lat=1 lng=2]\n<!-- /wp:shortcode -->\n\n"
        "<!-- wp:shortcode -->\n[contact-form]\n<!-- /wp:shortcode -->"
    )

    converted = md(html)

    assert converted.location is None
    assert converted.markdown == ""
    assert converted.notes == (
        ("gpx", "https://blog.example/wp-content/uploads/2021/09/hike.gpx", "GPX track"),
        ("shortcode", "leaflet-map", "not supported"),
        ("shortcode", "contact-form", "not supported"),
    )


def test_reports_a_reusable_block() -> None:
    converted = md('<!-- wp:block {"ref":72} /-->\n\n' + paragraph("Text"))

    assert converted.markdown == "Text"
    assert converted.notes == (("block", "72", "reusable block"),)


def test_keeps_square_brackets_in_prose() -> None:
    assert md(paragraph("A [sic] remark")).markdown == "A [sic] remark"


def test_survives_a_shortcode_with_unbalanced_quotes() -> None:
    html = (
        "<!-- wp:shortcode -->\n[leaflet-map address=\"Joe's Diner lat=1 lng=2]\n"
        "[leaflet-marker]\n<!-- /wp:shortcode -->"
    )

    converted = md(html)

    assert converted.location == Location(1.0, 2.0)


def test_a_refused_attachment_becomes_its_alt_text_and_a_note() -> None:
    converted = convert(
        figure(77, CREEK.url), SITE, ATTACHMENTS, image_id, refused=lambda a: "too big"
    )

    assert converted.images == ()
    assert converted.markdown == "Water in a creek"
    assert converted.notes == (("image", "77", "too big"),)


def test_a_marker_without_usable_coordinates_is_reported() -> None:
    html = (
        "<!-- wp:shortcode -->\n[leaflet-marker]\n[leaflet-map lat=north lng=2]\n"
        "<!-- /wp:shortcode -->"
    )

    converted = md(html)

    assert converted.location is None
    assert converted.notes == (("shortcode", "leaflet-marker", "not supported"),)


def test_a_marker_placed_by_address_is_reported() -> None:
    html = (
        '<!-- wp:shortcode -->\n[leaflet-map address="Montpellier, France"]\n'
        '[leaflet-marker address="Promenade du Peyrou, Montpellier"]\n'
        "<!-- /wp:shortcode -->"
    )

    converted = md(html)

    assert converted.location is None
    assert converted.notes == (
        ("map", "Promenade du Peyrou, Montpellier", "placed by address, not coordinates"),
    )


def test_a_markers_own_coordinates_win() -> None:
    html = (
        "<!-- wp:shortcode -->\n[leaflet-map lat=1 lng=2 fitbounds]\n"
        "[leaflet-marker lat=33.43441 lng=-112.01107]\n<!-- /wp:shortcode -->"
    )

    assert md(html).location == Location(33.43441, -112.01107)


def test_a_photo_inside_a_paragraph_keeps_the_text_around_it() -> None:
    html = paragraph(
        'Before <img src="https://blog.example/wp-content/uploads/2021/09/mesa-300x200.jpg" '
        'class="wp-image-76"> after'
    )

    converted = md(html)

    assert converted.images == (InlineImage(MESA, None, None, ""),)
    assert converted.markdown == "Before\n\n![](attachment:ID76x0)\n\nafter"


def test_a_site_photo_without_an_attachment_and_without_alt_leaves_nothing() -> None:
    html = '<figure><img src="https://blog.example/wp-content/uploads/gone.jpg"></figure>'

    converted = md(html)

    assert converted.markdown == ""
    assert converted.notes == (
        (
            "image",
            "https://blog.example/wp-content/uploads/gone.jpg",
            "not an attachment of this site",
        ),
    )


def test_a_refused_attachment_without_alt_leaves_nothing() -> None:
    converted = convert(figure(76, MESA.url), SITE, ATTACHMENTS, image_id, refused=lambda a: "no")

    assert converted.markdown == ""


def test_asks_about_refusal_only_for_attachments() -> None:
    def refused(attachment: Attachment) -> str | None:
        assert attachment is not None
        return None

    converted = convert(
        figure(99, "https://cdn.example/x.jpg"), SITE, ATTACHMENTS, image_id, refused
    )

    assert converted.images == ()


def test_leaves_anchors_without_a_link_alone() -> None:
    assert md(paragraph('<a name="top">Top</a> of page')).markdown == "Top of page"


def test_collapses_empty_paragraphs() -> None:
    assert md("<p>A</p><p></p><p></p><p>B</p>").markdown == "A\n\nB"


def test_reads_shortcode_values_that_contain_equals_signs() -> None:
    html = (
        '<!-- wp:shortcode -->\n[leaflet-gpx src="https://blog.example/t.gpx?v=2"]\n'
        "<!-- /wp:shortcode -->\n\n<!-- wp:shortcode -->\n[leaflet-gpx]\n<!-- /wp:shortcode -->"
        "\n\n<!-- wp:shortcode -->\nplain text\n<!-- /wp:shortcode -->"
    )

    assert md(html).notes == (
        ("gpx", "https://blog.example/t.gpx?v=2", "GPX track"),
        ("gpx", "", "GPX track"),
        ("shortcode", "", "not supported"),
    )
