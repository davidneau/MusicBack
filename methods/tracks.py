import requests
import re
import os
from dotenv import load_dotenv

load_dotenv()

""" API utilisé = lastFM """

API_KEY = os.environ['LASTFM_API_KEY']
USER_AGENT = 'Dataquest'

def getTrackSearch(searchStr):
    searchStr = epuration(searchStr, "crochets")
    searchStr = epuration(searchStr, "parentheses")
    searchStr = searchStr.replace(":", "")
    print("getTrackSearch searchStr: ", searchStr)

    headers = {
        'user-agent': USER_AGENT
    }

    payloadAT = {
        'api_key': API_KEY,
        'method': 'track.search',
        'track': searchStr,
        'format': 'json'
    }

    r = requests.get('https://ws.audioscrobbler.com/2.0/', headers=headers, params=payloadAT)

    artist = r.json()["results"]["trackmatches"]["track"][0]["artist"]
    title = r.json()["results"]["trackmatches"]["track"][0]["name"].split('-')[1].lstrip()

    print(r.json()["results"]["trackmatches"]["track"][0])

    i = 0
    while "remaster" in title.lower():
        i += 1
        print(i)
        
        artist = r.json()["results"]["trackmatches"]["track"][i]["artist"]
        title = r.json()["results"]["trackmatches"]["track"][i]["name"].split('-')[1].lstrip()


    print("artist :", artist)
    print("title :", title)
    return artist, title
    
HISTORIQUE_MAX_ECOUTES = 1000  # écoutes lues pour construire l'historique affiché


def loadHistoriqueRoute(user, supabase_db):
    """Historique affiché : chaque chanson une seule fois, de la plus récemment écoutée
    à la plus ancienne. UserMusic contient une ligne par écoute (sql/005_ecoutes.sql)."""
    response = (
        supabase_db.table("UserMusic")
        .select("*, StatMusic(id_yt, id_clip, Image, Album)")
        .eq("User", user)
        .order("created_at", desc=True)
        .limit(HISTORIQUE_MAX_ECOUTES)
        .execute()
    )
    dejaVues, historique = set(), []
    for ecoute in response.data:
        if ecoute["id_yt"] not in dejaVues:
            dejaVues.add(ecoute["id_yt"])
            historique.append(ecoute)
    return historique


def normaliser_titre(titre: str) -> str:
    # suppression des parenthèse
    titre = re.sub(r'\([^)]*\)', '', titre).strip()

    # suppression des espaces multiples
    titre = re.sub(r"\s+", " ", titre).strip()

    return titre

