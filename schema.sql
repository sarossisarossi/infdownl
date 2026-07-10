--
-- PostgreSQL database dump
--

\restrict Ufz6JfQXCdVgobO6oBrPOsQ6aYebg5c7m1i8VioNhBVhpdBvObxOfNhxdXgNwdc

-- Dumped from database version 16.14
-- Dumped by pg_dump version 16.14 (Ubuntu 16.14-1.pgdg22.04+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: document_source; Type: TYPE; Schema: public; Owner: mdhub
--

CREATE TYPE public.document_source AS ENUM (
    'bolsa_bulletin',
    'safp_agg',
    'safp_desag',
    'manual_upload'
);


ALTER TYPE public.document_source OWNER TO mdhub;

--
-- Name: document_status; Type: TYPE; Schema: public; Owner: mdhub
--

CREATE TYPE public.document_status AS ENUM (
    'downloaded',
    'extracted',
    'loaded',
    'error'
);


ALTER TYPE public.document_status OWNER TO mdhub;

--
-- Name: job_status; Type: TYPE; Schema: public; Owner: mdhub
--

CREATE TYPE public.job_status AS ENUM (
    'pending',
    'running',
    'succeeded',
    'failed',
    'cancelled'
);


ALTER TYPE public.job_status OWNER TO mdhub;

--
-- Name: job_type; Type: TYPE; Schema: public; Owner: mdhub
--

CREATE TYPE public.job_type AS ENUM (
    'download_range',
    'process_pending',
    'daily_pipeline'
);


ALTER TYPE public.job_type OWNER TO mdhub;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: mdhub
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


ALTER TABLE public.alembic_version OWNER TO mdhub;

--
-- Name: documents; Type: TABLE; Schema: public; Owner: mdhub
--

CREATE TABLE public.documents (
    id uuid NOT NULL,
    source public.document_source NOT NULL,
    source_url character varying,
    file_path character varying NOT NULL,
    business_date date,
    sha256 character varying(64) NOT NULL,
    status public.document_status NOT NULL,
    error_detail text,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


ALTER TABLE public.documents OWNER TO mdhub;

--
-- Name: jobs; Type: TABLE; Schema: public; Owner: mdhub
--

CREATE TABLE public.jobs (
    id uuid NOT NULL,
    type public.job_type NOT NULL,
    params json NOT NULL,
    status public.job_status NOT NULL,
    progress_current integer NOT NULL,
    progress_total integer NOT NULL,
    log text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone
);


ALTER TABLE public.jobs OWNER TO mdhub;

--
-- Name: prices; Type: TABLE; Schema: public; Owner: mdhub
--

CREATE TABLE public.prices (
    id integer NOT NULL,
    business_date date NOT NULL,
    stock_id integer NOT NULL,
    special character varying(8),
    volumen bigint,
    monto double precision,
    mayor double precision,
    menor double precision,
    medio double precision,
    cierre double precision,
    cond character varying(1),
    var double precision
);


ALTER TABLE public.prices OWNER TO mdhub;

--
-- Name: prices_id_seq; Type: SEQUENCE; Schema: public; Owner: mdhub
--

CREATE SEQUENCE public.prices_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.prices_id_seq OWNER TO mdhub;

--
-- Name: prices_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: mdhub
--

ALTER SEQUENCE public.prices_id_seq OWNED BY public.prices.id;


--
-- Name: schedule_config; Type: TABLE; Schema: public; Owner: mdhub
--

CREATE TABLE public.schedule_config (
    id integer NOT NULL,
    enabled boolean NOT NULL,
    cron character varying(64) NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


ALTER TABLE public.schedule_config OWNER TO mdhub;

--
-- Name: schedule_config_id_seq; Type: SEQUENCE; Schema: public; Owner: mdhub
--

CREATE SEQUENCE public.schedule_config_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.schedule_config_id_seq OWNER TO mdhub;

--
-- Name: schedule_config_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: mdhub
--

ALTER SEQUENCE public.schedule_config_id_seq OWNED BY public.schedule_config.id;


--
-- Name: stocks; Type: TABLE; Schema: public; Owner: mdhub
--

CREATE TABLE public.stocks (
    id integer NOT NULL,
    nemo character varying(255) NOT NULL,
    start_date date NOT NULL,
    end_date date,
    sector character varying(255)
);


ALTER TABLE public.stocks OWNER TO mdhub;

--
-- Name: stocks_id_seq; Type: SEQUENCE; Schema: public; Owner: mdhub
--

CREATE SEQUENCE public.stocks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.stocks_id_seq OWNER TO mdhub;

--
-- Name: stocks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: mdhub
--

ALTER SEQUENCE public.stocks_id_seq OWNED BY public.stocks.id;


--
-- Name: prices id; Type: DEFAULT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.prices ALTER COLUMN id SET DEFAULT nextval('public.prices_id_seq'::regclass);


--
-- Name: schedule_config id; Type: DEFAULT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.schedule_config ALTER COLUMN id SET DEFAULT nextval('public.schedule_config_id_seq'::regclass);


--
-- Name: stocks id; Type: DEFAULT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.stocks ALTER COLUMN id SET DEFAULT nextval('public.stocks_id_seq'::regclass);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: documents documents_file_path_key; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_file_path_key UNIQUE (file_path);


--
-- Name: documents documents_pkey; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_pkey PRIMARY KEY (id);


--
-- Name: documents documents_sha256_key; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_sha256_key UNIQUE (sha256);


--
-- Name: jobs jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT jobs_pkey PRIMARY KEY (id);


--
-- Name: prices prices_pkey; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.prices
    ADD CONSTRAINT prices_pkey PRIMARY KEY (id);


--
-- Name: schedule_config schedule_config_pkey; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.schedule_config
    ADD CONSTRAINT schedule_config_pkey PRIMARY KEY (id);


--
-- Name: stocks stocks_nemo_key; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.stocks
    ADD CONSTRAINT stocks_nemo_key UNIQUE (nemo);


--
-- Name: stocks stocks_pkey; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.stocks
    ADD CONSTRAINT stocks_pkey PRIMARY KEY (id);


--
-- Name: prices uq_price_date_stock; Type: CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.prices
    ADD CONSTRAINT uq_price_date_stock UNIQUE (business_date, stock_id);


--
-- Name: prices prices_stock_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: mdhub
--

ALTER TABLE ONLY public.prices
    ADD CONSTRAINT prices_stock_id_fkey FOREIGN KEY (stock_id) REFERENCES public.stocks(id);


--
-- PostgreSQL database dump complete
--

\unrestrict Ufz6JfQXCdVgobO6oBrPOsQ6aYebg5c7m1i8VioNhBVhpdBvObxOfNhxdXgNwdc

