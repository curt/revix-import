"""Reads Klaxon objects from its database, over a read-only connection.

Only the profile's own published, public, local objects are found; posts must
also be top-level (not replies) and dated. A check-in requires its place and
may carry the name and coordinates it already shows. Post links are optional.
"""

from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Literal, Self
from uuid import UUID

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from revix_import.sources.klaxon.models import (
    KlaxonAttachment,
    KlaxonCheckin,
    KlaxonPlace,
    KlaxonPost,
)

type Row = dict[str, Any]

READ_ONLY = "-c default_transaction_read_only=on"


def shown(alias: str) -> str:
    return (
        f"{alias}.origin = 'local' AND {alias}.status = 'published'"
        f" AND {alias}.visibility = 'public' AND {alias}.profile_id = %(profile)s"
    )


PLACE_COLUMNS = "p.id, p.uri, p.title, p.source, p.lat, p.lon, p.ele"
CHECKIN_PLACE_COLUMNS = (
    "p.id, p.uri, p.title, p.lat, p.lon, "
    f"CASE WHEN {shown('p')} THEN p.source END AS source, "
    f"CASE WHEN {shown('p')} THEN p.ele END AS ele"
)
POST_FILTER = f"{shown('o')} AND o.in_reply_to_uri IS NULL AND o.published_at IS NOT NULL"
CHECKIN_FILTER = f"{shown('o')} AND o.published_at IS NOT NULL"
LISTS = {
    "post": f"SELECT o.id FROM posts o WHERE {POST_FILTER} ORDER BY o.published_at DESC, o.id",
    "checkin": (
        f"SELECT o.id FROM checkins o WHERE {CHECKIN_FILTER} ORDER BY o.published_at DESC, o.id"
    ),
    "place": (
        f"SELECT p.id FROM places p WHERE {shown('p')}"
        " ORDER BY p.published_at DESC NULLS LAST, p.inserted_at DESC, p.id"
    ),
}


class KlaxonDb:
    def __init__(self, conn: psycopg.Connection[Row], profile_id: str) -> None:
        self.conn = conn
        self.params: dict[str, Any] = {"profile": profile_id}

    @classmethod
    def connect(cls, conninfo: str, profile_id: str) -> Self:
        """Connects with every transaction read-only, on top of any options already given."""
        options = conninfo_to_dict(conninfo).get("options")
        conninfo = make_conninfo(conninfo, options=f"{options or ''} {READ_ONLY}".strip())
        conn = psycopg.connect(conninfo, autocommit=True, row_factory=dict_row)
        return cls(conn, profile_id)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.conn.close()

    def get_place(self, id: UUID) -> KlaxonPlace | None:
        row = self.one(
            f"SELECT {PLACE_COLUMNS} FROM places p WHERE p.id = %(id)s AND {shown('p')}", id
        )
        return None if row is None else place(row)

    def get_place_any(self, id: UUID) -> KlaxonPlace:
        """The required check-in place, limited to public check-in fields when hidden."""
        row = self.one(f"SELECT {CHECKIN_PLACE_COLUMNS} FROM places p WHERE p.id = %(id)s", id)
        assert row is not None, f"no place {id}"
        return place(row)

    def get_checkin(self, id: UUID) -> KlaxonCheckin | None:
        row = self.one(
            "SELECT o.id, o.uri, o.source, o.published_at, o.checked_in_at, o.place_id"
            f" FROM checkins o WHERE o.id = %(id)s AND {CHECKIN_FILTER}",
            id,
        )
        if row is None:
            return None
        return KlaxonCheckin(
            id=row["id"],
            uri=row["uri"],
            source=row["source"],
            published_at=utc(row["published_at"]),
            checked_in_at=utc(row["checked_in_at"]),
            place=self.get_place_any(row["place_id"]),
            attachments=self.attachments("checkin_attachments", "checkin_id", id),
        )

    def get_post(self, id: UUID) -> KlaxonPost | None:
        row = self.one(
            "SELECT o.id, o.uri, o.title, o.source, o.published_at, o.lat, o.lon, o.ele,"
            f" o.location FROM posts o WHERE o.id = %(id)s AND {POST_FILTER}",
            id,
        )
        if row is None:
            return None
        places = self.all(
            f"SELECT {PLACE_COLUMNS}, ({shown('p')}) AS importable"
            " FROM post_places pp JOIN places p ON p.id = pp.place_id"
            " WHERE pp.post_id = %(id)s ORDER BY pp.inserted_at, pp.id",
            id,
        )
        return KlaxonPost(
            id=row["id"],
            uri=row["uri"],
            title=row["title"],
            source=row["source"],
            published_at=utc(row["published_at"]),
            lat=row["lat"],
            lon=row["lon"],
            ele=row["ele"],
            location=row["location"],
            places=tuple(place(p) for p in places if p["importable"]),
            omitted_places=tuple(p["id"] for p in places if not p["importable"]),
            attachments=self.attachments("post_attachments", "post_id", id),
        )

    def list_ids(self, kind: Literal["post", "checkin", "place"]) -> list[UUID]:
        """The ids of every object of `kind` that would be found, newest first."""
        return [row["id"] for row in self.conn.execute(LISTS[kind], self.params).fetchall()]

    def attachments(self, table: str, owner: str, id: UUID) -> tuple[KlaxonAttachment, ...]:
        rows = self.all(
            "SELECT m.id, m.scope, m.mime_type, m.description, a.caption"
            f" FROM {table} a JOIN media m ON m.id = a.media_id"
            f" WHERE a.{owner} = %(id)s ORDER BY a.inserted_at, a.id",
            id,
        )
        return tuple(
            KlaxonAttachment(r["id"], r["scope"], r["mime_type"], r["description"], r["caption"])
            for r in rows
        )

    def one(self, sql: str, id: UUID) -> Row | None:
        return self.conn.execute(sql, {**self.params, "id": id}).fetchone()

    def all(self, sql: str, id: UUID) -> list[Row]:
        return self.conn.execute(sql, {**self.params, "id": id}).fetchall()


def place(row: Row) -> KlaxonPlace:
    return KlaxonPlace(
        row["id"], row["uri"], row["title"], row["source"], row["lat"], row["lon"], row["ele"]
    )


def utc(naive: datetime) -> datetime:
    """Klaxon stores UTC times without a zone."""
    return naive.replace(tzinfo=UTC)
