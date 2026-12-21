create table public.ls_finam_news_observations (
 source text not null, news_id text not null, version text not null,
 content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
 source_run_id bigint not null check(source_run_id>0),
 observed_at timestamptz not null default now(),
 published_at timestamptz, received_at timestamptz,
 title text not null, body text not null, url text,
 deleted boolean not null, provider_symbols jsonb not null check(jsonb_typeof(provider_symbols)='array'),
 matched_tickers jsonb not null check(jsonb_typeof(matched_tickers)='array'),
 candidate_tickers jsonb not null check(jsonb_typeof(candidate_tickers)='array'),
 event_candidates jsonb not null check(jsonb_typeof(event_candidates)='array'),
 primary key(source,news_id,version,content_sha256,source_run_id)
);
alter table public.ls_finam_news_observations enable row level security;
revoke all on public.ls_finam_news_observations from public,anon,authenticated,service_role;
grant select,insert on public.ls_finam_news_observations to service_role;
create index ls_finam_news_observations_run_idx on public.ls_finam_news_observations(source_run_id);
