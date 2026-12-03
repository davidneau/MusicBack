from fetchData import getSimilarTrack
import json
import threading
import requests
from methods.tracks import listenMusica, loadHistoriqueRoute, normaliser_titre, updateIncrement
from methods.deezer import getTrackSearchDeezer, getTrackSearchDeezerAll
from flask import request, Blueprint
from methods.auth_utils import login_required, get_current_pseudo
from clients import supabase_db, youtube, yt
import time
import logging
import re
import urllib
import random

music_bp = Blueprint("music", __name__)

SuggestionMusics = []

@music_bp.route('/getSimilarTrack/<string:search>/<string:id_yt>/<string:date>/<string:Title>/<string:Artist>')
@login_required
def getSimilarTrackRoute(search, id_yt, date, Title, Artist):
    global SuggestionMusics
    logging.info("get Similar Tracks Route")

    try:
        similarTrack = getSimilarTrack(search)
        logging.info(similarTrack)

        updateIncrement("noViews", id_yt, get_current_pseudo(), supabase_db, Title, Artist)

        if len(similarTrack["Result"]) == 0:
            return similarTrack
        print("a")
        SuggestionMusics = similarTrack["Result"]
        if isinstance(SuggestionMusics, dict):
            SuggestionMusics = [SuggestionMusics]
        if similarTrack["source"] == "audioscrobbler":
            for i in SuggestionMusics:
                print(i)
                i["Title"] = i["name"]
                i["Artist"] = i["artist"]["name"]
        print("a")
        if similarTrack == "None":
            if SuggestionMusics == []:
                response = (
                    supabase_db.table("UserMusic")
                    .select("*")
                    .eq("User", get_current_pseudo())
                    .execute()
                )
                choice = random.randint(0, len(response.data))
                return {"music": response.data[choice], "Result": response.data}
            else:
                choice = random.randint(0, len(SuggestionMusics))
                return {"music": SuggestionMusics[choice], "Result": SuggestionMusics}

        print("a")
        titleMusics = [normaliser_titre(i["Title"].lower()) for i in SuggestionMusics]
        artistsMusics = [i["Artist"].lower() for i in SuggestionMusics]

        logging.info([artist.lower() + "|" + title.lower() for (title, artist) in zip(titleMusics, artistsMusics)])
        existing = (
            supabase_db
            .table("StatMusic")
            .select("*")
            .in_("track_key",
                 [artist.lower() + "|" + title.lower() for (title, artist) in zip(titleMusics, artistsMusics)])
            .execute()
        )
        missing_tracks = [
            track for track in SuggestionMusics
            if track["Artist"].lower() + "|" + track["Title"].lower() not in [music["track_key"] for music in
                                                                              existing.data]
        ]

        print("a")
        logging.info(len(missing_tracks))
        logging.info(existing.data)
        return {"Result": existing.data}
    except Exception as Ex:
        logging.info(f"exception : {Ex}")
        return "500 error"


@music_bp.route('/loadHistorique/')
@login_required
def loadHistorique():
    return loadHistoriqueRoute(get_current_pseudo(), supabase_db)


def listenMusic(id_yt, click, title, artist):
    listenMusica(id_yt, click, title, artist, get_current_pseudo(), supabase_db)
    return "OK"


def insertMusic2(id_yt, title, artist, album, img):
    response = (
        supabase_db.table("StatMusic")
        .insert({"id_yt": id_yt, "views": 1, "Title": title, "Artist": artist, "Album": album, "Image": img})
        .execute()
    )
    return response.data


# Route pour enregistrer une musique dans la bdd
@music_bp.route('/insertMusic/', methods=['POST'])
@login_required
def insertMusic():
    logging.info(request.data)
    payload = json.loads(request.data.decode('utf-8'))
    logging.info(payload)
    if "title" in payload:
        searchStr = payload["title"] + "-" + payload["artist"]
    else:
        searchStr = payload["searchStr"]

    artist, title, album = getTrackSearchDeezer(searchStr)
    id_yt = payload["id_yt"]

    response = (
        supabase_db.table("StatMusic")
        .select("*")
        .eq("id_yt", id_yt)
        .execute()
    )

    if "img" in payload:
        img = payload["img"]

    # app.cur.execute(f"SELECT * FROM public.\"StatMusic\" WHERE id_yt='{id_yt}'")
    if (len(response.data) == 0):
        logging.info(id_yt)
        logging.info(title)
        logging.info(artist)
        logging.info(album)

        response = (
            supabase_db.table("StatMusic")
            .insert({"id_yt": id_yt, "views": 1, "Title": title, "Artist": artist, "Album": album, "Image": img})
            .execute()
        )
        # app.cur.execute(f"INSERT INTO public.\"StatMusic\" (id_yt, views, \"Title\", \"Artist\", \"Album\") VALUES ('{id_yt}', 1, '{title.replace("'", '"')}', '{artist.replace("'", '"')}', '{album.replace("'", '"')}')")
        # app.conn.commit()
    else:
        response = (
            supabase_db.table("StatMusic")
            .update({"views": response.data[0]["views"] + 1})
            .eq("id_yt", id_yt)
            .execute()
        )
        # app.cur.execute(f"UPDATE public.\"StatMusic\" SET views = views + 1 WHERE id_yt='{id_yt}'")
        # app.conn.commit()

    listenMusic(id_yt, payload["Clicked"], title, artist)
    return ""


# Route pour enregistrer une musique dans la bdd
def cleanName(name):
    artist, title, album = getTrackSearchDeezer(name)
    return [artist, title, album]


@music_bp.route('/searchYT/<searchStr>')
@login_required
def searchYT(searchStr, first=False):
    """
    Recherche des vidéos sur YouTube avec l'API YouTube Data v3.

    :param api_key: str - Clé API YouTube Data v3
    :param requete: str - Terme de recherche
    :param max_resultats: int - Nombre maximum de résultats
    :return: list - Liste de dicts contenant titre, id vidéo et URL
    """

    # Requête vers l'API
    requete_api = youtube.search().list(
        q=searchStr,
        part="snippet",
        type="video",
        maxResults=20
    )

    resultats = requete_api.execute()

    if first:
        return {"id_yt": resultats.get("items", [])[0]["id"]["videoId"],
                "img": resultats.get("items", [])[0]["snippet"]["thumbnails"]["default"]["url"]}

    videos = []
    for item in resultats.get("items", []):
        if item["id"]["kind"] != "youtube#video":
            continue  # on saute tout ce qui n'est pas une vidéo
        titre = item["snippet"]["title"]
        video_id = item["id"]["videoId"]
        url = f"https://www.youtube.com/watch?v={video_id}"

        videoDict = {
            "titre": titre,
            "id": video_id,
            "url": url,
            "img": item["snippet"]["thumbnails"]["default"]["url"]
        }

        try:
            artist, title, album = cleanName(titre)
            videoDict["titre"] = artist + " - " + title
            videoDict["title"] = title
            videoDict["artist"] = artist
            videoDict["album"] = album
        except Exception as ex:
            logging.info(ex)
        videos.append(videoDict)

    thread = threading.Thread(target=insertDataVideoIntoDBB, args=(videos,))
    thread.start()

    return videos


def search1Music(searchStr):
    logging.info(f"Recherche YT: {searchStr}")
    try:
        results = yt.search(searchStr, limit=10)
    except:
        time.sleep(2)
        results = yt.search(searchStr, limit=10)

    try:
        resultsClip = yt.search(searchStr + " Clip Video", filter="videos", limit=10)
    except Exception as ex:
        logging.info(f"ex : {ex}")
        time.sleep(2)
        resultsClip = yt.search(searchStr + " Clip Video", filter="videos", limit=10)
    logging.info(results[0]["title"] + "-" + results[0]["artists"][0]["name"])
    clipId = "Not found"
    if len(resultsClip) > 0 and resultsClip[0]["title"].lower() in searchStr.lower():
        logging.info(f"add {resultsClip[0]}")
        clipId = resultsClip[0]["videoId"]
    resultJSON = {"id_yt": results[0].get("videoId"), "img": results[0]["thumbnails"][0].get("url"), "clipId": clipId}
    # logging.info(f"Trouvé: {resultJSON}")
    return resultJSON


@music_bp.route('/getMusicFromVideoID')
@login_required
def getMusicFromVideoID():
    Id = request.args.get("id")
    response = (
        supabase_db.table("StatMusic")
        .select("*")
        .like("id_yt", Id)
        .execute()
    )
    if len(response.data) != 0:
        return response.data[0]
    else:
        response = (
            supabase_db.table("StatMusic")
            .select("*")
            .like("id_clip", Id)
            .execute()
        )
        if len(response.data) != 0:
            return response.data[0]
        else:
            return "not found"


@music_bp.route('/getMusic')
@login_required
def getMusic():
    Artist = request.args.get("artist")
    Title = request.args.get("title")
    response = (
        supabase_db.table("StatMusic")
        .select("*")
        .like("Title", Title)
        .like("Artist", Artist)
        .execute()
    )
    if len(response.data) != 0:
        listenMusic(response.data[0]["id_yt"], True, Title, Artist)
        return response.data[0]
    else:
        for i in range(100):
            time.sleep(2)
            response = (
                supabase_db.table("StatMusic")
                .select("*")
                .eq("Title", Title)
                .eq("Artist", Artist)
                .execute()
            )
            if len(response.data) != 0:
                listenMusic(response.data[0]["id_yt"], True, Title, Artist)
                return response.data[0]
        return "Not in BDD"


def normalize(s):
    s = s.replace("/", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return urllib.parse.quote(s)


@music_bp.route('/getLyrics')
@login_required
def getLyrics():
    logging.info("get Lyrics")
    Artist = normalize(request.args.get("artist"))
    Title = normalize(request.args.get("title"))
    logging.info(Artist)
    logging.info(Title)
    try:
        logging.info(f"https://lrclib.net/api/get?artist_name={Artist}&track_name={Title}")
        response = requests.get(f"https://lrclib.net/api/get?artist_name={Artist}&track_name={Title}")
    except:
        logging.info(f"https://api.lyrics.ovh/v1/{Artist}/{Title}")
        response = requests.get(f"https://api.lyrics.ovh/v1/{Artist}/{Title}")
        if "error" in response or response.status_code != 200:
            return "lyrics not found"
        else:
            return json.loads(response.text)["lyrics"]

    if response.json()["name"] == "TrackNotFound" or response.status_code != 200:
        logging.info(f"https://api.lyrics.ovh/v1/{Artist}/{Title}")
        response = requests.get(f"https://api.lyrics.ovh/v1/{Artist}/{Title}")
        if "error" in response or response.status_code != 200:
            return "lyrics not found"
        else:
            return json.loads(response.text)["lyrics"]
    else:
        return json.loads(response.text)["plainLyrics"]


@music_bp.route('/searchMusic/<searchStr>/<string:date>')
@login_required
def searchMusic(searchStr, date):
    musics = getTrackSearchDeezerAll(searchStr)
    titleMusics = [music["Title"].lower() for music in musics]
    artistsMusics = [music["Artist"].lower() for music in musics]
    existing = (
        supabase_db
        .table("StatMusic")
        .select("*")
        .in_("track_key", [artist.lower() + "|" + title.lower() for (title, artist) in zip(titleMusics, artistsMusics)])
        .execute()
    )
    missing_tracks = [
        track for track in musics
        if track["Artist"].lower() + "|" + track["Title"].lower() not in [music["track_key"] for music in existing.data]
    ]
    print('existing', len(existing.data))
    print('missing', len(missing_tracks))

    if len(missing_tracks) > 0:
        thread = threading.Thread(target=insertDataVideoIntoDBB2, args=(missing_tracks,))
        thread.start()

    ResultList = [prepaMusic(music, withYTID=False) for music in missing_tracks]
    preparedMusicExisting = [prepaMusic(music) for music in existing.data]
    preparedMusicExisting.extend(ResultList)
    return preparedMusicExisting


def prepaMusic(music, YTmusique={}, withYTID=True):
    videoDict = {}

    if withYTID:
        if YTmusique:
            videoDict["img"] = YTmusique["img"]
        else:
            videoDict["img"] = music["Image"]

        if YTmusique:
            video_id = YTmusique["id_yt"]
        else:
            video_id = music["id_yt"]
        videoDict["url"] = f"https://www.youtube.com/watch?v={video_id}"
        videoDict["id"] = video_id

    if 'id_clip' in music and music["id_clip"] != "Not found" and music["id_clip"] != None:
        videoDict["id_clip"] = music["id_clip"]
    else:
        videoDict["id_clip"] = "Not found"
    videoDict["titre"] = music["Artist"] + " - " + music["Title"]
    videoDict["title"] = music["Title"]
    videoDict["artist"] = music["Artist"]
    videoDict["album"] = music["Album"]
    print(videoDict)
    return videoDict


def insertDataVideoIntoDBB2(videos):
    ResultVideos = []
    for video in videos:
        time.sleep(1)

        try:
            YTmusique = search1Music(video["Title"] + " - " + video["Artist"])
        except Exception as ex:
            logging.info(f"Exception recherche: {ex}")
            continue

        video["Title"] = normaliser_titre(video["Title"])
        video["id_yt"] = YTmusique["id_yt"]
        video["Image"] = YTmusique["img"]
        video["id_clip"] = YTmusique["clipId"]

        if video["id_yt"] not in [videor["id_yt"] for videor in ResultVideos]:
            ResultVideos.append(video)

    supabase_db.table("StatMusic").upsert(ResultVideos).execute()


def insertDataVideoIntoDBB(videos, From="search"):
    if From == "Sugg":
        time.sleep(5)
    t0 = time.time()
    for video in videos:
        logging.info("insert Data Video Into BDD", video)
        logging.info("-----------------------")
        logging.info(video)
        logging.info("time")
        logging.info(str(time.time() - t0))
        time.sleep(1)

        if From == "search":
            videoTitle = video["Title"]
            videoArtist = video["Artist"]
        else:
            videoTitle = video["name"]
            videoArtist = video["artist"]["name"]

        try:
            YTmusique = search1Music(videoTitle + " - " + videoArtist)
        except Exception as ex:
            logging.info(f"Exception recherche: {ex}")
            continue

        if "Album" not in video:
            video["Album"] = "NA"

        videoTitle = normaliser_titre(videoTitle)
        videoTitle = videoTitle.replace("'", "''")

        logging.info(videoTitle)
        logging.info(videoArtist)

        response = (
            supabase_db.table("StatMusic")
            .select("*")
            .eq("Title", videoTitle)
            .eq("Artist", videoArtist)
            .execute()
        )

        if (len(response.data)) == 0:
            try:

                response2 = (
                    supabase_db.table("StatMusic")
                    .select("*")
                    .eq("id_yt", YTmusique["id_yt"])
                    .execute()
                )
                if len(response2.data) != 0:
                    supabase_db.table("StatMusic").delete().eq("id_yt", YTmusique["id_yt"]).execute()

                data = {"id_yt": YTmusique["id_yt"], "views": 0, "Title": videoTitle, "Artist": videoArtist,
                        "Album": video["Album"], "Image": YTmusique["img"], "id_clip": YTmusique["clipId"]}
                logging.info(f"inserting : {data}")
                response = (
                    supabase_db.table("StatMusic")
                    .insert(data)
                    .execute()
                )
                logging.info("video registered")
            except Exception as e:
                logging.info(e)
    logging.info("-----------------------")


def normaliserLesTitres(liste):
    resultat = []
    vus = []

    for item in liste:
        item["title_normalize"] = normaliser_titre(item["title"])
        if item["title_normalize"] not in vus:
            vus.append(item["title_normalize"])
            resultat.append(item)

    return resultat


def normaliser_tout_les_titres():
    all_tracks = []
    BATCH_SIZE = 1000  # nombre de lignes par requête
    ind = 0

    while True:

        # Récupération d'un batch
        response = (
            supabase_db
            .table("StatMusic")
            .select("*")
            .is_("id_clip", "null")
            .limit(BATCH_SIZE)
            .execute()
        )

        batch = response.data
        if not batch:
            break  # plus de données

        for music in batch:
            ind += 1
            print(ind)
            try:
                YTmusic = search1Music(music["Artist"] + " - " + music["Title"])
            except:
                continue

            if (music["id_clip"] == "Not found" or music["id_clip"] == None) and YTmusic["clipId"] != "Not Found":
                supabase_db.table("StatMusic").update({"id_clip": YTmusic["clipId"]}).eq("id_yt",
                                                                                          music["id_yt"]).execute()
            else:
                supabase_db.table("StatMusic").update({"id_clip": "Not found"}).eq("id_yt", music["id_yt"]).execute()
