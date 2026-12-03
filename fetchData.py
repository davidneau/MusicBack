import requests
import json
import os
from dotenv import load_dotenv
from methods.deezer import getTrackSearchDeezer, getRecommendationDeezer
from urllib.parse import quote

load_dotenv()

def jprint(obj):
    # create a formatted string of the Python JSON object
    text = json.dumps(obj, sort_keys=True, indent=4)
    print(text)

def getSimilarTrackLastFM(artist, title, album):
    
    API_KEY = os.environ['LASTFM_API_KEY']
    USER_AGENT = 'Dataquest'

    headers = {'user-agent': USER_AGENT}

    payloadGS = {
        'api_key': API_KEY,
        'method': 'track.getSimilar',
        'track': quote(title),
        'artist': quote(artist),
        "autocorrect": 1,
        'format': 'json'
    }

    r = requests.get('https://ws.audioscrobbler.com/2.0/', headers=headers, params=payloadGS)

    # En cas d'erreur (morceau inconnu...), Last.fm renvoie {"error": ..., "message": ...}
    # sans clé "similartracks" : on renvoie alors une liste vide pour basculer sur Deezer
    return r.json().get("similartracks", {}).get("track", [])


def getSimilarTrack(searchStr):
    print("getSimilarTrack :", searchStr)

    artist, title, album, id = getTrackSearchDeezer(searchStr)

    print("resultGetSimTrack :", artist)
    print("resultGetSimTrack :", title)
    print("resultGetSimTrack :", album)

    lastFM = getSimilarTrackLastFM(artist, title, album)

    if len(lastFM) != 0:
        return {"Result": lastFM, "source": "audioscrobbler"}
    else:
        chanson = getRecommendationDeezer(artist)
        return {"Result": chanson, "source": "deezer"}