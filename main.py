from flask_cors import CORS
from flask import Flask
from routes.playlist import playlist_bp
from routes.auth import  auth_bp
from routes.music import music_bp
import logging
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s -%(message)s"
)
# httpx (utilisé par le client Supabase) écrit une ligne "HTTP Request: ..." à chaque appel :
# on ne garde que ses avertissements et ses erreurs
logging.getLogger("httpx").setLevel(logging.WARNING)

app = Flask(__name__)

# Activer CORS pour toutes les routes et pour toutes les origines.
# max_age : le navigateur garde la réponse à la pré-vérification (requête OPTIONS)
# pendant 10 minutes au lieu de la refaire avant chaque appel
CORS(app, resources={r"/*": {"origins": "*"}}, max_age=600)

# Routes regroupées par thème (dossier routes/)
app.register_blueprint(playlist_bp)
app.register_blueprint(auth_bp)
app.register_blueprint(music_bp)


# Lancer l'application
if __name__ == '__main__':
    app.run(host="0.0.0.0", port=5000, debug=True)

