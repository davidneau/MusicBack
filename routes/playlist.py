import logging

from flask import Blueprint, jsonify, request
from googleapiclient.errors import HttpError
from postgrest.exceptions import APIError

from clients import supabase_db, youtube
from methods.auth_utils import login_required, get_current_pseudo

playlist_bp = Blueprint("playlist", __name__)

# Table Playlist (voir sql/003_playlist.sql) : une ligne par playlist
#   "User"   : pseudo du propriétaire (Users.identifiant)
#   "Name"   : nom de la playlist (unique pour un même utilisateur)
#   "ids_yt" : liste des id YouTube des morceaux, dans l'ordre de la playlist


def find_playlist(name):
    """Playlist `name` de l'utilisateur connecté, ou None si elle n'existe pas."""
    response = (
        supabase_db.table("Playlist")
        .select("*")
        .eq("User", get_current_pseudo())
        .eq("Name", name)
        .execute()
    )
    return response.data[0] if response.data else None


def save_ids(playlist, ids_yt):
    """Enregistre la nouvelle liste d'id YouTube d'une playlist."""
    (
        supabase_db.table("Playlist")
        .update({"ids_yt": ids_yt})
        .eq("id", playlist["id"])
        .execute()
    )


@playlist_bp.post('/createPlaylist')
@login_required
def createPlaylist():
    """Crée une playlist vide, ou pré-remplie avec une playlist YouTube.
    Corps : {"nomPlaylist": "...", "playlistID": "<id d'une playlist YouTube, optionnel>"}"""
    data = request.get_json(silent=True) or {}
    name = (data.get("nomPlaylist") or "").strip()
    if not name:
        return jsonify(msg="nomPlaylist requis"), 400
    if find_playlist(name):
        return jsonify(msg="Une playlist porte déjà ce nom"), 409

    ids_yt = []
    if data.get("playlistID"):
        try:
            ids_yt = getVideosIdFromPlaylistYT(data["playlistID"])
        except HttpError as ex:
            logging.info(f"import de la playlist YouTube {data['playlistID']} impossible : {ex}")
            return jsonify(msg="Playlist YouTube introuvable"), 400

    try:
        response = (
            supabase_db.table("Playlist")
            .insert({"User": get_current_pseudo(), "Name": name, "ids_yt": ids_yt})
            .execute()
        )
    except APIError as ex:
        if ex.code == "23505":  # contrainte unique ("User", "Name") : créée entre-temps par une autre requête
            return jsonify(msg="Une playlist porte déjà ce nom"), 409
        raise

    logging.info(f"playlist '{name}' créée pour {get_current_pseudo()} ({len(ids_yt)} morceaux)")
    return jsonify(response.data[0]), 201


@playlist_bp.post('/renamePlaylist')
@login_required
def renamePlaylist():
    """Renomme une playlist de l'utilisateur connecté (ses morceaux ne changent pas).
    Corps : {"nomPlaylist": "<nom actuel>", "nouveauNom": "<nouveau nom>"}"""
    data = request.get_json(silent=True) or {}
    old_name = data.get("nomPlaylist")
    new_name = (data.get("nouveauNom") or "").strip()
    if not old_name or not new_name:
        return jsonify(msg="nomPlaylist et nouveauNom requis"), 400

    playlist = find_playlist(old_name)
    if playlist is None:
        return jsonify(msg="Playlist introuvable"), 404
    if new_name == old_name:
        return jsonify(playlist), 200
    if find_playlist(new_name):
        return jsonify(msg="Une playlist porte déjà ce nom"), 409

    try:
        response = (
            supabase_db.table("Playlist")
            .update({"Name": new_name})
            .eq("id", playlist["id"])
            .execute()
        )
    except APIError as ex:
        if ex.code == "23505":  # contrainte unique ("User", "Name") : nom pris entre-temps par une autre requête
            return jsonify(msg="Une playlist porte déjà ce nom"), 409
        raise

    logging.info(f"playlist '{old_name}' renommée en '{new_name}' pour {get_current_pseudo()}")
    return jsonify(response.data[0]), 200


@playlist_bp.post('/addSongToPlaylist')
@login_required
def addSongToPlaylist():
    """Ajoute un morceau à la fin d'une playlist.
    Corps : {"nomPlaylist": "...", "videoID": "<id YouTube>"}"""
    data = request.get_json(silent=True) or {}
    video_id = data.get("videoID")
    if not video_id or not data.get("nomPlaylist"):
        return jsonify(msg="nomPlaylist et videoID requis"), 400

    playlist = find_playlist(data["nomPlaylist"])
    if playlist is None:
        return jsonify(msg="Playlist introuvable"), 404

    if video_id not in playlist["ids_yt"]:  # pas de doublon dans une playlist
        playlist["ids_yt"].append(video_id)
        save_ids(playlist, playlist["ids_yt"])
    return jsonify(playlist), 200


@playlist_bp.post('/getPlaylist/')
@login_required
def getPlaylist():
    """Toutes les playlists de l'utilisateur, avec le détail de leurs morceaux (table StatMusic).
    Réponse : {"Playlist": {"<nom de la playlist>": [<morceau>, ...], ...}}"""
    playlists = (
        supabase_db.table("Playlist")
        .select("Name, ids_yt")
        .eq("User", get_current_pseudo())
        .order("created_at")
        .execute()
    ).data

    # On récupère les morceaux de toutes les playlists d'un coup (par paquets de 100 id,
    # pour ne pas dépasser la longueur maximale d'une URL) au lieu d'une requête par playlist
    all_ids = list({video_id for pl in playlists for video_id in pl["ids_yt"]})
    songs_by_id = {}
    for start in range(0, len(all_ids), 100):
        formatted_ids = "(" + ",".join(f'"{video_id}"' for video_id in all_ids[start:start + 100]) + ")"
        songs = (
            supabase_db.table("StatMusic")
            .select("*")
            .or_(f"id_yt.in.{formatted_ids},id_clip.in.{formatted_ids}")
            .execute()
        ).data
        for song in songs:
            # un morceau peut être enregistré dans une playlist par son id audio ou par son id de clip
            songs_by_id[song["id_yt"]] = song
            if song.get("id_clip") and song["id_clip"] != "Not found":
                songs_by_id.setdefault(song["id_clip"], song)

    result = {}
    for pl in playlists:
        songs, seen = [], set()
        for video_id in pl["ids_yt"]:  # on garde l'ordre de la playlist
            song = songs_by_id.get(video_id)
            if song and song["id_yt"] not in seen:
                seen.add(song["id_yt"])
                songs.append(song)
        result[pl["Name"]] = songs
    return jsonify(Playlist=result), 200


@playlist_bp.post('/deleteSongFromPlaylist')
@login_required
def deleteSongFromPlaylist():
    """Retire un morceau d'une playlist.
    Corps : {"playlist": "<nom de la playlist>", "music_id": "<id YouTube, audio ou clip>"}"""
    data = request.get_json(silent=True) or {}
    music_id = data.get("music_id")
    if not music_id or not data.get("playlist"):
        return jsonify(msg="playlist et music_id requis"), 400

    playlist = find_playlist(data["playlist"])
    if playlist is None:
        return jsonify(msg="Playlist introuvable"), 404

    # Le morceau peut être enregistré dans la playlist via son id audio ou son id de clip :
    # on retire les deux
    ids_to_remove = {music_id}
    songs = (
        supabase_db.table("StatMusic")
        .select("id_yt, id_clip")
        .or_(f"id_yt.eq.{music_id},id_clip.eq.{music_id}")
        .execute()
    ).data
    for song in songs:
        ids_to_remove.update({song["id_yt"], song.get("id_clip")})

    save_ids(playlist, [video_id for video_id in playlist["ids_yt"] if video_id not in ids_to_remove])
    return 'OK'


def getVideosIdFromPlaylistYT(playlist_id):
    video_ids = []
    request = youtube.playlistItems().list(
        part="contentDetails",
        playlistId=playlist_id,
        maxResults=50
    )

    while request:
        response = request.execute()

        for item in response.get("items", []):
            video_id = item.get("contentDetails", {}).get("videoId")
            if video_id:
                video_ids.append(video_id)

        request = youtube.playlistItems().list_next(
            request, response
        )

    return video_ids

def prepaMusicPlaylist(musicId):
    response = (
            supabase_db.table("StatMusic")
            .select("*")
            .eq("id_yt", musicId)
            .execute()
    )
    if len(response.data) == 0:
        request = youtube.videos().list(
            part="snippet,contentDetails,statistics,status,player,topicDetails,recordingDetails,liveStreamingDetails,localizations",
            id=musicId
        )
        responseYT = request.execute()
        if not responseYT["items"]:
            logging.info("Video not found")
        else:
            snippet = responseYT["items"][0]["snippet"]
            json = {
                "Title": snippet["title"],
                "img": snippet["thumbnails"]["default"]["url"],
                "id": musicId
            }
            return json
    else:
        return response.data[0]
