"""A WordPress export as a source for the core runner: published posts, by ref."""

from dataclasses import dataclass

from revix_import.core.items import EntryItem, PlaceItem
from revix_import.sources.wordpress.mapper import map_post
from revix_import.sources.wordpress.wxr import Export, PostRef


@dataclass(frozen=True)
class WordpressSource:
    export: Export
    default_tz: str
    name: str = "wordpress"

    def item(self, kind: str, ref: PostRef) -> PlaceItem | EntryItem:
        post = self.export.find(ref)
        if post is None:
            raise LookupError("not found, or not published")
        return map_post(post, self.export, self.default_tz)

    def refs(self, kind: str) -> list[PostRef]:
        return self.export.post_refs()

    def label(self, ref: PostRef) -> str:
        return ref.value
