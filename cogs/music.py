"""Music cog — merged clean single-file implementation.

Contains a small helper used by tests (SimpleYTDL) and a compact full-feature
Music cog with a per-guild player loop.
"""

import os
import asyncio
import datetime
from typing import Optional, Dict, Any
import shutil

import discord
from discord.ext import commands
import yt_dlp

from .spotify_helper import SpotifyHelper
EMBED_IMAGE_URL = os.getenv('EMBED_IMAGE_URL')
MUSIC_DEBUG = bool(os.getenv('MUSIC_DEBUG'))


def _music_debug(msg: str) -> None:
    if MUSIC_DEBUG:
        try:
            print(f"[music DEBUG] {msg}")
        except Exception:
            pass


class YTDLSource:
    ytdl_format_options = {
        'format': 'bestaudio/best',
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'default_search': 'ytsearch',
        'skip_download': True,
        'outtmpl': '%(id)s.%(ext)s', # Use a simple filename format
        'nocheckcertificate': True,
    }

    ffmpeg_options = {
        'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
        'options': '-vn'
    }

    ytdl = yt_dlp.YoutubeDL(ytdl_format_options)

    # Instancia separada para playlists, con 'noplaylist' desactivado.
    ytdl_playlist_options = ytdl_format_options.copy()
    ytdl_playlist_options['noplaylist'] = False
    ytdl_playlist_options['extract_flat'] = 'in_playlist' # Extrae solo las URLs, más rápido.
    ytdl_playlist = yt_dlp.YoutubeDL(ytdl_playlist_options)

    # Instancia para obtener información detallada de un video individual.
    ytdl_single_video_options = ytdl_format_options.copy()
    ytdl_single_video = yt_dlp.YoutubeDL(ytdl_single_video_options)
    @classmethod
    async def from_url(cls, url: str, loop: Optional[asyncio.AbstractEventLoop] = None, allow_playlist: bool = True, extractor: yt_dlp.YoutubeDL = None) -> Optional[Dict[str, Any]]:
        loop = loop or asyncio.get_event_loop()

        try:
            s = str(url).strip()
            is_plain = not (s.startswith('http://') or s.startswith('https://') or (':' in s and '\\' not in s))
        except Exception:
            is_plain = False

        query = f'ytsearch1:{url}' if is_plain else url
        _music_debug(f"from_url: query={query!r} is_plain={is_plain}")
        
        _extractor = extractor or cls.ytdl

        try:
            data = await loop.run_in_executor(None, lambda: _extractor.extract_info(query, download=False))
        except Exception as e:
            _music_debug(f"yt-dlp extract error: {e}")
            return None

        if not data:
            return None

        # If extract_info returned entries this may be a playlist or search result.
        if 'entries' in data and data['entries']:
            # if caller disallowed playlists and the extractor signals a playlist, bail
            data = data['entries'][0]

        url_val = data.get('url')
        if not url_val:
            formats = data.get('formats') or []
            best = None
            for f in formats:
                if not f.get('acodec') or f.get('acodec') == 'none':
                    continue
                cand = f.get('url')
                if not cand:
                    continue
                abr = f.get('abr') or 0
                if best is None or abr > (best.get('abr') or 0):
                    best = f
            if best:
                url_val = best.get('url')

        return {
            'webpage_url': data.get('webpage_url') or data.get('id'),
            'title': data.get('title'),
            'url': url_val,
            'duration': data.get('duration'),
            'thumbnail': data.get('thumbnail')
        }

    @classmethod
    async def from_playlist_url(cls, url: str, loop: Optional[asyncio.AbstractEventLoop] = None) -> Optional[Dict[str, Any]]:
        """Extrae todas las entradas de una URL de lista de reproducción."""
        loop = loop or asyncio.get_event_loop()
        try:
            # No uses ytsearch para URLs de playlists explícitas
            data = await loop.run_in_executor(None, lambda: cls.ytdl_playlist.extract_info(url, download=False))
        except Exception as e:
            _music_debug(f"yt-dlp playlist extract error: {e}")
            return None

        if not data or 'entries' not in data or not data['entries']:
            return None

        # Devuelve el título de la playlist y la lista de entradas
        return {
            'title': data.get('title', 'Lista de reproducción de YouTube'),
            'entries': data['entries']
        }

    @staticmethod
    def is_youtube_playlist_url(url: str) -> bool:
        """Comprueba si una URL es una lista de reproducción de YouTube."""
        if isinstance(url, str):
            # Un enlace es una playlist si es una URL de playlist explícita
            # o si es un video que inicia un mix (contiene 'list=' pero no 'index=').
            is_playlist_link = 'youtube.com/playlist?list=' in url
            is_mix_link = 'watch?v=' in url and '&list=' in url and '&index=' not in url
            return is_playlist_link or is_mix_link
        return False


class MusicPlayer:
    def __init__(self, ctx: commands.Context):
        self.bot = ctx.bot
        self._guild = ctx.guild
        self._channel = ctx.channel
        self.queue: asyncio.Queue = asyncio.Queue()
        self.current = None
        self.voice = None
        # many tests set .voice_client directly, keep both names in sync
        self.voice_client = None
        
        self.last_played = None
        self.last_requester = None
        self.played_urls = []

        self.background_fetch_task = None
        self.next_song = asyncio.Event()
        self.loop = asyncio.get_running_loop()
        self.player_task = asyncio.create_task(self.player_loop())

    async def player_loop(self):
        """El bucle principal del reproductor.
        Espera un item de la cola y lo reproduce. La lógica 'after' se encarga de
        limpiar y permitir que el bucle procese la siguiente canción.
        """
        while True:
            # Espera la señal para procesar la siguiente canción.
            # Esta señal es la clave para que el bucle sepa cuándo actuar.
            self.next_song.clear()
            await self.next_song.wait()

            try:
                # Intenta obtener el siguiente item de la cola. Si está vacía, no hace nada y espera la próxima señal.
                item = self.queue.get_nowait()
            except asyncio.QueueEmpty:
                # La cola está vacía, el bucle volverá a esperar a que se añada una canción
                # y se active `self.next_song.set()`.
                continue
            except Exception as e: # Captura otros posibles errores de la cola
                await asyncio.sleep(5) # Wait a bit before retrying
                continue

            # ensure voice connection
            try:
                if not self.voice_client or not self.voice_client.is_connected():
                    requester = item.get('requester')
                    if requester and getattr(requester, 'author', None) and requester.author.voice and requester.author.voice.channel:
                        vc = await requester.author.voice.channel.connect(self_deaf=True)
                        self.voice = vc
                        self.voice_client = vc
                    else:
                        raise RuntimeError('No voice channel to connect to')
            except Exception as e:
                await self._channel.send(embed=discord.Embed(title='Error: no pude conectar al canal de voz', description=str(e), color=discord.Color.red()))
                self.current = None
                continue

            source_info = item.get('info')
            # Si la información es parcial (de una playlist) o no existe, la obtenemos.
            if not source_info or not source_info.get('url'):
                # Usa la instancia de ytdl que permite playlists para resolver URLs individuales
                # que puedan contener 'list=' en sus parámetros.
                _music_debug(f"Re-fetching info for {item.get('query')}")
                source_info = await self.bot.get_cog('Music').from_url(item.get('query'), use_playlist_extractor=True)
                if not source_info:
                    await self._channel.send(embed=discord.Embed(title='Error al reproducir', description=f"No se pudo obtener información para: {item.get('query')}", color=discord.Color.red()))
                    self.current = None
                    continue

            # Doble comprobación por si la re-extracción falló.
            if not source_info.get('url'):
                await self._channel.send(embed=discord.Embed(title='Error de reproducción', description=f"No se encontró una URL reproducible para: {item.get('query')}", color=discord.Color.red()))
                self.current = None
                continue

            try:
                source = discord.FFmpegPCMAudio(source_info['url'], **YTDLSource.ffmpeg_options)

                def after(err):
                    # Esta función se llama cuando la canción termina o es saltada.
                    # Limpia el estado actual y permite que el player_loop tome la siguiente canción.
                    self.current = None
                    # Si la cola está vacía, intenta activar el autoplay.
                    # Si el autoplay tiene éxito, encolará una canción y activará `next_song`.
                    # Si no, simplemente activa `next_song` para que el bucle principal verifique la cola (que estará vacía).
                    if self.queue.empty():
                        self.loop.create_task(self.handle_autoplay_or_finish())
                    else:
                        self.loop.call_soon_threadsafe(self.next_song.set)

                    if err:
                        try:
                            emb = discord.Embed(title='⚠️ Error de reproducción', description=str(err), color=discord.Color.red())
                            emb.set_footer(text='Revisa la URL o intenta otra fuente')
                            if EMBED_IMAGE_URL:
                                try:
                                    emb.set_thumbnail(url=EMBED_IMAGE_URL)
                                except Exception:
                                    pass
                            asyncio.run_coroutine_threadsafe(self._channel.send(embed=emb), self.loop)
                        except Exception as e:
                            pass

                # preferred attribute for playback in tests is voice_client
                self.last_played = source_info
                self.current = item
                self.last_requester = item.get('requester')


                if getattr(self, 'voice_client', None):
                    self.voice_client.play(source, after=after)
                else:
                    self.voice.play(source, after=after)

                try:
                    if source_info and source_info.get('webpage_url'):
                        self.played_urls.append(source_info.get('webpage_url'))
                        if len(self.played_urls) > 50:
                            self.played_urls.pop(0)
                except Exception:
                    pass

                if not item.get('suppress_player_embed'):
                    title = source_info.get('title') or item.get('query')
                    duration = source_info.get('duration')
                    thumb = source_info.get('thumbnail')
                    emb = discord.Embed(title='▶️ Reproduciendo ahora', description=title, color=discord.Color.from_rgb(115, 0, 230), timestamp=datetime.datetime.utcnow())
                    try:
                        emb.set_author(name=self.bot.user.name, icon_url=self.bot.user.display_avatar.url)
                    except Exception:
                        pass
                    if duration:
                        emb.add_field(name='Duración', value=self.format_duration(duration), inline=True)
                    if thumb:
                        try:
                            emb.set_thumbnail(url=thumb)
                        except Exception:
                            pass
                    elif EMBED_IMAGE_URL:
                        try:
                            emb.set_thumbnail(url=EMBED_IMAGE_URL)
                        except Exception:
                            pass
                    emb.set_footer(text=f"Solicitado por {item.get('requester').author if item.get('requester') else 'desconocido'}")
                    await self._channel.send(embed=emb)

            except Exception as e:
                await self._channel.send(embed=discord.Embed(title='Error al reproducir', description=str(e), color=discord.Color.red()))
                self.current = None

    async def handle_autoplay_or_finish(self):
        """Lógica centralizada para manejar el final de la cola."""
        cog = self.bot.get_cog('Music')
        # Intenta encolar una canción de autoplay.
        # `try_autoplay_enqueue` se encargará de activar `next_song.set()` si tiene éxito.
        if cog and cog.is_autoplay_enabled(self._guild.id):
            if await self.try_autoplay_enqueue(cog):
                return # Autoplay encoló una canción y despertó al bucle.

        # Si no hay autoplay o falla, simplemente despierta al bucle para que confirme que la cola está vacía.
        self.next_song.set()

    async def try_autoplay_enqueue(self, cog) -> bool:
        try:
            if not self.last_played or not cog:
                return False
            if not cog.is_autoplay_enabled(self._guild.id):
                return False
            title = self.last_played.get('title')
            if not title:
                return False
            # Busca una canción relacionada usando una consulta más efectiva.
            query = f"ytsearch:{title} song"
            try:
                info = await YTDLSource.from_url(query, loop=self.bot.loop, allow_playlist=False)
            except Exception as e:
                _music_debug(f"YTDLSource failed in autoplay: {e}")
                return False
            if not info:
                return False

            url = info.get('webpage_url') or info.get('url')
            if not url or url in self.played_urls:
                return False
            self.enqueue(self.last_requester, url, info=info, suppress_player_embed=True)
            self.next_song.set() # Despierta el bucle para que reproduzca la canción
            try:
                emb = discord.Embed(title='Autoplay — pista añadida', description=info.get('title'), color=discord.Color.blurple())
                if info.get('duration'):
                    emb.add_field(name='Duración', value=self.format_duration(info.get('duration')))
                if info.get('thumbnail'):
                    emb.set_thumbnail(url=info.get('thumbnail'))
                await self._channel.send(embed=emb)
            except Exception:
                pass
            return True
        except Exception as e:
            _music_debug(f"General exception in try_autoplay_enqueue: {e}")
            return False

    def enqueue(self, requester_or_item, query: Optional[str] = None, info: Optional[Dict[str, Any]] = None, suppress_player_embed: bool = False):
        """Flexible enqueue:
        - enqueue(item_dict)  # test mode — item dict placed directly
        - enqueue(requester, query, info=None, suppress_player_embed=False)  # normal usage
        """
        # If caller passed a single dict, enqueue it directly (test usage)
        if isinstance(requester_or_item, dict) and query is None:
            self.queue.put_nowait(requester_or_item)
            return True

        requester = requester_or_item
        self.queue.put_nowait({'requester': requester, 'query': query, 'info': info, 'suppress_player_embed': bool(suppress_player_embed)})

    def start_background_fetch(self):
        """Inicia una tarea para buscar información completa de las canciones en la cola."""
        if self.background_fetch_task and not self.background_fetch_task.done():
            return # Ya hay una tarea en ejecución

        self.background_fetch_task = asyncio.create_task(self._background_fetch_loop())

    async def _background_fetch_loop(self):
        """Busca información completa para los elementos en la cola que la necesiten."""
        _music_debug("Starting background fetch loop.")
        # Itera sobre una copia de la cola para no interferir con la reproducción.
        temp_queue = list(self.queue._queue)
        for item in temp_queue:
            info = item.get('info', {})
            # Si no tenemos la URL de audio, es información parcial.
            if not info.get('url'):
                query = item.get('query')
                _music_debug(f"Background fetching for: {query}")
                try:
                    # Usa el método de la clase Music para seleccionar el extractor correcto.
                    full_info = await self.bot.get_cog('Music').from_url(query, use_playlist_extractor=True)
                    if full_info:
                        item['info'] = full_info # Actualiza el diccionario del item en la cola.
                except Exception as e:
                    _music_debug(f"Background fetch failed for {query}: {e}")
        _music_debug("Background fetch loop finished.")

    def format_duration(self, seconds: Optional[int]) -> str:
        if not seconds:
            return 'Desconocida'
        seconds = int(seconds)
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f'{hours:d}:{minutes:02d}:{secs:02d}'
        return f'{minutes:d}:{secs:02d}'


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.players: Dict[int, MusicPlayer] = {}
        self.spotify_helper = SpotifyHelper()
        self.ytdl_single_video = YTDLSource.ytdl_single_video

    def get_player(self, ctx: commands.Context) -> MusicPlayer:
        player = self.players.get(ctx.guild.id)
        if not player:
            player = MusicPlayer(ctx)
            self.players[ctx.guild.id] = player
            player.next_song.set() # Inicia el bucle para la primera canción
        return player

    @classmethod
    async def from_url(cls, url: str, loop: Optional[asyncio.AbstractEventLoop] = None, allow_playlist: bool = True, use_playlist_extractor: bool = False) -> Optional[Dict[str, Any]]:
        """Wrapper para YTDLSource.from_url que permite seleccionar el extractor."""
        extractor = YTDLSource.ytdl_playlist if use_playlist_extractor else YTDLSource.ytdl
        return await YTDLSource.from_url(url, loop=loop, allow_playlist=allow_playlist, extractor=extractor)

    @classmethod
    async def from_playlist_url(cls, url: str, loop: Optional[asyncio.AbstractEventLoop] = None) -> Optional[Dict[str, Any]]:
        return await YTDLSource.from_playlist_url(url, loop)

    def _settings_path(self):
        return os.path.join('data', 'music_settings.json')

    def _load_settings(self):
        path = self._settings_path()
        if not os.path.exists(path):
            return {}
        try:
            with open(path, 'r', encoding='utf-8') as f:
                import json

                return json.load(f)
        except Exception:
            return {}

    def _save_settings(self, settings: Dict[str, Any]):
        path = self._settings_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                import json

                json.dump(settings, f, indent=2)
        except Exception:
            pass

    def is_autoplay_enabled(self, guild_id: int) -> bool:
        if not hasattr(self, '_music_settings'):
            self._music_settings = self._load_settings()
        return bool(self._music_settings.get(str(guild_id), {}).get('autoplay'))

    def set_autoplay(self, guild_id: int, enabled: bool):
        settings = getattr(self, '_music_settings', None) or self._load_settings()
        settings[str(guild_id)] = settings.get(str(guild_id), {})
        settings[str(guild_id)]['autoplay'] = bool(enabled)
        self._save_settings(settings)
        self._music_settings = settings

    @commands.command(name='join')
    async def join(self, ctx: commands.Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.send('Debes estar en un canal de voz.')
        vc = ctx.voice_client
        target = ctx.author.voice.channel
        try:
            if vc and vc.is_connected():
                if vc.channel.id != target.id:
                    await vc.move_to(target)
            else:
                await target.connect(self_deaf=True)
            await ctx.send(f'Conectado al canal (ensordecido).')
        except Exception as e:
            try:
                await ctx.send('No pude conectarme al canal de voz: ' + str(e))
            except Exception:
                pass

    @commands.command(name='leave')
    async def leave(self, ctx: commands.Context):
        vc = ctx.voice_client
        if vc and vc.is_connected():
            await vc.disconnect()
            await ctx.send('Desconectado.')
        else:
            await ctx.send('No estoy conectado.')

    @commands.command(name='play')
    async def play(self, ctx: commands.Context, *, query: str):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.send('Entra a un canal de voz primero.')

        # --- Spotify Integration ---
        if self.spotify_helper and self.spotify_helper.is_spotify_url(query):
            await ctx.send(embed=discord.Embed(title="🔗 Procesando enlace de Spotify...", description="Esto puede tardar un momento.", color=discord.Color.green()))
            
            content_name, search_queries = self.spotify_helper.get_search_queries_from_url(query)

            if not search_queries:
                await ctx.send(embed=discord.Embed(title="Error de Spotify", description="No se pudieron obtener canciones del enlace proporcionado.", color=discord.Color.red()))
                return

            player = self.get_player(ctx)
            enqueued_count = 0
            for i, search_query in enumerate(search_queries):
                try:
                    info = await YTDLSource.from_url(search_query, loop=self.bot.loop)
                    if info:
                        player.enqueue(ctx, search_query, info=info)
                        enqueued_count += 1
                except Exception as e:
                    _music_debug(f"Error encolando desde Spotify '{search_query}': {e}")
                # Evita spam de mensajes, especialmente en playlists grandes
                if i == 0 and enqueued_count == 1:
                     await ctx.send(embed=discord.Embed(title=f"✅ Encolado: {content_name}", description=f"Se han añadido **{len(search_queries)}** canciones a la cola.", color=discord.Color.green()))

            if enqueued_count == 0:
                await ctx.send(embed=discord.Embed(title="Error", description="No se pudo encolar ninguna canción desde el enlace de Spotify.", color=discord.Color.red()))
            return

        # --- YouTube Playlist Integration ---
        if YTDLSource.is_youtube_playlist_url(query):
            await ctx.send(embed=discord.Embed(title="🔗 Procesando lista de YouTube...", description="Esto puede tardar un momento.", color=discord.Color.red()))
            player = self.get_player(ctx)
            is_playing = player.current or (ctx.voice_client and ctx.voice_client.is_playing())

            # Extrae la información completa solo de la primera canción para empezar a reproducir ya.
            # Usamos el extractor de playlists aquí para que yt-dlp resuelva la primera canción
            # de la lista correctamente, pero le decimos que no procese la lista entera aún.
            first_song_info = await self.from_url(query, loop=self.bot.loop, allow_playlist=False, use_playlist_extractor=True)

            if not first_song_info:
                await ctx.send(embed=discord.Embed(title="Error de YouTube", description="No se pudo obtener la primera canción de la lista.", color=discord.Color.red()))
                return

            # Encola la primera canción.
            suppress_embed = is_playing or not player.queue.empty()
            player.enqueue(ctx, first_song_info['webpage_url'], info=first_song_info, suppress_player_embed=suppress_embed)

            # Si no se está reproduciendo nada, el player_loop se encargará de la primera canción.
            # Si ya se está reproduciendo, muestra el mensaje de "Encolado".
            if is_playing:
                embed = discord.Embed(title='Encolado', description=first_song_info.get('title'), color=discord.Color.green())
                await ctx.send(embed=embed)

            # Inicia una tarea en segundo plano para encolar el resto de la playlist.
            async def enqueue_rest_of_playlist():
                playlist_data = await YTDLSource.from_playlist_url(query, loop=self.bot.loop)
                if playlist_data and playlist_data.get('entries'):
                    for i, entry in enumerate(playlist_data['entries']):
                        if i == 0: continue # Ya encolamos la primera.
                        video_url = entry.get('url')
                        if video_url:
                            partial_info = {'title': entry.get('title', 'Canción de la lista'), 'webpage_url': video_url}
                            player.enqueue(ctx, video_url, info=partial_info)
                    _music_debug(f"Se encolaron {len(playlist_data['entries']) - 1} canciones adicionales en segundo plano.")
                    player.start_background_fetch() # Busca la info completa de las canciones recién añadidas.

            asyncio.create_task(enqueue_rest_of_playlist())
            return
        # --- End Spotify Integration ---
        
        # --- Single Song Processing ---
        await ctx.send(embed=discord.Embed(title="🎵 Procesando canción...", description="Buscando tu canción, espera un momento.", color=discord.Color.blue()))
        
        player = self.get_player(ctx)
        info = await YTDLSource.from_url(query)
        if not info:
            await ctx.send(embed=discord.Embed(title='Error al encolar', description=f'No se pudo reproducir o encontrar: {query}', color=discord.Color.red()))
            return


        vc = ctx.voice_client
        is_playing = player.current or (vc and vc.is_playing())

        # Suprime el embed de "Reproduciendo ahora" si ya hay algo sonando o en la cola.
        suppress_embed = is_playing or not player.queue.empty()
        player.enqueue(ctx, query, info=info, suppress_player_embed=suppress_embed)

        if not is_playing:
            # Si no se está reproduciendo nada, despierta al reproductor para que procese la nueva canción.
            player.next_song.set()
        else:
            embed = discord.Embed(title='Encolado', description=info.get('title') or query, color=discord.Color.green())
            if info.get('duration'):
                embed.add_field(name='Duración', value=player.format_duration(info.get('duration')))
            if info.get('thumbnail'):
                embed.set_thumbnail(url=info.get('thumbnail'))
            embed.add_field(name='Solicitado por', value=ctx.author.mention)
            await ctx.send(embed=embed)

    @commands.command(name='stop')
    async def stop(self, ctx: commands.Context):
        """Detiene la reproducción actual y limpia la cola."""
        player = self.get_player(ctx)
        vc = ctx.voice_client

        # Limpia la cola de reproducción
        if not player.queue.empty():
            while not player.queue.empty():
                try:
                    player.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass

        # Detiene al reproductor de voz
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await ctx.send(embed=discord.Embed(title='⏹️ Reproducción detenida', description='La cola de canciones ha sido limpiada.', color=discord.Color.orange()))
        else:
            await ctx.send(embed=discord.Embed(title='Nada que detener', description='No estaba reproduciendo nada, pero la cola ha sido limpiada.', color=discord.Color.gold()))

    @commands.command(name='skip')
    async def skip(self, ctx: commands.Context):
        vc = ctx.voice_client
        player = self.get_player(ctx)

        if not vc or (not vc.is_playing() and not vc.is_paused()):
            await ctx.send(embed=discord.Embed(title='No hay nada que saltar', description='No se está reproduciendo ninguna canción en este momento.', color=discord.Color.gold()))
            return

        # Al detener la canción actual, el 'after' callback del player_loop se encargará
        # de reproducir la siguiente canción si la hay, o de parar si la cola está vacía.
        next_item = player.queue._queue[0] if not player.queue.empty() else None

        vc.stop()

        if next_item:
            info = next_item.get('info', {})
            title = info.get('title') or next_item.get('query')
            duration = info.get('duration')
            dur_str = player.format_duration(duration) if duration else 'Desconocida'

            embed = discord.Embed(title='⏭️ Pista saltada', color=discord.Color.blue())
            embed.add_field(name='Ahora reproduciendo', value=f'**{title}**\n`Duración: {dur_str}`')
            if info.get('thumbnail'):
                embed.set_thumbnail(url=info.get('thumbnail'))
            await ctx.send(embed=embed)
        else:
            await ctx.send(embed=discord.Embed(title='⏭️ Pista saltada. La cola está vacía.', color=discord.Color.blue()))
            
    @commands.command(name='queue', aliases=['q'])
    async def show_queue(self, ctx: commands.Context):
        """Muestra la cola de reproducción."""
        player = self.get_player(ctx)
        current_item = player.current
        
        # Accede a la cola de forma segura. No uses ._queue directamente.
        # Crea una copia para evitar problemas de concurrencia al iterar.
        queued_items = list(player.queue._queue)

        if not current_item and not queued_items:
            await ctx.send(embed=discord.Embed(title='Cola vacía', description='No hay ninguna canción reproduciéndose ni en cola.', color=discord.Color.gold()))
            return

        embed = discord.Embed(title='Cola de reproducción', color=discord.Color.blurple())

        if current_item:
            info = current_item.get('info') or {}
            title = info.get('title') or current_item.get('query')
            dur = info.get('duration')
            dur_str = player.format_duration(dur) if dur else 'Desconocida'
            embed.add_field(name='▶️ Reproduciendo ahora', value=f'**{title}**\n`Duración: {dur_str}`', inline=False)

        for i, it in enumerate(queued_items[:20]):
            info = it.get('info') or {}
            title = info.get('title') or it.get('query')
            dur = it.get('duration')
            dur_str = player.format_duration(dur) if dur else 'Desconocida'
            embed.add_field(name=f'**{i + 1}.** {title}', value=f'`Duración: {dur_str}`', inline=False) # Fix: was using title from previous loop

        if len(queued_items) > 20:
            embed.set_footer(text=f'...y {len(queued_items) - 20} más')
        await ctx.send(embed=embed)

    @commands.command(name='clearqueue')
    async def clear_queue(self, ctx: commands.Context):
        """Limpia la cola de reproducción."""
        player = self.get_player(ctx)
        
        if player.queue.empty():
            await ctx.send(embed=discord.Embed(title='La cola ya está vacía', color=discord.Color.gold()))
            return
            
        while not player.queue.empty():
            try:
                player.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        await ctx.send(embed=discord.Embed(title='🧹 Cola limpiada', description='Se han eliminado todas las canciones de la cola.', color=discord.Color.green()))

    @commands.command(name='list', aliases=['nowplaying', 'np'])
    async def show_now_playing(self, ctx: commands.Context):
        """Muestra la canción que se está reproduciendo actualmente."""
        player = self.get_player(ctx)
        current_item = player.current

        if not current_item:
            await ctx.send(embed=discord.Embed(title='Nada reproduciéndose', description='No hay ninguna canción sonando en este momento.', color=discord.Color.gold()))
            return

        info = current_item.get('info') or {}
        title = info.get('title') or current_item.get('query')
        dur = info.get('duration')
        dur_str = player.format_duration(dur) if dur else 'Desconocida'
        embed = discord.Embed(title='▶️ Reproduciendo ahora', description=f'**{title}**', color=discord.Color.from_rgb(115, 0, 230))
        embed.add_field(name='Duración', value=f'`{dur_str}`', inline=True)
        await ctx.send(embed=embed)

    @commands.command(name='autoplay')
    async def autoplay(self, ctx: commands.Context, mode: str = None):
        """Activa o desactiva el autoplay.

        Uso:
        - `autoplay on` para activar.
        - `autoplay off` para desactivar.
        - `autoplay` para ver el estado actual.
        """
        if mode is None:
            status = 'activado' if self.is_autoplay_enabled(ctx.guild.id) else 'desactivado'
            await ctx.send(embed=discord.Embed(title='Estado del Autoplay', description=f'El autoplay está actualmente **{status}**.', color=discord.Color.blue()))
            return

        enable = mode.lower() in ['on', 'true', '1', 'enable', 'yes']
        self.set_autoplay(ctx.guild.id, enable)
        status = 'activado' if enable else 'desactivado'
        await ctx.send(embed=discord.Embed(title='Autoplay Actualizado', description=f'El autoplay ha sido **{status}**.', color=discord.Color.green() if enable else discord.Color.orange()))


class SimpleYTDL:
    ytdl = yt_dlp.YoutubeDL({'format': 'bestaudio/best', 'quiet': True, 'skip_download': True, 'default_search': 'ytsearch'})

    @classmethod
    async def search_by_name(cls, query: str):
        loop = asyncio.get_event_loop()
        q = f'ytsearch1:{query}'
        try:
            data = await loop.run_in_executor(None, lambda: cls.ytdl.extract_info(q, download=False))
        except Exception:
            return None

        if not data:
            return None

        entry = data.get('entries', [data])[0] if isinstance(data, dict) else data
        if not entry:
            return None

        url_val = entry.get('url')
        if not url_val:
            for f in entry.get('formats', []) or []:
                if f.get('acodec') and f.get('acodec') != 'none' and f.get('url'):
                    url_val = f.get('url')
                    break

        return {
            'webpage_url': entry.get('webpage_url') or entry.get('id'),
            'title': entry.get('title'),
            'url': url_val,
            'duration': entry.get('duration'),
            'thumbnail': entry.get('thumbnail'),
        } if url_val else None


async def setup(bot: commands.Bot):
    await bot.add_cog(Music(bot))
