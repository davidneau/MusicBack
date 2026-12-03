-- =============================================================================
-- Historique (UserMusic) : la colonne "User" contient désormais le PSEUDO de
-- l'utilisateur (Users.identifiant) au lieu de son uuid Supabase.
--
-- À exécuter dans Supabase > SQL Editor, une seule fois, après 001_supabase_auth.sql.
-- =============================================================================


-- 1. Les lignes déjà écrites avec l'uuid (pendant tes tests) sont converties en pseudo.
update public."UserMusic" as um
set "User" = u.identifiant
from public."Users" as u
where um."User" = u.id::text;


-- 2. Clé étrangère de UserMusic."User" vers Users.identifiant :
--    - on update cascade : si un pseudo change un jour, l'historique suit automatiquement
--    - on delete cascade : si un compte est supprimé, son historique part avec lui
--      (sinon quelqu'un qui reprendrait ce pseudo hériterait de l'historique)
--    - not valid : les anciennes lignes (pseudos des comptes d'avant la migration)
--      ne sont pas vérifiées ; la contrainte s'applique à toutes les nouvelles lignes.
alter table public."UserMusic"
    add constraint "UserMusic_User_fkey"
    foreign key ("User") references public."Users" (identifiant)
    on update cascade
    on delete cascade
    not valid;
