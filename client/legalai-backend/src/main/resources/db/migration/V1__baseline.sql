-- Baseline schema, captured via pg_dump --schema-only from the dev database that
-- Hibernate's ddl-auto=update had been maintaining (see application.properties —
-- ddl-auto is now `validate`; Flyway owns schema changes from here on).
--
-- Existing environments: configured with spring.flyway.baseline-on-migrate=true
-- and baseline-version=1, so Flyway marks this version as already applied
-- without re-running it — it only matters for brand-new environments (CI,
-- a fresh dev machine) that need the schema built from nothing.
--
-- One deliberate fix vs. the literal pg_dump output: audit_logs_action_check
-- did not include DATA_PURGE (AuditAction gained this value after the dump was
-- taken; Hibernate's ddl-auto=update does not alter existing CHECK constraints
-- for enum columns, so the running dev DB had silently drifted from the Java
-- entity — this baseline is the corrected version, applied directly to the
-- live DB in the same change).

CREATE TABLE public.audit_logs (
    id character varying(255) NOT NULL,
    action character varying(50) NOT NULL,
    created_at timestamp(6) with time zone,
    detail character varying(500),
    resource_id character varying(255),
    resource_name character varying(255),
    resource_type character varying(30),
    tenant_id character varying(255),
    user_display_name character varying(255),
    user_email character varying(255),
    user_id bigint,
    CONSTRAINT audit_logs_action_check CHECK (((action)::text = ANY ((ARRAY['DOCUMENT_UPLOAD'::character varying, 'DOCUMENT_DELETE'::character varying, 'POLICY_UPLOAD'::character varying, 'POLICY_DELETE'::character varying, 'FOLDER_CREATE'::character varying, 'FOLDER_DELETE'::character varying, 'SOURCE_CONNECT'::character varying, 'SOURCE_DISCONNECT'::character varying, 'SOURCE_DELETE'::character varying, 'SOURCE_SYNC'::character varying, 'CHAT_QUERY'::character varying, 'USER_LOGIN'::character varying, 'USER_LOGOUT'::character varying, 'DATA_PURGE'::character varying])::text[])))
);

CREATE TABLE public.connector_credentials (
    id character varying(255) NOT NULL,
    encrypted_payload text NOT NULL,
    updated_at timestamp(6) without time zone,
    registration_id character varying(255) NOT NULL
);

CREATE TABLE public.connector_registrations (
    id character varying(255) NOT NULL,
    authority_score real NOT NULL,
    base_url character varying(255),
    created_at timestamp(6) without time zone,
    delta_token text,
    last_synced_at timestamp(6) with time zone,
    max_file_size_mb integer NOT NULL,
    name character varying(255) NOT NULL,
    next_sync_at timestamp(6) with time zone,
    scope_config_json jsonb,
    status character varying(255) NOT NULL,
    sync_batch_delay_ms integer NOT NULL,
    sync_batch_size integer NOT NULL,
    sync_interval_minutes integer NOT NULL,
    type character varying(255) NOT NULL,
    updated_at timestamp(6) without time zone,
    webhook_id character varying(255),
    webhook_secret character varying(255),
    workspace_url character varying(255),
    owner_id bigint NOT NULL,
    tenant_id character varying(12) NOT NULL,
    CONSTRAINT connector_registrations_type_check CHECK (((type)::text = ANY ((ARRAY['SHAREPOINT'::character varying, 'CONFLUENCE'::character varying, 'GOOGLE_DRIVE'::character varying, 'ONEDRIVE'::character varying, 'DMS'::character varying])::text[])))
);

CREATE TABLE public.documents (
    id character varying(255) NOT NULL,
    content_type character varying(255),
    created_at timestamp(6) without time zone,
    effective_date character varying(255),
    file_path character varying(255),
    governing_law character varying(255),
    jurisdiction character varying(255),
    liability_cap character varying(255),
    name character varying(255) NOT NULL,
    pages integer,
    parties character varying(255),
    size_bytes bigint NOT NULL,
    status character varying(255) NOT NULL,
    term character varying(255),
    updated_at timestamp(6) without time zone,
    owner_id bigint NOT NULL,
    CONSTRAINT documents_status_check CHECK (((status)::text = ANY ((ARRAY['UPLOADING'::character varying, 'PROCESSING'::character varying, 'READY'::character varying, 'ERROR'::character varying])::text[])))
);

CREATE TABLE public.matters (
    id character varying(255) NOT NULL,
    client_name character varying(255),
    created_at timestamp(6) without time zone,
    description text,
    matter_number character varying(255),
    status character varying(255) NOT NULL,
    tenant_id character varying(255),
    title character varying(255) NOT NULL,
    updated_at timestamp(6) without time zone,
    user_id bigint NOT NULL
);

CREATE TABLE public.policy_document (
    id character varying(255) NOT NULL,
    content_hash character varying(255),
    content_type character varying(255),
    created_at timestamp(6) with time zone,
    deleted_at timestamp(6) with time zone,
    external_id character varying(255) NOT NULL,
    filename character varying(255) NOT NULL,
    index_status character varying(255) NOT NULL,
    last_indexed_at timestamp(6) with time zone,
    size_bytes bigint,
    skip_reason character varying(255),
    storage_path character varying(255) NOT NULL,
    tenant_id character varying(255) NOT NULL,
    folder_id character varying(255) NOT NULL,
    CONSTRAINT policy_document_index_status_check CHECK (((index_status)::text = ANY ((ARRAY['PENDING'::character varying, 'INDEXED'::character varying, 'SKIPPED'::character varying, 'DEINDEXED'::character varying, 'ERROR'::character varying])::text[])))
);

CREATE TABLE public.policy_folder (
    id character varying(255) NOT NULL,
    created_at timestamp(6) with time zone,
    name character varying(255) NOT NULL,
    updated_at timestamp(6) with time zone,
    owner_id bigint NOT NULL,
    tenant_id character varying(12) NOT NULL
);

CREATE TABLE public.projects (
    id character varying(255) NOT NULL,
    created_at timestamp(6) without time zone,
    description text,
    name character varying(255) NOT NULL,
    tenant_id character varying(255),
    updated_at timestamp(6) without time zone,
    user_id bigint NOT NULL
);

CREATE TABLE public.research_messages (
    id character varying(255) NOT NULL,
    citations text,
    content text NOT NULL,
    created_at timestamp(6) without time zone,
    rating integer,
    role character varying(255) NOT NULL,
    token_count integer,
    session_id character varying(255) NOT NULL
);

CREATE TABLE public.research_sessions (
    id character varying(255) NOT NULL,
    created_at timestamp(6) without time zone,
    deep_research boolean,
    matter_id character varying(255),
    mode character varying(255) NOT NULL,
    project_id character varying(255),
    share_token character varying(255),
    tenant_id character varying(255),
    title character varying(255) NOT NULL,
    user_id bigint NOT NULL
);

CREATE TABLE public.roles (
    id bigint NOT NULL,
    description character varying(255),
    name character varying(255) NOT NULL,
    CONSTRAINT roles_name_check CHECK (((name)::text = ANY ((ARRAY['SUPER_ADMIN'::character varying, 'MEMBER'::character varying])::text[])))
);

ALTER TABLE public.roles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.roles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

CREATE TABLE public.sync_jobs (
    id character varying(255) NOT NULL,
    created_at timestamp(6) without time zone,
    documents_deindexed integer,
    documents_discovered integer,
    documents_duplicate integer,
    documents_indexed integer,
    documents_skipped integer,
    error_message text,
    finished_at timestamp(6) with time zone,
    max_retries integer NOT NULL,
    retry_count integer NOT NULL,
    started_at timestamp(6) with time zone,
    status character varying(255) NOT NULL,
    registration_id character varying(255) NOT NULL,
    CONSTRAINT sync_jobs_status_check CHECK (((status)::text = ANY ((ARRAY['QUEUED'::character varying, 'RUNNING'::character varying, 'RETRYING'::character varying, 'PARTIALLY_COMPLETED'::character varying, 'COMPLETED'::character varying, 'FAILED'::character varying])::text[])))
);

CREATE TABLE public.synced_documents (
    id character varying(255) NOT NULL,
    acl_json jsonb,
    authority_score real,
    content_hash character varying(255),
    content_type character varying(255),
    created_at timestamp(6) without time zone,
    deleted_at timestamp(6) with time zone,
    external_etag character varying(255),
    external_id character varying(255) NOT NULL,
    index_status character varying(255) NOT NULL,
    last_indexed_at timestamp(6) with time zone,
    last_modified_external timestamp(6) with time zone,
    priority character varying(255) NOT NULL,
    skip_reason character varying(255),
    tenant_id character varying(255) NOT NULL,
    title character varying(255),
    updated_at timestamp(6) without time zone,
    url text,
    canonical_doc_id character varying(255),
    registration_id character varying(255) NOT NULL,
    CONSTRAINT synced_documents_index_status_check CHECK (((index_status)::text = ANY ((ARRAY['PENDING'::character varying, 'INDEXED'::character varying, 'SKIPPED'::character varying, 'DEINDEXED'::character varying, 'ERROR'::character varying])::text[]))),
    CONSTRAINT synced_documents_priority_check CHECK (((priority)::text = ANY ((ARRAY['HIGH'::character varying, 'MEDIUM'::character varying, 'LOW'::character varying])::text[])))
);

CREATE TABLE public.tenants (
    id character varying(12) NOT NULL,
    created_at timestamp(6) without time zone,
    logo_url character varying(255),
    max_users integer NOT NULL,
    name character varying(255) NOT NULL,
    plan character varying(255) NOT NULL,
    status character varying(255) NOT NULL,
    updated_at timestamp(6) without time zone,
    CONSTRAINT tenants_plan_check CHECK (((plan)::text = ANY ((ARRAY['PROFESSIONAL'::character varying, 'ENTERPRISE'::character varying])::text[]))),
    CONSTRAINT tenants_status_check CHECK (((status)::text = ANY ((ARRAY['TRIAL'::character varying, 'ACTIVE'::character varying])::text[])))
);

CREATE TABLE public.user_tenant_roles (
    id bigint NOT NULL,
    created_at timestamp(6) without time zone,
    role_id bigint NOT NULL,
    tenant_id character varying(12) NOT NULL,
    user_id bigint NOT NULL
);

ALTER TABLE public.user_tenant_roles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.user_tenant_roles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

CREATE TABLE public.users (
    id bigint NOT NULL,
    created_at timestamp(6) without time zone,
    email_id character varying(255) NOT NULL,
    email_verified boolean NOT NULL,
    firstname character varying(255) NOT NULL,
    lastname character varying(255),
    license character varying(255) NOT NULL,
    password character varying(255) NOT NULL,
    status character varying(255) NOT NULL,
    updated_at timestamp(6) without time zone,
    tenant_id character varying(12),
    CONSTRAINT users_license_check CHECK (((license)::text = ANY ((ARRAY['FREE'::character varying, 'PRO'::character varying, 'ENTERPRISE'::character varying, 'ENTERPRISE_CUSTOM'::character varying])::text[]))),
    CONSTRAINT users_status_check CHECK (((status)::text = ANY ((ARRAY['PENDING_VERIFICATION'::character varying, 'ACTIVE'::character varying, 'INACTIVE'::character varying, 'DISABLED'::character varying])::text[])))
);

ALTER TABLE public.users ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.users_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.connector_credentials
    ADD CONSTRAINT connector_credentials_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.connector_registrations
    ADD CONSTRAINT connector_registrations_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.matters
    ADD CONSTRAINT matters_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.policy_document
    ADD CONSTRAINT policy_document_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.policy_folder
    ADD CONSTRAINT policy_folder_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.research_messages
    ADD CONSTRAINT research_messages_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.research_sessions
    ADD CONSTRAINT research_sessions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.sync_jobs
    ADD CONSTRAINT sync_jobs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.synced_documents
    ADD CONSTRAINT synced_documents_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.tenants
    ADD CONSTRAINT tenants_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.user_tenant_roles
    ADD CONSTRAINT uk6ho1dqb94sc4sdsvxk9qvoa6g UNIQUE (user_id, tenant_id, role_id);

ALTER TABLE ONLY public.policy_document
    ADD CONSTRAINT uk8fvvlpe0t5cspbgnldmbpyx2q UNIQUE (external_id);

ALTER TABLE ONLY public.research_sessions
    ADD CONSTRAINT uk8iqy7cu7liurix0rxxgwu6mn0 UNIQUE (share_token);

ALTER TABLE ONLY public.connector_credentials
    ADD CONSTRAINT ukavfkgvoev1hv8wvd3vp3m4bte UNIQUE (registration_id);

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT ukofx66keruapi6vyqpv6f2or37 UNIQUE (name);

ALTER TABLE ONLY public.users
    ADD CONSTRAINT ukpwrpg821nujmmnavoq7s420jn UNIQUE (email_id);

ALTER TABLE ONLY public.synced_documents
    ADD CONSTRAINT uks0cao95yicar17i7fgx72a5yp UNIQUE (registration_id, external_id);

ALTER TABLE ONLY public.user_tenant_roles
    ADD CONSTRAINT user_tenant_roles_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);

CREATE INDEX idx_audit_action ON public.audit_logs USING btree (action);

CREATE INDEX idx_audit_tenant_created ON public.audit_logs USING btree (tenant_id, created_at);

CREATE INDEX idx_audit_user ON public.audit_logs USING btree (user_id);

CREATE INDEX idx_synced_doc_tenant_hash ON public.synced_documents USING btree (tenant_id, content_hash);

ALTER TABLE ONLY public.policy_folder
    ADD CONSTRAINT fk1tx0u4rgv9slm5xqa31m1lr4k FOREIGN KEY (owner_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.users
    ADD CONSTRAINT fk21hn1a5ja1tve7ae02fnn4cld FOREIGN KEY (tenant_id) REFERENCES public.tenants(id);

ALTER TABLE ONLY public.connector_registrations
    ADD CONSTRAINT fk2lerl1wmvo0sqaksbj3kr2ia9 FOREIGN KEY (owner_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.research_sessions
    ADD CONSTRAINT fk2vyrwc01jjbkbydjdahgr8j67 FOREIGN KEY (user_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.policy_document
    ADD CONSTRAINT fk7kuvd2gi7obs63c4fam7k3rg8 FOREIGN KEY (folder_id) REFERENCES public.policy_folder(id);

ALTER TABLE ONLY public.synced_documents
    ADD CONSTRAINT fk8akb4ck0k5dc8uepqvjiqp616 FOREIGN KEY (canonical_doc_id) REFERENCES public.synced_documents(id);

ALTER TABLE ONLY public.connector_credentials
    ADD CONSTRAINT fka1hka3v06dnpj6ptm2jn9039i FOREIGN KEY (registration_id) REFERENCES public.connector_registrations(id);

ALTER TABLE ONLY public.policy_folder
    ADD CONSTRAINT fka7yadogjsg4w014yda04wtm5v FOREIGN KEY (tenant_id) REFERENCES public.tenants(id);

ALTER TABLE ONLY public.user_tenant_roles
    ADD CONSTRAINT fka8ctxkh9fvgdsa5u22x6dv6pq FOREIGN KEY (user_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.user_tenant_roles
    ADD CONSTRAINT fkbeb2wghs51g1v6hthdbw6kmoh FOREIGN KEY (role_id) REFERENCES public.roles(id);

ALTER TABLE ONLY public.matters
    ADD CONSTRAINT fkbms5mmr87vhosbm13qvt011g6 FOREIGN KEY (user_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT fkhswfwa3ga88vxv1pmboss6jhm FOREIGN KEY (user_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.sync_jobs
    ADD CONSTRAINT fkjg6j4nwl5lxo0j8g5qx7cm2fv FOREIGN KEY (registration_id) REFERENCES public.connector_registrations(id);

ALTER TABLE ONLY public.user_tenant_roles
    ADD CONSTRAINT fkjt6ueqwxf65w8hdq1qofk1gie FOREIGN KEY (tenant_id) REFERENCES public.tenants(id);

ALTER TABLE ONLY public.research_messages
    ADD CONSTRAINT fkmxfoocprwk351dnygpfktuxr8 FOREIGN KEY (session_id) REFERENCES public.research_sessions(id);

ALTER TABLE ONLY public.connector_registrations
    ADD CONSTRAINT fknq7g7i96f2nwtxqogd7lxvf4u FOREIGN KEY (tenant_id) REFERENCES public.tenants(id);

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT fkoduxo6gl9tkyx39jo5kue60bq FOREIGN KEY (owner_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.synced_documents
    ADD CONSTRAINT fkthgs4bjxc0nukxhgppbu593q5 FOREIGN KEY (registration_id) REFERENCES public.connector_registrations(id);
