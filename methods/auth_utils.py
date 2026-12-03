"""Protection des routes par les tokens Supabase Auth.

Remplace flask_jwt_extended :
    @jwt_required()      ->  @login_required
    get_jwt_identity()   ->  get_current_user_id()   (id Supabase de l'utilisateur, un uuid)
                             get_current_pseudo()    (son pseudo, ex. "david")
"""
import logging
from functools import wraps

import httpx
from flask import abort, g, jsonify, make_response, request
from supabase_auth.errors import AuthError, AuthRetryableError

from clients import new_supabase_auth, supabase_db

# Client dédié à la vérification des tokens. get_claims() ne modifie pas son état,
# on peut donc le partager entre toutes les requêtes.
_token_verifier = new_supabase_auth()


def get_bearer_token():
    """Token envoyé par le front dans l'en-tête "Authorization: Bearer <token>"."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    return header.removeprefix("Bearer ").strip() or None


def login_required(route):
    """Refuse la requête (401) si le token Supabase est absent, invalide ou expiré.
    Sinon, l'id de l'utilisateur est disponible via get_current_user_id()."""
    @wraps(route)
    def wrapper(*args, **kwargs):
        token = get_bearer_token()
        if token is None:
            logging.warning(f"401 {request.method} {request.path} : pas de header 'Authorization: Bearer ...'")
            return jsonify(msg="Missing token"), 401
        try:
            claims = _token_verifier.get_claims(token)["claims"]
        except (httpx.TransportError, AuthRetryableError) as ex:
            # Le back n'arrive pas à joindre Supabase : ce n'est pas la faute du token
            logging.error(f"503 {request.method} {request.path} : Supabase Auth injoignable ({type(ex).__name__}: {ex})")
            return jsonify(msg="Auth service unavailable"), 503
        except (AuthError, ValueError, KeyError, TypeError) as ex:
            # AuthError : token refusé par Supabase ou expiré
            # ValueError / KeyError / TypeError : ce n'est pas un JWT valide
            logging.warning(f"401 {request.method} {request.path} : {type(ex).__name__}: {ex}")
            return jsonify(msg="Invalid or expired token"), 401
        g.user_id = claims["sub"]
        return route(*args, **kwargs)
    return wrapper


def get_current_user_id():
    """Id Supabase Auth (uuid) de l'utilisateur connecté. À utiliser sous @login_required."""
    return g.user_id


def get_current_pseudo():
    """Pseudo de l'utilisateur connecté. À utiliser sous @login_required.

    Il est lu dans la table Users à partir de l'id vérifié, et jamais depuis
    user_metadata du token : l'utilisateur peut modifier ses propres métadonnées
    et se ferait alors passer pour un autre pseudo.
    Une seule requête en base par appel HTTP : le résultat est gardé dans flask.g.
    """
    if "pseudo" not in g:
        response = (
            supabase_db.table("Users")
            .select("identifiant")
            .eq("id", g.user_id)
            .execute()
        )
        if not response.data:
            # Compte Supabase sans profil : ne devrait pas arriver (trigger on_auth_user_created)
            abort(make_response(jsonify(msg="Profil introuvable"), 403))
        g.pseudo = response.data[0]["identifiant"]
    return g.pseudo
