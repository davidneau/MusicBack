from fetchData import radioYTMusic, radioDeezer
import json
import threading
from concurrent.futures import ThreadPoolExecutor
import requests
from methods.tracks import loadHistoriqueRoute, normaliser_titre
from methods.deezer import getTrackSearchDeezer, getTrackSearchDeezerAll
from flask import request, Blueprint, jsonify
from methods.auth_utils import login_required, get_current_pseudo
from clients import supabase_db, youtube, yt
import time
import logging
import re
import urllib

music_bp = Blueprint("music", __name__)

# Pendant une recherche, YT Music est interrogé en parallèle de Deezer
_executeur = ThreadPoolExecutor(max_workers=4)
DELAI_MAX_YT_MUSIC = 5  # secondes : au-delà, la recherche répond sans attendre YT Music

NB_SUGGESTIONS = 25      # titres renvoyés, préchargés dans la file du lecteur
MIN_SUGGESTIONS_YT = 5   # en dessous, la radio Deezer complète


@music_bp.route('/getSimilarTrack/<string:search>/<string:id_yt>/<string:date>/<string:Title>/<string:Artist>')
@login_required
def getSimilarTrackRoute(search, id_yt, date, Title, Artist):
    """Suggestions pour le titre en cours (id_yt) : la radio YouTube Music, complétée si besoin
    par la radio Deezer de l'artiste. Réponse : {"Result": [lignes StatMusic], "source": ...}.
    (search et date ne servent plus : gardés pour que l'adresse appelée par le front ne change pas.)"""
    dejaVus = {_cle(Title, Artist)}  # pas le titre en cours dans ses propres suggestions

    try:
        radio = _executeur.submit(radioYTMusic, id_yt).result(timeout=DELAI_MAX_YT_MUSIC)
    except Exception as ex:
        logging.info(f"Radio YT Music indisponible pour {id_yt} : {ex!r}")
        radio = []
    suggestions = _sansDoublons([t for t in radio if t["id_yt"] != id_yt], dejaVus)[:NB_SUGGESTIONS]
    suggestions = enregistrerSuggestions(suggestions)
    sources = ["ytmusic"] if suggestions else []

    if len(suggestions) < MIN_SUGGESTIONS_YT:
        try:
            deezer = _sansDoublons(radioDeezer(Artist), dejaVus)
            complement = suggestionsDeezerEnBase(deezer)[:NB_SUGGESTIONS - len(suggestions)]
            suggestions += complement
            if complement:
                sources.append("deezer")
        except Exception as ex:
            logging.info(f"Radio Deezer indisponible pour « {Artist} » : {ex!r}")

    logging.info(f"suggestions pour « {Title} - {Artist} » : {len(suggestions)} ({'+'.join(sources) or 'aucune'})")
    return {"Result": suggestions, "source": "+".join(sources) or None}


def _sansDoublons(tracks, dejaVus):
    """Retire les titres déjà vus (même titre et même artiste) ; complète dejaVus au passage."""
    uniques = []
    for track in tracks:
        cle = _cle(track["Title"], track["Artist"])
        if cle not in dejaVus:
            dejaVus.add(cle)
            uniques.append(track)
    return uniques


def enregistrerSuggestions(tracks):
    """Remplace chaque titre de la radio par sa ligne StatMusic s'il est déjà en base
    (même id, ou même titre et artiste sous un autre id), et ajoute les autres à StatMusic :
    le lecteur retrouve chaque titre par son id (getMusicFromVideoID) quand il passe au suivant."""
    if not tracks:
        return []
    try:
        parId = {m["id_yt"]: m for m in supabase_db.table("StatMusic").select("*")
                 .in_("id_yt", [t["id_yt"] for t in tracks]).execute().data}
        parCle = {m["track_key"]: m for m in supabase_db.table("StatMusic").select("*")
                  .in_("track_key", [trackKey(t) for t in tracks]).execute().data}
    except Exception as ex:
        # jouables quand même ; seul le titre ne s'affichera pas au passage dans le lecteur
        logging.info(f"Lecture de StatMusic impossible : {ex!r}")
        return tracks

    resultat, nouveaux, ids = [], [], set()
    for track in tracks:
        ligne = parId.get(track["id_yt"]) or parCle.get(trackKey(track))
        if ligne is None:
            ligne = ligneStatMusic(track)
            nouveaux.append(ligne)
        if ligne["id_yt"] not in ids:  # deux versions d'un titre peuvent mener à la même ligne
            ids.add(ligne["id_yt"])
            resultat.append(ligne)

    if nouveaux:
        try:
            supabase_db.table("StatMusic").upsert(nouveaux, ignore_duplicates=True).execute()
            threading.Thread(target=majClips, args=(nouveaux,), daemon=True).start()
        except Exception as ex:
            logging.info(f"Enregistrement des suggestions impossible : {ex!r}")
    return resultat


def suggestionsDeezerEnBase(tracks):
    """Titres de la radio Deezer déjà en base (seuls ceux-là ont un id YouTube), dans l'ordre
    de la radio. Les autres sont cherchés en arrière-plan pour les prochaines fois."""
    if not tracks:
        return []
    enBase = {m["track_key"]: m for m in supabase_db.table("StatMusic").select("*")
              .in_("track_key", [trackKey(t) for t in tracks]).execute().data}
    manquants = [t for t in tracks if trackKey(t) not in enBase]
    if manquants:
        threading.Thread(target=completerEnArrierePlan, args=([], manquants), daemon=True).start()
    return [enBase[trackKey(t)] for t in tracks if trackKey(t) in enBase]


@music_bp.route('/loadHistorique/')
@login_required
def loadHistorique():
    return loadHistoriqueRoute(get_current_pseudo(), supabase_db)


@music_bp.post('/ecoute')
@login_required
def ecoute():
    """Une écoute : le lecteur l'envoie chaque fois qu'un titre démarre.
    Corps : {"id": "<vidéo jouée : id_yt ou id_clip>", "clicked": true si l'utilisateur a cliqué dessus}.
    StatMusic : noViews +1, et noClicked +1 si cliqué. UserMusic : une ligne de plus (historique)."""
    data = request.get_json(silent=True) or {}
    video = data.get("id")
    if not isinstance(video, str) or not video:
        return jsonify(msg="id requis"), 400
    try:
        id_yt = enregistrerEcoute(video, data.get("clicked") is True)
    except Exception as ex:
        logging.info(f"Écoute de {video} non enregistrée : {ex!r}")
        return jsonify(msg="Écoute non enregistrée"), 503
    if id_yt is None:
        return jsonify(msg="Titre inconnu"), 404
    return jsonify(id_yt=id_yt), 200


def enregistrerEcoute(video, clique):
    """Compte l'écoute (fonction SQL enregistrer_ecoute, sql/005_ecoutes.sql).
    Renvoie l'id_yt de la chanson, ou None si la vidéo n'est pas dans StatMusic."""
    reponse = supabase_db.rpc("enregistrer_ecoute",
                              {"p_user": get_current_pseudo(), "p_video": video, "p_clique": clique}).execute()
    return reponse.data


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

    enregistrerEcoute(id_yt, bool(payload.get("Clicked")))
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


def _pochette(chansonYT):
    """Plus grande pochette d'un résultat YT Music (120 px pour une chanson)."""
    thumbnails = chansonYT.get("thumbnails") or []
    return thumbnails[-1]["url"] if thumbnails else None


def rechercheYTOfficielle(searchStr):
    """Secours par l'API officielle YouTube Data v3.
    Quota limité (une recherche = 100 unités sur 10 000 par jour) : à garder pour les clics."""
    resultats = youtube.search().list(q=searchStr, part="snippet", type="video", maxResults=1).execute()
    items = resultats.get("items", [])
    if not items:
        raise ValueError(f"Aucune vidéo trouvée sur YouTube pour : {searchStr}")
    return {"id_yt": items[0]["id"]["videoId"],
            "img": items[0]["snippet"]["thumbnails"]["default"]["url"],
            "album": None}


def chercherChanson(searchStr, secours=False):
    """Id YouTube, pochette et album d'une chanson, via YT Music.
    Avec secours=True, bascule sur l'API officielle si YT Music plante ou ne trouve rien."""
    try:
        # filter="songs" : sans filtre, le 1er résultat peut être un single/album, sans videoId
        resultats = yt.search(searchStr, filter="songs", limit=10)
        if resultats:
            chanson = resultats[0]
            return {"id_yt": chanson["videoId"],
                    "img": _pochette(chanson),
                    "album": (chanson.get("album") or {}).get("name")}
        erreur = ValueError(f"Aucune chanson trouvée sur YT Music pour : {searchStr}")
    except Exception as ex:
        erreur = ex

    if not secours:
        raise erreur
    logging.info(f"YT Music en échec ({erreur!r}), bascule sur l'API officielle")
    return rechercheYTOfficielle(searchStr)


def chercherClip(searchStr):
    """Id du clip officiel s'il existe, sinon "Not found"."""
    try:
        resultsClip = yt.search(searchStr + " Clip Video", filter="videos", limit=10)
    except Exception as ex:
        logging.info(f"Recherche du clip impossible : {ex!r}")
        return "Not found"
    if resultsClip and resultsClip[0]["title"].lower() in searchStr.lower():
        return resultsClip[0]["videoId"]
    return "Not found"


def search1Music(searchStr):
    logging.info(f"Recherche YT: {searchStr}")
    chanson = chercherChanson(searchStr)
    return {"id_yt": chanson["id_yt"], "img": chanson["img"], "clipId": chercherClip(searchStr)}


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
    # l'écoute n'est pas comptée ici : le lecteur l'envoie à /ecoute quand le titre démarre
    if len(response.data) != 0:
        return response.data[0]

    # Pas encore en base : on cherche l'id maintenant (~1 s) au lieu d'attendre le thread
    # d'arrière-plan. Si YT Music est en panne, l'API officielle prend le relais.
    try:
        chanson = chercherChanson(Title + " - " + Artist, secours=True)
    except Exception as ex:
        logging.info(f"Musique introuvable « {Title} - {Artist} » : {ex!r}")
        return "Not in BDD"

    try:
        # l'id peut déjà être en base sous un autre nom : on garde alors la ligne telle quelle
        response = supabase_db.table("StatMusic").select("*").eq("id_yt", chanson["id_yt"]).execute()
        if len(response.data) != 0:
            music = response.data[0]
        else:
            music = ligneStatMusic({"id_yt": chanson["id_yt"], "Title": normaliser_titre(Title), "Artist": Artist,
                                    "Album": chanson["album"] or "NA", "Image": chanson["img"]})
            supabase_db.table("StatMusic").upsert(music, ignore_duplicates=True).execute()
            threading.Thread(target=majClips, args=([music],)).start()
    except Exception as ex:
        # la musique reste jouable même si l'enregistrement a échoué
        logging.info(f"Enregistrement de « {Title} - {Artist} » impossible : {ex!r}")
        music = {"id_yt": chanson["id_yt"], "Title": Title, "Artist": Artist, "Image": chanson["img"]}
    return music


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
    # Deezer fournit la liste et les noms (ceux de la base). YT Music, lancé en parallèle,
    # fournit directement les id YouTube jouables. S'il échoue, la recherche marche quand même.
    futurYT = _executeur.submit(yt.search, searchStr, filter="songs", limit=20)
    musics = getTrackSearchDeezerAll(searchStr)
    try:
        chansonsYT = futurYT.result(timeout=DELAI_MAX_YT_MUSIC)
    except Exception as ex:
        logging.info(f"YT Music indisponible pour « {searchStr} » : {ex!r}")
        chansonsYT = []

    # un même titre peut revenir plusieurs fois chez Deezer (single + album)
    uniques = {}
    for music in musics:
        uniques.setdefault(trackKey(music), music)

    existing = (
        supabase_db
        .table("StatMusic")
        .select("*")
        .in_("track_key", list(uniques))
        .execute()
    )
    enBase = {music["track_key"]: music for music in existing.data}
    manquantes = [music for key, music in uniques.items() if key not in enBase]

    trouvees, introuvables = associerYT(manquantes, chansonsYT)
    logging.info(f"recherche « {searchStr} » : {len(enBase)} en base, {len(trouvees)} trouvées sur YT Music, "
                 f"{len(introuvables)} sans id")

    if trouvees:
        # enregistrées tout de suite : getMusic doit pouvoir les retrouver dès le clic
        lignes = {track["id_yt"]: ligneStatMusic(track) for track in trouvees}
        try:
            supabase_db.table("StatMusic").upsert(list(lignes.values()), ignore_duplicates=True).execute()
        except Exception as ex:
            logging.info(f"Enregistrement des titres trouvés impossible : {ex!r}")
    if trouvees or introuvables:
        threading.Thread(target=completerEnArrierePlan, args=(trouvees, introuvables)).start()

    preparees = {key: prepaMusic(music) for key, music in enBase.items()}
    preparees.update({trackKey(track): prepaMusic(track) for track in trouvees})
    preparees.update({trackKey(track): prepaMusic(track, withYTID=False) for track in introuvables})
    # dans l'ordre de pertinence de Deezer
    return [preparees[key] for key in uniques if key in preparees]


def trackKey(music):
    return music["Artist"].lower() + "|" + music["Title"].lower()


def _cle(titre, artiste):
    """Clé pour comparer un titre Deezer et une chanson YT Music."""
    return (normaliser_titre(titre).replace("’", "'").lower(),
            artiste.replace("’", "'").strip().lower())


def associerYT(tracks, chansonsYT):
    """Associe chaque titre Deezer à la chanson YT Music de même titre ayant le même artiste
    (Deezer ne donne que l'artiste principal, YT Music la liste complète).
    Renvoie (trouvées, avec id_yt et Image ; introuvables)."""
    index = {}
    for chanson in chansonsYT:
        if not chanson.get("videoId"):
            continue
        for artiste in chanson.get("artists") or []:
            if artiste.get("name"):
                index.setdefault(_cle(chanson.get("title", ""), artiste["name"]), chanson)

    trouvees, introuvables = [], []
    for track in tracks:
        chanson = index.get(_cle(track["Title"], track["Artist"]))
        if chanson:
            trouvees.append({**track, "id_yt": chanson["videoId"], "Image": _pochette(chanson) or track.get("Image")})
        else:
            introuvables.append(track)
    return trouvees, introuvables


def ligneStatMusic(track):
    """Ligne StatMusic d'un nouveau titre. id_clip est rempli plus tard par majClips."""
    return {"id_yt": track["id_yt"], "Title": track["Title"], "Artist": track["Artist"],
            "Album": track.get("Album") or "NA", "Image": track.get("Image")}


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
    else:
        # pas encore d'id YouTube : au clic, le front le demande à getMusic (cas "none")
        videoDict["id"] = "none"
        videoDict["img"] = music.get("Image")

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


def completerEnArrierePlan(trouvees, introuvables):
    """Après une recherche : cherche l'id des titres absents des résultats YT Music,
    puis le clip de chaque nouveau titre. Chaque titre est enregistré dès qu'il est traité."""
    nouveaux = list(trouvees)
    for track in introuvables:
        time.sleep(1)
        try:
            # pas de secours ici : le quota de l'API officielle est gardé pour les clics
            chanson = chercherChanson(track["Title"] + " - " + track["Artist"])
            ligne = ligneStatMusic({**track, "id_yt": chanson["id_yt"], "Image": chanson["img"]})
            supabase_db.table("StatMusic").upsert(ligne, ignore_duplicates=True).execute()
            nouveaux.append(ligne)
        except Exception as ex:
            logging.info(f"Ajout de « {track['Title']} - {track['Artist']} » impossible : {ex!r}")
    majClips(nouveaux)


def majClips(tracks):
    """Cherche le clip de chaque titre, sans écraser un clip déjà connu."""
    for track in tracks:
        time.sleep(1)
        clip = chercherClip(track["Title"] + " - " + track["Artist"])
        try:
            (supabase_db.table("StatMusic").update({"id_clip": clip})
             .eq("id_yt", track["id_yt"]).is_("id_clip", "null").execute())
        except Exception as ex:
            logging.info(f"Mise à jour du clip de {track['id_yt']} impossible : {ex!r}")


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
