-- Stock Attic 7a19204df10d606c5070e6bb72615c3461900c05, PostgreSQL 17.
-- Run atticd --mode db-migrations on an empty database, then concatenate
-- pg_dump --schema-only and pg_dump --data-only --table=seaql_migrations
-- with --no-owner --no-privileges --restrict-key=AtticFixture for both.
--
-- PostgreSQL database dump
--

\restrict AtticFixture

-- Dumped from database version 17.12
-- Dumped by pg_dump version 17.12

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: cache; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.cache (
    id bigint NOT NULL,
    name character varying(50) NOT NULL,
    keypair character varying NOT NULL,
    is_public boolean NOT NULL,
    store_dir character varying NOT NULL,
    priority integer NOT NULL,
    upstream_cache_key_names character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    deleted_at timestamp with time zone,
    retention_period integer
);


--
-- Name: cache_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.cache_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: cache_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.cache_id_seq OWNED BY public.cache.id;


--
-- Name: chunk; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chunk (
    id bigint NOT NULL,
    state character(1) NOT NULL,
    chunk_hash character varying NOT NULL,
    chunk_size bigint NOT NULL,
    file_hash character varying,
    file_size bigint,
    compression character varying NOT NULL,
    remote_file character varying NOT NULL,
    remote_file_id character varying NOT NULL,
    holders_count integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: chunk_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.chunk_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: chunk_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.chunk_id_seq OWNED BY public.chunk.id;


--
-- Name: chunkref; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chunkref (
    id bigint NOT NULL,
    nar_id bigint NOT NULL,
    seq integer NOT NULL,
    chunk_id bigint
);


--
-- Name: chunkref_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.chunkref_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: chunkref_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.chunkref_id_seq OWNED BY public.chunkref.id;


--
-- Name: nar; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.nar (
    id bigint NOT NULL,
    state character(1) NOT NULL,
    nar_hash character varying NOT NULL,
    nar_size bigint NOT NULL,
    compression character varying NOT NULL,
    holders_count integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone NOT NULL,
    num_chunks integer DEFAULT 1 NOT NULL
);


--
-- Name: nar_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.nar_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nar_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nar_id_seq OWNED BY public.nar.id;


--
-- Name: object; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.object (
    id bigint NOT NULL,
    cache_id bigint NOT NULL,
    nar_id bigint NOT NULL,
    store_path_hash character varying(32) NOT NULL,
    store_path character varying NOT NULL,
    "references" character varying NOT NULL,
    system character varying,
    deriver character varying,
    sigs character varying NOT NULL,
    ca character varying,
    created_at timestamp with time zone NOT NULL,
    last_accessed_at timestamp with time zone,
    created_by character varying
);


--
-- Name: object_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.object_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: object_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.object_id_seq OWNED BY public.object.id;


--
-- Name: seaql_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.seaql_migrations (
    version character varying NOT NULL,
    applied_at bigint NOT NULL
);


--
-- Name: cache id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cache ALTER COLUMN id SET DEFAULT nextval('public.cache_id_seq'::regclass);


--
-- Name: chunk id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunk ALTER COLUMN id SET DEFAULT nextval('public.chunk_id_seq'::regclass);


--
-- Name: chunkref id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunkref ALTER COLUMN id SET DEFAULT nextval('public.chunkref_id_seq'::regclass);


--
-- Name: nar id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nar ALTER COLUMN id SET DEFAULT nextval('public.nar_id_seq'::regclass);


--
-- Name: object id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.object ALTER COLUMN id SET DEFAULT nextval('public.object_id_seq'::regclass);


--
-- Name: cache cache_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cache
    ADD CONSTRAINT cache_name_key UNIQUE (name);


--
-- Name: cache cache_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cache
    ADD CONSTRAINT cache_pkey PRIMARY KEY (id);


--
-- Name: chunk chunk_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunk
    ADD CONSTRAINT chunk_pkey PRIMARY KEY (id);


--
-- Name: chunk chunk_remote_file_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunk
    ADD CONSTRAINT chunk_remote_file_id_key UNIQUE (remote_file_id);


--
-- Name: chunkref chunkref_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunkref
    ADD CONSTRAINT chunkref_pkey PRIMARY KEY (id);


--
-- Name: nar nar_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nar
    ADD CONSTRAINT nar_pkey PRIMARY KEY (id);


--
-- Name: object object_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.object
    ADD CONSTRAINT object_pkey PRIMARY KEY (id);


--
-- Name: seaql_migrations seaql_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seaql_migrations
    ADD CONSTRAINT seaql_migrations_pkey PRIMARY KEY (version);


--
-- Name: idx-cache-name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-cache-name" ON public.cache USING btree (name);


--
-- Name: idx-chunk-chunk-hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-chunk-chunk-hash" ON public.chunk USING btree (chunk_hash);


--
-- Name: idx-chunk-chunk-id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-chunk-chunk-id" ON public.chunkref USING btree (chunk_id);


--
-- Name: idx-chunk-nar-id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-chunk-nar-id" ON public.chunkref USING btree (nar_id);


--
-- Name: idx-chunk-state-holders; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-chunk-state-holders" ON public.chunk USING btree (state, holders_count);


--
-- Name: idx-nar-nar-hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-nar-nar-hash" ON public.nar USING btree (nar_hash);


--
-- Name: idx-nar-state-holders; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "idx-nar-state-holders" ON public.nar USING btree (state, holders_count);


--
-- Name: idx-object-cache-hash; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX "idx-object-cache-hash" ON public.object USING btree (cache_id, store_path_hash);


--
-- Name: chunkref fk_chunkref_chunk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunkref
    ADD CONSTRAINT fk_chunkref_chunk FOREIGN KEY (chunk_id) REFERENCES public.chunk(id) ON DELETE SET NULL;


--
-- Name: chunkref fk_chunkref_nar; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunkref
    ADD CONSTRAINT fk_chunkref_nar FOREIGN KEY (nar_id) REFERENCES public.nar(id) ON DELETE CASCADE;


--
-- Name: object fk_object_cache; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.object
    ADD CONSTRAINT fk_object_cache FOREIGN KEY (cache_id) REFERENCES public.cache(id) ON DELETE CASCADE;


--
-- Name: object fk_object_nar; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.object
    ADD CONSTRAINT fk_object_nar FOREIGN KEY (nar_id) REFERENCES public.nar(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--

\unrestrict AtticFixture

--
-- PostgreSQL database dump
--

\restrict AtticFixture

-- Dumped from database version 17.12
-- Dumped by pg_dump version 17.12

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Data for Name: seaql_migrations; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.seaql_migrations (version, applied_at) FROM stdin;
m20221227_000001_create_cache_table	1797870201
m20221227_000003_create_nar_table	1797870201
m20221227_000002_create_object_table	1797870201
m20221227_000004_add_object_last_accessed	1797870201
m20221227_000005_add_cache_retention_period	1797870201
m20230103_000001_add_object_created_by	1797870201
m20230112_000001_add_chunk_table	1797870201
m20230112_000002_add_chunkref_table	1797870201
m20230112_000003_add_nar_num_chunks	1797870201
m20230112_000004_migrate_nar_remote_files_to_chunks	1797870201
m20230112_000005_drop_old_nar_columns	1797870201
m20230112_000006_add_nar_completeness_hint	1797870201
m20260508_000001_add_chunk_state_holders_index	1797870201
m20260611_000001_add_nar_state_holders_index	1797870201
m20260624_000001_remove_chunk_recovery	1797870201
\.


--
-- PostgreSQL database dump complete
--

\unrestrict AtticFixture
