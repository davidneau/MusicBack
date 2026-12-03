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
    
def listenMusica(id_yt, click, title, artist, user, supabase_db):
    response = (
        supabase_db.table("UserMusic")
        .select("*")
        .eq("id_yt", id_yt)
        .eq("User", user)
        .execute()
    )
    if len(response.data)== 0:
        print("Adding to db")
        response = (
            supabase_db.table("UserMusic")
            .insert({"id_yt": id_yt, "User" : user, "noClicked": 0, "noViews": 1, "Title": title, "Artist": artist})
            .execute()
        )
    else:
        print("increment noViews")
        updateIncrement("noViews", id_yt, user, supabase_db, title, artist)

    if click:
        print("increment noClicked")
        updateIncrement("noClicked", id_yt, user, supabase_db, title, artist)
    return 'OK'

def loadHistoriqueRoute(user, supabase_db):
    print(user)
    response = (
        supabase_db.table("UserMusic")
        .select("*, StatMusic(id_yt, id_clip, Image, Album)")
        .eq("User", user)
        .order("created_at", desc=True)
        .execute()
    )
    [print(i) for i in response.data[:20]]
    return response.data

def updateIncrement(col, id_yt, user, supabase_db, Title, Artist):
    response = (
        supabase_db.table("UserMusic")
        .select({col})
        .eq("User", user)
        .eq("id_yt", id_yt)
        .execute()
    )        
    if (len(response.data) != 0):
        value = response.data[0][col]
        response2 = (
            supabase_db.table("UserMusic")
            .update({col: value + 1})
            .eq("id_yt", id_yt)
            .eq("User", user)
            .execute()
        )
    else:
        response2 = (
            supabase_db.table("UserMusic")
            .insert({"noClicked": 1, "noViews": 1, "id_yt": id_yt, "User": user, "Artist": Artist, "Title": Title})
            .execute()
        )


def normaliser_titre(titre: str) -> str:
    # suppression des parenthèse
    titre = re.sub(r'\([^)]*\)', '', titre).strip()

    # suppression des espaces multiples
    titre = re.sub(r"\s+", " ", titre).strip()

    return titre

