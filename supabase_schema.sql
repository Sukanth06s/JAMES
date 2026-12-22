-- JAMES Persistent Adaptive Memory — Supabase PostgreSQL + pgvector Schema
-- Paste and run once in Supabase Dashboard -> SQL Editor

create extension if not exists vector;

create table if not exists observations (
    user_id text not null default 'default',
    id text not null,
    text text not null default '',
    timestamp text not null default '',
    topics jsonb not null default '[]'::jsonb,
    entities jsonb not null default '[]'::jsonb,
    intent text not null default '',
    metadata jsonb not null default '{}'::jsonb,
    embedding vector(384),
    primary key (user_id, id)
);

create index if not exists idx_observations_user_ts
    on observations (user_id, timestamp);

create index if not exists idx_observations_embedding_hnsw
    on observations using hnsw (embedding vector_cosine_ops);

create table if not exists episodes (
    user_id text not null default 'default',
    episode_id text not null,
    title text not null default '',
    status text not null default 'active',
    topics jsonb not null default '[]'::jsonb,
    participants jsonb not null default '[]'::jsonb,
    related_observations jsonb not null default '[]'::jsonb,
    created_at text not null default '',
    last_updated text not null default '',
    metadata jsonb not null default '{}'::jsonb,
    primary key (user_id, episode_id)
);

create index if not exists idx_episodes_user_updated
    on episodes (user_id, last_updated);

create table if not exists candidates (
    user_id text not null default 'default',
    candidate_id text not null,
    title text not null default '',
    status text not null default 'candidate',
    topics jsonb not null default '[]'::jsonb,
    participants jsonb not null default '[]'::jsonb,
    summary text not null default '',
    related_observations jsonb not null default '[]'::jsonb,
    created_at text not null default '',
    last_updated text not null default '',
    primary key (user_id, candidate_id)
);

create index if not exists idx_candidates_user_updated
    on candidates (user_id, last_updated);

create table if not exists decision_logbook (
    user_id text not null default 'default',
    log_id text not null,
    timestamp text not null default '',
    obs_id text,
    obs_text text not null default '',
    obs_topics jsonb not null default '[]'::jsonb,
    obs_entities jsonb not null default '[]'::jsonb,
    obs_intent text not null default '',
    decision text not null default '',
    target_id text,
    target_title text,
    final_score double precision,
    thresholds jsonb not null default '{}'::jsonb,
    reason text not null default '',
    episodes_evaluated jsonb not null default '[]'::jsonb,
    primary key (user_id, log_id)
);

create index if not exists idx_decision_logbook_user_ts
    on decision_logbook (user_id, timestamp desc);

create table if not exists query_timings (
    user_id text not null default 'default',
    timing_id text not null,
    timestamp text not null default '',
    query text not null default '',
    obs_id text,
    status text not null default '',
    model_tier text not null default 'balanced',
    model_id text not null default '',
    model_info jsonb not null default '{}'::jsonb,
    total_ms double precision not null default 0,
    breakdown jsonb not null default '{}'::jsonb,
    primary key (user_id, timing_id)
);

create index if not exists idx_query_timings_user_ts
    on query_timings (user_id, timestamp desc);

create table if not exists id_counters (
    user_id text not null default 'default',
    prefix text not null,
    count integer not null default 0,
    primary key (user_id, prefix)
);

create table if not exists user_profiles (
    user_id text primary key,
    name text not null default '',
    interests jsonb not null default '[]'::jsonb,
    goals jsonb not null default '[]'::jsonb,
    preferences jsonb not null default '[]'::jsonb,
    important_people jsonb not null default '[]'::jsonb,
    facts jsonb not null default '[]'::jsonb,
    aliases jsonb not null default '{}'::jsonb
);

alter table user_profiles add column if not exists facts jsonb not null default '[]'::jsonb;
alter table user_profiles add column if not exists aliases jsonb not null default '{}'::jsonb;

create table if not exists tool_call_logs (
    user_id text not null default 'default',
    call_id text not null,
    timestamp text not null default '',
    tool_name text not null default '',
    main_idea text not null default '',
    purpose text not null default '',
    status text not null default '',
    primary key (user_id, call_id)
);

create index if not exists idx_tool_call_logs_user_ts
    on tool_call_logs (user_id, timestamp desc);
