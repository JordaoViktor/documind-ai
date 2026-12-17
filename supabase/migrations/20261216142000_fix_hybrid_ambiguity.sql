-- Fix PL/pgSQL ambiguity in hybrid RPC output columns.

create or replace function public.match_document_chunks_hybrid(
  p_workspace_id uuid,
  p_query_embedding text,
  p_query_text text,
  p_document_ids uuid[] default null,
  p_top_k integer default 8,
  p_min_similarity double precision default 0.0,
  p_lexical_weight double precision default 0.15
)
returns table (
  chunk_id uuid,
  workspace_id uuid,
  document_id uuid,
  version_id uuid,
  version integer,
  document_title text,
  chunk_index integer,
  page_start integer,
  page_end integer,
  text text,
  similarity double precision,
  lexical_score double precision
)
language plpgsql
stable
security definer
set search_path = public, extensions, private, pg_temp
as $$
declare
  query_vector extensions.vector(384);
  limit_count integer := greatest(least(coalesce(p_top_k, 8), 20), 1);
  lexical_weight double precision := greatest(least(coalesce(p_lexical_weight, 0.15), 1.0), 0.0);
  query_text text := btrim(coalesce(p_query_text, ''));
begin
  if auth.uid() is null or not private.is_workspace_member(p_workspace_id) then
    return;
  end if;
  if p_query_embedding is null or p_query_embedding = '' then
    return;
  end if;
  begin
    query_vector := p_query_embedding::extensions.vector(384);
  exception
    when others then
      return;
  end;

  if p_document_ids is not null and cardinality(p_document_ids) > 0 then
    if exists (
      select 1
      from unnest(p_document_ids) as requested(document_id)
      where not exists (
        select 1 from public.documents d2
        where d2.id = requested.document_id and d2.workspace_id = p_workspace_id
      )
    ) then
      return;
    end if;
  end if;

  return query
  with candidates as (
    select
      c.id as chunk_id,
      c.workspace_id,
      c.document_id,
      c.version_id,
      dv.version,
      d.title as document_title,
      c.chunk_index,
      c.page_start,
      c.page_end,
      c.text,
      (1 - (c.embedding <=> query_vector))::double precision as vector_sim,
      case
        when query_text = '' then 0::double precision
        else ts_rank_cd(
          to_tsvector('simple', c.text),
          websearch_to_tsquery('simple', query_text)
        )::double precision
      end as lex
    from public.document_chunks c
    join public.documents d
      on d.workspace_id = c.workspace_id and d.id = c.document_id
    join public.document_versions dv
      on dv.id = c.version_id
     and dv.workspace_id = c.workspace_id
     and dv.document_id = c.document_id
    where c.workspace_id = p_workspace_id
      and d.status = 'ready'
      and d.active_version is not null
      and dv.version = d.active_version
      and c.embedding is not null
      and (
        p_document_ids is null
        or cardinality(p_document_ids) = 0
        or c.document_id = any(p_document_ids)
      )
      and (1 - (c.embedding <=> query_vector)) >= coalesce(p_min_similarity, 0.0)
  )
  select
    candidates.chunk_id,
    candidates.workspace_id,
    candidates.document_id,
    candidates.version_id,
    candidates.version,
    candidates.document_title,
    candidates.chunk_index,
    candidates.page_start,
    candidates.page_end,
    candidates.text,
    (candidates.vector_sim + lexical_weight * least(candidates.lex, 1.0))::double precision as similarity,
    candidates.lex as lexical_score
  from candidates
  order by (candidates.vector_sim + lexical_weight * least(candidates.lex, 1.0)) desc,
           candidates.vector_sim desc
  limit limit_count;
end;
$$;

revoke all on function public.match_document_chunks_hybrid(uuid, text, text, uuid[], integer, double precision, double precision) from public, anon;
grant execute on function public.match_document_chunks_hybrid(uuid, text, text, uuid[], integer, double precision, double precision) to authenticated;
