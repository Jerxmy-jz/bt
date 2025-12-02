from flask import Flask, render_template, jsonify, session, redirect, request, url_for, send_from_directory
import urllib.parse
import os
import requests
import sqlite3
from pathlib import Path

from threading import Thread
from main import run_bot # Importamos la función para correr el bot
# --- Configuración ---
DB_PATH = Path("data") / "profiles.db"
app = Flask(__name__)
app.secret_key = os.getenv('FLASK_SECRET', 'change_me')

def get_db_connection():
    """Conecta a la base de datos."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_db():
    # create DB and tables if missing
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS profiles (
            user_id INTEGER NOT NULL,
            guild_id INTEGER NOT NULL,
            reputation INTEGER DEFAULT 0,
            bio TEXT,
            xp INTEGER DEFAULT 0,
            level INTEGER DEFAULT 0,
            credits INTEGER DEFAULT 0,
            profile_color TEXT,
            profile_bg_url TEXT,
            PRIMARY KEY (user_id, guild_id)
        )
    """)
    conn.commit()
    conn.close()


# ensure DB exists at import/startup
_ensure_db()

# --- Rutas de la API ---

@app.route('/')
def index():
    """Página de inicio que renderiza la plantilla de perfil."""
    return render_template('profile.html')


@app.route('/login')
def login():
    """Initiate OAuth with Discord.

    Optional query parameter 'next' can be used to specify where to redirect after login
    (we only allow internal paths starting with '/') to avoid open redirect attacks.
    """
    client_id = os.getenv('DISCORD_CLIENT_ID')
    redirect_uri = url_for('callback', _external=True)
    if not client_id:
        return "Discord OAuth not configured. Set DISCORD_CLIENT_ID in environment.", 500

    # accept a small 'next' param (e.g. '/?user_id=123&guild_id=456') and send it as state
    next_path = request.args.get('next') or request.args.get('user_id') and request.url
    state = None
    # Build a safe state param only if it begins with / or contains user_id/guild_id
    raw_next = request.args.get('next') or None
    if raw_next:
        if raw_next.startswith('/'):
            state = urllib.parse.quote_plus(raw_next)
    else:
        # Accept user_id + guild_id as explicit params (used by !profileedit links)
        uid = request.args.get('user_id')
        gid = request.args.get('guild_id')
        if uid and gid:
            state = urllib.parse.quote_plus(f"/?user_id={uid}&guild_id={gid}")

    scope = 'identify'
    authorize_url = f"https://discord.com/api/oauth2/authorize?client_id={client_id}&redirect_uri={redirect_uri}&response_type=code&scope={scope}"
    if state:
        authorize_url += f"&state={state}"
    return redirect(authorize_url)


@app.route('/callback')
def callback():
    code = request.args.get('code')
    if not code:
        return 'No code provided', 400
    client_id = os.getenv('DISCORD_CLIENT_ID')
    client_secret = os.getenv('DISCORD_CLIENT_SECRET')
    redirect_uri = url_for('callback', _external=True)
    token_url = 'https://discord.com/api/oauth2/token'
    data = {
        'client_id': client_id,
        'client_secret': client_secret,
        'grant_type': 'authorization_code',
        'code': code,
        'redirect_uri': redirect_uri,
    }
    headers = {'Content-Type': 'application/x-www-form-urlencoded'}
    r = requests.post(token_url, data=data, headers=headers)
    if r.status_code != 200:
        return f'Failed to fetch token: {r.text}', 400
    token = r.json().get('access_token')
    if not token:
        return 'No access token in response', 400
    # fetch user
    user = requests.get('https://discord.com/api/users/@me', headers={'Authorization': f'Bearer {token}'})
    if user.status_code != 200:
        return f'Failed to fetch user info: {user.text}', 400
    user_data = user.json()
    session['discord_user'] = user_data

    # Try to return the 'state' parameter if present and safe
    state = request.args.get('state')
    if state:
        try:
            dest = urllib.parse.unquote_plus(state)
            if dest.startswith('/'):
                return redirect(dest)
        except Exception:
            pass

    return redirect(url_for('index'))


@app.route('/logout')
def logout():
    session.pop('discord_user', None)
    return redirect(url_for('index'))

# profile endpoint (GET + POST handled below in profile_api)


@app.route('/api/me')
def api_me():
    user = session.get('discord_user')
    if not user:
        return jsonify({'error': 'not_authenticated'}), 401
    return jsonify(user)


@app.route('/api/profile/<int:user_id>/<int:guild_id>', methods=['GET', 'POST'])
def profile_api(user_id, guild_id):
    # Allow GET (existing) and POST for updates by the logged-in user
    try:
        conn = get_db_connection()
        if request.method == 'GET':
            profile = conn.execute(
                "SELECT * FROM profiles WHERE user_id = ? AND guild_id = ?",
                (user_id, guild_id)
            ).fetchone()
            conn.close()
            if profile:
                return jsonify(dict(profile))
            else:
                return jsonify({"error": "Perfil no encontrado"}), 404

        # POST -> update profile; must be authenticated and match user id
        if not session.get('discord_user') or int(session['discord_user']['id']) != int(user_id):
            conn.close()
            return jsonify({'error': 'forbidden'}), 403

        body = request.json or {}
        bio = body.get('bio')
        profile_color = body.get('profile_color')
        profile_bg_url = body.get('profile_bg_url')

        # create record if not exists
        conn.execute("INSERT OR IGNORE INTO profiles (user_id, guild_id) VALUES (?, ?)", (user_id, guild_id))
        if bio is not None:
            conn.execute("UPDATE profiles SET bio = ? WHERE user_id = ? AND guild_id = ?", (bio, user_id, guild_id))
        if profile_color is not None:
            conn.execute("UPDATE profiles SET profile_color = ? WHERE user_id = ? AND guild_id = ?", (profile_color, user_id, guild_id))
        if profile_bg_url is not None:
            conn.execute("UPDATE profiles SET profile_bg_url = ? WHERE user_id = ? AND guild_id = ?", (profile_bg_url, user_id, guild_id))

        conn.commit()
        profile = conn.execute("SELECT * FROM profiles WHERE user_id = ? AND guild_id = ?", (user_id, guild_id)).fetchone()
        conn.close()
        return jsonify(dict(profile))
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/uploads/<path:filename>')
def uploads(filename):
    folder = os.path.join('data', 'profile_images')
    return send_from_directory(folder, filename)


@app.route('/api/upload-bg', methods=['POST'])
def upload_bg():
    if not session.get('discord_user'):
        return jsonify({'error': 'not_authenticated'}), 401
    user_id = session['discord_user']['id']
    if 'file' not in request.files:
        return jsonify({'error': 'no_file'}), 400
    f = request.files['file']
    filename = f.filename
    allowed = ('.png', '.jpg', '.jpeg', '.gif', '.webp')
    if not filename or not any(filename.lower().endswith(ext) for ext in allowed):
        return jsonify({'error': 'invalid_file_type'}), 400

    folder = os.path.join('data', 'profile_images')
    os.makedirs(folder, exist_ok=True)
    # safe filename: use user_id.ext
    ext = os.path.splitext(filename)[1]
    dest = os.path.join(folder, f'{user_id}{ext}')
    f.save(dest)

    # update DB profile_bg_url to point to /uploads/<filename>
    url = url_for('uploads', filename=f'{user_id}{ext}', _external=True)
    # update all guilds for this user (or you could require guild selection)
    conn = get_db_connection()
    conn.execute("UPDATE profiles SET profile_bg_url = ? WHERE user_id = ?", (url, int(user_id)))
    conn.commit()
    conn.close()
    return jsonify({'url': url})

def run_web_server():
    """Función para ejecutar el servidor Flask."""
    # El host '0.0.0.0' permite que sea accesible desde fuera de tu PC si lo alojas en un servidor.
    app.run(host='0.0.0.0', port=5000)

if __name__ == '__main__':
    # Iniciar el bot de Discord en un hilo separado
    bot_thread = Thread(target=run_bot, daemon=True)
    bot_thread.start()
    print("Iniciando el bot de Discord...")

    # Iniciar el servidor web en el hilo principal
    print("Servidor web iniciado en http://127.0.0.1:5000")
    run_web_server()
