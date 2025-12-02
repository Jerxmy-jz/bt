# Discord Bot

Proyecto de ejemplo para un bot de Discord con comandos de moderación y reproducción de música.

Requisitos:
- Python 3.10+
- `ffmpeg` instalado y en el `PATH` (https://ffmpeg.org)

Instalación:

```powershell
python -m pip install -r requirements.txt
copy .env.example .env
# Edita .env y añade tu token en DISCORD_TOKEN
```

Uso:

```powershell
python main.py
```

Comandos principales:
- `!play <url o búsqueda>`: encola y reproduce una canción.
- `!stop`, `!skip`, `!queue`, `!join`, `!leave`.
- Moderación: `!ban`, `!kick`, `!mute`, `!unmute`.
- Misc: `!ping`, `!avatar`, `!banner`.

Notas:
- Asegúrate de habilitar `Message Content Intent` y `Server Members Intent` en el portal de desarrolladores de Discord para tu bot.
- Para streaming fiable en producción considera usar Lavalink o un host externo para ffmpeg.
