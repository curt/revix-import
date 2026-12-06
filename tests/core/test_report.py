from revix_import.core.report import Report


def test_an_empty_run_says_so() -> None:
    report = Report()

    assert report.summary() == "Nothing imported."
    assert not report.failed


def test_counts_what_was_sent_by_status_and_kind() -> None:
    report = Report()
    report.sent("place", "created")
    report.sent("image", "created")
    report.sent("image", "created")
    report.sent("post", "skipped")
    report.sent("checkin", "overwritten")

    assert report.summary() == (
        "created: 3 (image 2, place 1)\noverwritten: 1 (checkin 1)\nskipped: 1 (post 1)"
    )
    assert not report.failed


def test_lists_what_was_left_out_and_what_failed() -> None:
    report = Report()
    report.sent("post", "created")
    report.left_out("image", "7XaB", "unsupported type image/heic")
    report.failed_on("post", "9tSm", "missing image PHoTo111111")
    report.failed_on("checkin", "2i6F", "conflict")

    assert report.summary() == (
        "created: 1 (post 1)\n"
        "left out:\n"
        "  image 7XaB: unsupported type image/heic\n"
        "failed:\n"
        "  post 9tSm: missing image PHoTo111111\n"
        "  checkin 2i6F: conflict"
    )
    assert report.failed


def test_leaving_something_out_isnt_a_failure() -> None:
    report = Report()
    report.left_out("post", "9tSm", "not public")

    assert report.summary() == "left out:\n  post 9tSm: not public"
    assert not report.failed
