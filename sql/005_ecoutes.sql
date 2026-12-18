-- =============================================================================
-- Écoutes : compteurs par chanson et historique détaillé.
--
--   StatMusic : "noViews" +1 à chaque écoute, "noClicked" +1 si l'utilisateur
--               a cliqué sur la chanson (sinon elle s'est enchaînée toute seule).
--   UserMusic : une NOUVELLE LIGNE par écoute (noViews = 1, noClicked = 1 ou 0),
--               pour reconstituer l'historique de chacun et faire des stats.
--               Les anciennes lignes, qui cumulaient plusieurs écoutes, restent
--               valables : sum("noViews") par chanson donne toujours le bon total.
--
-- À exécuter dans Supabase > SQL Editor, une seule fois, AVANT de déployer le back
-- qui appelle enregistrer_ecoute (sans la fonction, les écoutes ne sont pas comptées,
-- mais la lecture marche quand même).
-- =============================================================================


-- 1. Compteurs par chanson. Les écoutes déjà comptées dans l'ancienne colonne
--    "views" sont reprises dans "noViews" ("views" n'est plus mise à jour).
alter table public."StatMusic"
    add column if not exists "noViews"   integer not null default 0,
    add column if not exists "noClicked" integer not null default 0;

update public."StatMusic"
set "noViews" = views
where coalesce(views, 0) > "noViews";


-- 2. UserMusic devient un journal : plusieurs lignes par (utilisateur, chanson).
--    Une éventuelle contrainte d'unicité sur ("User", id_yt) est donc retirée.
do $$
declare
    c record;
begin
    for c in
        select con.conname as nom
        from pg_constraint con
        where con.conrelid = 'public."UserMusic"'::regclass
          and con.contype in ('u', 'p')
          and (select array_agg(att.attname::text)
               from unnest(con.conkey) as k(attnum)
               join pg_attribute att on att.attrelid = con.conrelid and att.attnum = k.attnum)
              <@ array['User', 'id_yt']
    loop
        execute format('alter table public."UserMusic" drop constraint %I', c.nom);
    end loop;

    -- index uniques créés sans contrainte
    for c in
        select idx.indexrelid::regclass::text as nom
        from pg_index idx
        where idx.indrelid = 'public."UserMusic"'::regclass
          and idx.indisunique
          and not exists (select 1 from pg_constraint con where con.conindid = idx.indexrelid)
          and (select array_agg(att.attname::text)
               from unnest(idx.indkey::int2[]) as k(attnum)
               join pg_attribute att on att.attrelid = idx.indrelid and att.attnum = k.attnum)
              <@ array['User', 'id_yt']
    loop
        execute format('drop index %s', c.nom);
    end loop;
end $$;

-- l'historique se lit par utilisateur, de la plus récente à la plus ancienne écoute
create index if not exists "UserMusic_User_created_at_idx"
    on public."UserMusic" ("User", created_at desc);

-- le lecteur peut jouer le clip d'une chanson : on la retrouve aussi par son id_clip
create index if not exists "StatMusic_id_clip_idx"
    on public."StatMusic" (id_clip);


-- 3. Une écoute, en une seule requête et sans risque de perdre un +1 quand
--    deux écoutes arrivent en même temps (l'incrément est fait par la base).
--    p_video : id de la vidéo jouée, celui de la chanson (id_yt) ou de son clip (id_clip).
--    Renvoie l'id_yt de la chanson, ou null si elle n'est pas dans StatMusic.
create or replace function public.enregistrer_ecoute(p_user text, p_video text, p_clique boolean)
returns text
language plpgsql
set search_path = public
as $$
declare
    v_id     text;
    v_title  text;
    v_artist text;
begin
    select id_yt, "Title", "Artist" into v_id, v_title, v_artist
    from "StatMusic"
    where id_yt = p_video
       or (id_clip = p_video and id_clip <> 'Not found')  -- « Not found » : chanson sans clip
    order by (id_yt = p_video) desc
    limit 1;

    if v_id is null then
        return null;
    end if;

    update "StatMusic"
    set "noViews"   = "noViews" + 1,
        "noClicked" = "noClicked" + case when p_clique then 1 else 0 end
    where id_yt = v_id;

    insert into "UserMusic" ("User", id_yt, "Title", "Artist", "noViews", "noClicked")
    values (p_user, v_id, v_title, v_artist, 1, case when p_clique then 1 else 0 end);

    return v_id;
end $$;

-- seul le back (clé service_role) peut l'appeler, comme pour les tables (004_rls.sql)
revoke execute on function public.enregistrer_ecoute(text, text, boolean) from public, anon, authenticated;
grant execute on function public.enregistrer_ecoute(text, text, boolean) to service_role;
