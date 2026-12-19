-- Additive research-only ledger. Existing portfolio and execution tables untouched.
create table public.ls_research_financial_evidence (
 instrument text not null check (instrument ~ '^[A-Z0-9]{1,20}$'),
 reporting_year integer not null check (reporting_year between 2000 and 2100),
 reporting_basis text not null check (reporting_basis in ('IFRS','disclosed_consolidated_non_ifrs')),
 source_sha256 text not null check (source_sha256 ~ '^[0-9a-f]{64}$'),
 source_url text not null check (source_url like 'https://%'),
 retrieved_at timestamptz not null,
 issuer_inn text check (issuer_inn is null or issuer_inn ~ '^[0-9]{10}([0-9]{2})?$'),
 isin text,
 currency text not null check (currency='RUB'),
 measurement_unit text not null check (measurement_unit='million'),
 metrics jsonb not null check (
 jsonb_typeof(metrics)='object' and
 metrics ?& array['revenue','net_income','total_assets','equity','total_debt','operating_cash_flow'] and
 jsonb_typeof(metrics->'revenue')='number' and
 jsonb_typeof(metrics->'net_income')='number' and
 jsonb_typeof(metrics->'total_assets')='number' and
 jsonb_typeof(metrics->'equity')='number' and
 jsonb_typeof(metrics->'total_debt')='number' and
 jsonb_typeof(metrics->'operating_cash_flow')='number' and
 (metrics->>'total_assets')::numeric>0 and (metrics->>'total_debt')::numeric>=0),
 review_status text not null check (review_status in ('scored','verified_ifrs_sector_model_required','reviewed_ifrs_sector_model_required','reviewed_disclosed_non_ifrs')),
 extraction_method text not null check (length(extraction_method)>0),
 eligible_for_quality_ranking boolean not null default false,
 ranking_excluded_reason text,
 provenance jsonb not null check (jsonb_typeof(provenance)='object'),
 source_run_id bigint not null check (source_run_id>0),
 created_at timestamptz not null default now(),
 primary key (instrument,reporting_year,reporting_basis,source_sha256),
 check ((review_status='reviewed_disclosed_non_ifrs')=(reporting_basis='disclosed_consolidated_non_ifrs')),
 check (not eligible_for_quality_ranking or (reporting_basis='IFRS' and review_status='scored'))
);
alter table public.ls_research_financial_evidence enable row level security;
revoke all on table public.ls_research_financial_evidence from public, anon, authenticated, service_role;
grant select,insert on table public.ls_research_financial_evidence to service_role;
comment on table public.ls_research_financial_evidence is 'Research-only source-bound annual records; not portfolio targets, trading instructions, or canonical financial statements. Manual review remains labelled.';
