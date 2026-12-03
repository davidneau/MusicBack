import logging

from flask import Blueprint, request, jsonify
from supabase_auth.errors import AuthApiError, AuthError, AuthWeakPasswordError

from clients import new_supabase_auth, supabase_db
from methods.auth_utils import get_bearer_token, get_current_user_id, login_required

auth_bp = Blueprint("auth", __name__)


def session_to_json(session):
    """Tokens renvoyés au front après connexion, inscription ou renouvellement.
    access_token : à envoyer dans "Authorization: Bearer ..." (expire au bout d'1 h par défaut)
    refresh_token : à envoyer à /refresh pour obtenir un nouvel access_token"""
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "expires_in": session.expires_in,
        "expires_at": session.expires_at,
    }


@auth_bp.post('/login')
def login():
    data = request.get_json(silent=True) or {}
    identifiant = data.get('identifiant')
    password = data.get('password')
    if not identifiant or not password:
        return jsonify(msg="identifiant et password requis"), 400

    # Supabase Auth connecte par email : on retrouve l'email à partir du pseudo
    response = (
        supabase_db.table("Users")
        .select("email")
        .eq("identifiant", identifiant)
        .execute()
    )
    if not response.data:
        return jsonify(msg="Invalid credentials"), 401

    try:
        auth = new_supabase_auth().sign_in_with_password({
            "email": response.data[0]["email"],
            "password": password,
        })
    except AuthApiError as ex:
        if ex.code == "email_not_confirmed":
            return jsonify(msg="Email not confirmed"), 403
        logging.info(f"connexion refusée pour {identifiant} : {ex.code}")
        return jsonify(msg="Invalid credentials"), 401

    return jsonify(session_to_json(auth.session)), 200


# Inscription. L'URL reste /signIn car c'est celle qu'appellent les fronts (signInUser).
@auth_bp.post('/signIn')
def register():
    data = request.get_json(silent=True) or {}
    identifiant = (data.get('identifiant') or "").strip()
    email = (data.get('email') or "").strip()
    password = data.get('password')
    if not identifiant or not email or not password:
        return jsonify(msg="identifiant, email et password requis"), 400

    existing = (
        supabase_db.table("Users")
        .select("id")
        .eq("identifiant", identifiant)
        .execute()
    )
    if existing.data:
        return jsonify(msg="Identifiant déjà utilisé"), 409

    try:
        # Le profil (table Users) est créé automatiquement par le trigger
        # on_auth_user_created à partir de options.data.identifiant (voir sql/001_supabase_auth.sql)
        auth = new_supabase_auth().sign_up({
            "email": email,
            "password": password,
            "options": {"data": {"identifiant": identifiant}},
        })
    except AuthWeakPasswordError as ex:
        return jsonify(msg="Mot de passe trop faible", reasons=ex.reasons), 400
    except AuthApiError as ex:
        if ex.code in ("user_already_exists", "email_exists"):
            return jsonify(msg="Email déjà utilisé"), 409
        status = ex.status if 400 <= ex.status < 500 else 400
        return jsonify(msg=ex.message), status

    if auth.session is None:
        # La confirmation d'email est activée dans Supabase (Authentication > Sign In / Providers > Email) :
        # pas de session tant que l'utilisateur n'a pas cliqué sur le lien reçu par email
        return jsonify(msg="Compte créé, confirme ton email avant de te connecter"), 201
    return jsonify(session_to_json(auth.session)), 201


@auth_bp.post('/refresh')
def refresh():
    data = request.get_json(silent=True) or {}
    refresh_token = data.get('refresh_token')
    if not refresh_token:
        return jsonify(msg="refresh_token requis"), 400

    try:
        auth = new_supabase_auth().refresh_session(refresh_token)
    except AuthError:
        return jsonify(msg="Session expirée, reconnecte-toi"), 401

    # Le refresh_token change à chaque renouvellement : le front doit stocker le nouveau
    return jsonify(session_to_json(auth.session)), 200


@auth_bp.post('/logout')
@login_required
def logout():
    try:
        # scope="local" : ne déconnecte que cet appareil (web, TV et mobile ont chacun leur session)
        new_supabase_auth().admin.sign_out(get_bearer_token(), scope="local")
    except AuthError as ex:
        logging.info(f"logout : {ex.message}")
    return "", 204


@auth_bp.get('/tests')
def test():
    return 'Test OK', 200


@auth_bp.get('/profile')
@login_required
def profile():
    response = (
        supabase_db.table("Users")
        .select("identifiant, email")
        .eq("id", get_current_user_id())
        .execute()
    )
    if not response.data:
        return jsonify(msg="Profil introuvable"), 404
    return jsonify(user=response.data[0]["identifiant"], email=response.data[0]["email"]), 200
