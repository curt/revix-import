-- The Klaxon tables revix-import reads, from prod's pg_dump --schema-only
-- (2026-12-06), trimmed to these tables and the keys between them.

CREATE TABLE places (
    id uuid NOT NULL,
    content_html text,
    origin character varying(255) DEFAULT 'remote'::character varying NOT NULL,
    published_at timestamp without time zone,
    slug text,
    source text,
    status character varying(255) DEFAULT 'draft'::character varying NOT NULL,
    title text NOT NULL,
    uri text NOT NULL,
    visibility character varying(255) DEFAULT 'public'::character varying NOT NULL,
    lat double precision NOT NULL,
    lon double precision NOT NULL,
    ele double precision,
    profile_id uuid,
    inserted_at timestamp(0) without time zone NOT NULL,
    updated_at timestamp(0) without time zone NOT NULL
);

CREATE TABLE media (
    id uuid NOT NULL,
    origin character varying(255) NOT NULL,
    scope character varying(255) NOT NULL,
    mime_type character varying(255) NOT NULL,
    uri text NOT NULL,
    description text,
    inserted_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);

CREATE TABLE posts (
    id uuid NOT NULL,
    profile_id uuid NOT NULL,
    uri text NOT NULL,
    context_uri text NOT NULL,
    in_reply_to_uri text,
    slug text,
    source text,
    content_html text,
    title text,
    origin character varying(255) NOT NULL,
    status character varying(255) NOT NULL,
    visibility character varying(255) NOT NULL,
    published_at timestamp without time zone,
    inserted_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL,
    lat double precision,
    lon double precision,
    ele double precision,
    location text
);

CREATE TABLE checkins (
    checked_in_at timestamp without time zone NOT NULL,
    id uuid NOT NULL,
    content_html text,
    origin character varying(255) NOT NULL,
    published_at timestamp without time zone,
    source text,
    status character varying(255) NOT NULL,
    uri text NOT NULL,
    visibility character varying(255) NOT NULL,
    profile_id uuid NOT NULL,
    place_id uuid NOT NULL,
    inserted_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);

CREATE TABLE post_places (
    id uuid NOT NULL,
    post_id uuid,
    place_id uuid,
    inserted_at timestamp(0) without time zone NOT NULL,
    updated_at timestamp(0) without time zone NOT NULL
);

CREATE TABLE post_attachments (
    id uuid NOT NULL,
    caption text NOT NULL,
    post_id uuid,
    media_id uuid,
    inserted_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);

CREATE TABLE checkin_attachments (
    id uuid NOT NULL,
    caption character varying(255),
    checkin_id uuid NOT NULL,
    media_id uuid NOT NULL,
    inserted_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);

ALTER TABLE places ADD PRIMARY KEY (id);
ALTER TABLE media ADD PRIMARY KEY (id);
ALTER TABLE posts ADD PRIMARY KEY (id);
ALTER TABLE checkins ADD PRIMARY KEY (id);
ALTER TABLE post_places ADD PRIMARY KEY (id);
ALTER TABLE post_attachments ADD PRIMARY KEY (id);
ALTER TABLE checkin_attachments ADD PRIMARY KEY (id);

ALTER TABLE checkin_attachments ADD FOREIGN KEY (checkin_id) REFERENCES checkins(id) ON DELETE CASCADE;
ALTER TABLE checkin_attachments ADD FOREIGN KEY (media_id) REFERENCES media(id) ON DELETE CASCADE;
ALTER TABLE checkins ADD FOREIGN KEY (place_id) REFERENCES places(id);
ALTER TABLE post_attachments ADD FOREIGN KEY (media_id) REFERENCES media(id);
ALTER TABLE post_attachments ADD FOREIGN KEY (post_id) REFERENCES posts(id);
ALTER TABLE post_places ADD FOREIGN KEY (place_id) REFERENCES places(id) ON DELETE CASCADE;
ALTER TABLE post_places ADD FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE;
