-- =============================================================================
-- Passage à Supabase Auth : les comptes vivent désormais dans auth.users
-- (table native de Supabase). La table public."Users" devient une table de
-- profils (pseudo, email, playlists) reliée à auth.users par son id.
--
-- À exécuter dans Supabase > SQL Editor, UNE SEULE FOIS, et seulement APRÈS
-- avoir déployé le back qui utilise SUPABASE_SERVICE_ROLE_KEY (sinon l'ancien
-- back, qui utilise la clé anon, sera bloqué par les règles RLS de l'étape 4).
-- =============================================================================


-- 1. On met l'ancienne table de comptes de côté (rien n'est supprimé).
--    Les anciens comptes ne peuvent plus se connecter : chacun recrée le sien.
alter table public."Users" rename to "Users_old";

-- Si UserMusic avait une clé étrangère vers l'ancienne table, on la retire :
-- la colonne "User" contiendra désormais l'id Supabase Auth (uuid) de l'utilisateur.
do $$
declare
    fk record;
begin
    for fk in
        select conname from pg_constraint
        where conrelid = 'public."UserMusic"'::regclass
          and confrelid = 'public."Users_old"'::regclass
    loop
        execute format('alter table public."UserMusic" drop constraint %I', fk.conname);
    end loop;
end $$;


-- 2. Nouvelle table de profils, reliée aux comptes Supabase Auth.
--    Plus de colonne password : c'est Supabase Auth qui gère les mots de passe.
create table public."Users" (
    id          uuid primary key references auth.users (id) on delete cascade,
    identifiant text not null unique,
    email       text not null,
    "Playlist"  jsonb not null default '{}'::jsonb,
    created_at  timestamptz not null default now()
);


-- 3. Création automatique du profil à chaque inscription.
--    Le back envoie le pseudo dans les métadonnées de l'inscription
--    (options.data.identifiant), le trigger le recopie dans public."Users".
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = ''
as $$
begin
    insert into public."Users" (id, identifiant, email)
    values (new.id, new.raw_user_meta_data ->> 'identifiant', new.email);
    return new;
end;
$$;

create trigger on_auth_user_created
    after insert on auth.users
    for each row execute procedure public.handle_new_user();


-- 4. Row Level Security : sans règle, personne ne peut lire ou écrire ces tables
--    avec la clé anon (qui est publique et a fuité sur GitHub). Le back, lui,
--    utilise la clé service_role, qui passe outre le RLS.
alter table public."Users"     enable row level security;
alter table public."Users_old" enable row level security;
alter table public."UserMusic" enable row level security;
