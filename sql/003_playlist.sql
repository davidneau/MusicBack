-- =============================================================================
-- Table Playlist : une ligne par playlist.
--   "User"   : pseudo du propriétaire (Users.identifiant)
--   "Name"   : nom de la playlist (unique pour un même utilisateur)
--   "ids_yt" : liste des id YouTube des morceaux, dans l'ordre de la playlist
--
-- À exécuter dans Supabase > SQL Editor, une seule fois, après 002_usermusic_pseudo.sql.
-- Si tu crées la table à la main dans le Table Editor, garde exactement ces noms
-- de colonnes (avec les majuscules) et le type text[] pour "ids_yt".
-- =============================================================================


-- 1. La table
create table public."Playlist" (
    id         bigint generated always as identity primary key,
    "User"     text   not null
               references public."Users" (identifiant)
               on update cascade      -- si le pseudo change, ses playlists suivent
               on delete cascade,     -- si le compte est supprimé, ses playlists aussi
    "Name"     text   not null,
    ids_yt     text[] not null default '{}',
    created_at timestamptz not null default now(),
    unique ("User", "Name")           -- pas deux playlists du même nom pour un utilisateur
);

-- Même règle que les autres tables : rien avec la clé anon, le back passe par service_role
alter table public."Playlist" enable row level security;


-- 2. Reprise des playlists déjà créées dans l'ancienne colonne Users."Playlist"
--    (un objet JSON {"nom de la playlist": ["idYT1", "idYT2", ...]})
insert into public."Playlist" ("User", "Name", ids_yt)
select u.identifiant,
       p.key,
       array(select jsonb_array_elements_text(p.value))
from public."Users" as u,
     jsonb_each(u."Playlist") as p
where jsonb_typeof(p.value) = 'array'
on conflict ("User", "Name") do nothing;

-- Une fois que tout marche, l'ancienne colonne ne sert plus :
-- alter table public."Users" drop column "Playlist";
