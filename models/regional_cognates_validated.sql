{{ config(
    materialized='table',
    tags=['regional_linguistics', 'phase_4']
) }}

with source as (
    select * from main.regional_cognates
),

cleaned_cognates as (
    select
        id,
        lower(trim(english_anchor)) as english_anchor,
        nullif(trim(kh_lemma), '') as kh_lemma,
        nullif(trim(th_lemma), '') as th_lemma,
        nullif(trim(lo_lemma), '') as lo_lemma,
        nullif(trim(vi_lemma), '') as vi_lemma,
        lower(trim(cognate_type)) as cognate_type,
        coalesce(confidence_score, 1.0) as confidence_score,
        updated_at
    from source
    where english_anchor is not null
),

evaluated as (
    select
        *,
        case
            when kh_lemma is not null and th_lemma is not null and lo_lemma is not null and vi_lemma is not null
                then 'complete_quadlingual'
            when kh_lemma is not null and (th_lemma is not null or lo_lemma is not null or vi_lemma is not null)
                then 'partial_regional'
            else 'isolated_anchor'
        end as cognate_completeness
    from cleaned_cognates
)

select * from evaluated
