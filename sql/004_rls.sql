-- =============================================================================
-- Sécurité : verrouille l'accès direct à la base via l'API Supabase.
--
-- Principe : personne ne parle à la base directement. Les fronts passent par le
-- back Flask, et le back utilise la clé service_role, qui passe outre le RLS et
-- les droits retirés ci-dessous. La clé anon (publique) ne sert plus qu'à la
-- connexion / inscription via Supabase Auth, qui n'est pas concernée ici.
--
-- À exécuter dans Supabase > SQL Editor. Sans risque pour le back.
-- =============================================================================


-- 1. RLS sur toutes les tables exposées par l'API.
--    StatMusic était entièrement publique (lecture ET écriture avec la clé anon) :
--    c'est elle qui déclenchait les emails "security vulnerabilities detected".
--    Pour les autres, c'est déjà le cas : on le réaffirme (sans effet si déjà actif).
alter table public."StatMusic" enable row level security;
alter table public."Users"     enable row level security;
alter table public."UserMusic" enable row level security;
alter table public."Playlist"  enable row level security;

-- Aucune policy n'est créée volontairement : sans policy, le RLS refuse tout
-- aux rôles anon et authenticated. Le Security Advisor l'affiche en simple
-- information ("RLS Enabled No Policy"), ce n'est pas une vulnérabilité.


-- 2. Défense en profondeur : les rôles anon et authenticated perdent tout droit
--    sur ces tables. Même si quelqu'un désactive le RLS par erreur un jour,
--    elles resteront inaccessibles avec la clé anon.
revoke all on table
    public."StatMusic",
    public."Users",
    public."UserMusic",
    public."Playlist"
from anon, authenticated;


-- 3. Même chose, automatiquement, pour les tables créées plus tard dans public
--    (par défaut, Supabase donne tous les droits à anon et authenticated).
alter default privileges for role postgres in schema public
    revoke all on tables from anon, authenticated;


-- 4. La fonction du trigger d'inscription (001_supabase_auth.sql) s'exécute avec
--    les droits de son propriétaire (security definer) : personne ne doit pouvoir
--    l'appeler directement. Le trigger, lui, continue de fonctionner.
revoke execute on function public.handle_new_user() from public, anon, authenticated;
