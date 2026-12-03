"""Clients partagés vers les services externes (BDD Supabase, YouTube).

Ils sont centralisés ici pour que main.py et les fichiers du dossier routes/
puissent les importer sans import circulaire.
"""
import os

from dotenv import load_dotenv
from googleapiclient.discovery import build
from supabase import Client, ClientOptions, create_client
from ytmusicapi import YTMusic

load_dotenv()

SUPABASE_URL = os.environ['SUPABASE_URL']

# Connexion à la base de données Supabase, avec la clé service_role.
# Cette clé passe outre les règles RLS : elle ne doit JAMAIS quitter le back.
supabase_db: Client = create_client(SUPABASE_URL, os.environ['SUPABASE_SERVICE_ROLE_KEY'])


def new_supabase_auth():
    """Renvoie un client Supabase Auth neuf, à utiliser pour UNE opération
    (connexion, inscription, renouvellement de token...).

    Ne jamais appeler sign_in / sign_up / refresh_session sur supabase_db :
    le client garderait la session de l'utilisateur, et toutes les requêtes
    en base qui suivent partiraient avec son token au lieu de la clé du back.
    """
    options = ClientOptions(
        auto_refresh_token=False,  # sinon le back renouvellerait la session dans le dos du front
        persist_session=False,
    )
    return create_client(SUPABASE_URL, os.environ['SUPABASE_KEY'], options=options).auth


# API YouTube Data v3 (recherche, playlists, infos vidéo)
youtube = build("youtube", "v3", developerKey=os.environ['YOUTUBE_API_KEY'])

# YouTube Music (pas d'auth nécessaire pour juste chercher)
yt = YTMusic()
