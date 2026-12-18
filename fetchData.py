"""Sources des suggestions (titres proches de celui qu'on écoute).

1. YouTube Music : la radio du titre, c'est-à-dire sa file « À suivre ». Gratuite, sans clé,
   et chaque titre arrive avec son id YouTube : il est jouable tout de suite.
2. Deezer, en secours : la radio de l'artiste (ses titres et ceux d'artistes proches),
   sans id YouTube.

Last.fm (audioscrobbler) n'est plus utilisé : depuis le 1er décembre 2026, toute son API
de lecture, track.getSimilar compris, répond « erreur 33 : Pro Required » sans abonnement Pro.
"""
import requests

from clients import yt
from methods.tracks import normaliser_titre


def _pochetteRadio(track):
    """Pochette de 120 px : assez pour une vignette, légère à charger sur la télé."""
    thumbnails = track.get("thumbnail") or track.get("thumbnails") or []
    for thumbnail in thumbnails:
        if thumbnail.get("width", 0) >= 120:
            return thumbnail["url"]
    return thumbnails[-1]["url"] if thumbnails else None


def radioYTMusic(id_yt, limite=50):
    """Titres de la radio YouTube Music lancée depuis la vidéo id_yt, dans l'ordre de la radio.
    Le premier est en général le titre de départ lui-même."""
    radio = yt.get_watch_playlist(videoId=id_yt, limit=limite)
    titres = []
    for track in radio.get("tracks") or []:
        artistes = [artiste["name"] for artiste in track.get("artists") or [] if artiste.get("name")]
        if not track.get("videoId") or not track.get("title") or not artistes:
            continue
        titres.append({
            "id_yt": track["videoId"],
            "Title": normaliser_titre(track["title"]),
            "Artist": artistes[0],  # artiste principal, comme Deezer et la base
            "Album": (track.get("album") or {}).get("name") or "NA",
            "Image": _pochetteRadio(track),
        })
    return titres


def radioDeezer(artiste, limite=25):
    """Radio Deezer de l'artiste : ses titres et ceux d'artistes proches, sans id YouTube."""
    r = requests.get("https://api.deezer.com/search/artist", params={"q": artiste, "limit": 1}, timeout=10)
    artistes = r.json().get("data") or []
    if not artistes:
        return []
    r = requests.get(f"https://api.deezer.com/artist/{artistes[0]['id']}/radio",
                     params={"limit": limite}, timeout=10)
    return [{"Title": normaliser_titre(track["title_short"]),
             "Artist": track["artist"]["name"],
             "Album": (track.get("album") or {}).get("title") or "NA",
             "Image": (track.get("album") or {}).get("cover_medium")}
            for track in r.json().get("data") or []]
