import os
import re
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials
from typing import List, Dict, Optional, Tuple

# Spotipy will automatically use these env vars if they are set:
# SPOTIPY_CLIENT_ID
# SPOTIPY_CLIENT_SECRET

SPOTIFY_URL_REGEX = re.compile(r"https://open.spotify.com/(?:intl-\w+/)?(?P<type>track|playlist|artist)/(?P<id>[a-zA-Z0-9]+)")

class SpotifyHelper:
    def __init__(self):
        try:
            auth_manager = SpotifyClientCredentials()
            self.client = spotipy.Spotify(auth_manager=auth_manager)
            # Test the connection by fetching a well-known artist.
            # This is more reliable than featured_playlists.
            self.client.artist('1dfeR4HaWDbWqFHLkxsg1d') # Queen's Spotify ID
        except Exception as e:
            print(f"Error al inicializar Spotify: {e}. Asegúrate de que SPOTIPY_CLIENT_ID y SPOTIPY_CLIENT_SECRET están configurados.")
            self.client = None

    def is_spotify_url(self, url: str) -> Optional[re.Match]:
        """Check if a URL is a valid Spotify track, playlist, or artist URL."""
        if not self.client:
            return None
        return SPOTIFY_URL_REGEX.match(url)

    def get_search_queries_from_url(self, url: str) -> Tuple[str, List[str]]:
        """
        From a Spotify URL, returns a tuple: (type_of_content, list_of_youtube_search_queries).
        Returns (None, []) on failure.
        """
        if not self.client:
            return None, []

        match = self.is_spotify_url(url)
        if not match:
            return None, []

        url_type = match.group("type")
        url_id = match.group("id")
        queries = []

        try:
            if url_type == "track":
                track = self.client.track(url_id)
                artist_names = ", ".join([artist['name'] for artist in track['artists']])
                queries.append(f"{track['name']} - {artist_names}")
                return f"Canción: {track['name']}", queries

            elif url_type == "playlist":
                playlist = self.client.playlist(url_id)
                tracks = playlist['tracks']['items']
                for item in tracks:
                    track = item['track']
                    if track:
                        artist_names = ", ".join([artist['name'] for artist in track['artists']])
                        queries.append(f"{track['name']} - {artist_names}")
                return f"Playlist: {playlist['name']}", queries

            elif url_type == "artist":
                artist = self.client.artist(url_id)
                top_tracks = self.client.artist_top_tracks(url_id)
                for track in top_tracks['tracks']:
                    artist_names = ", ".join([artist['name'] for artist in track['artists']])
                    queries.append(f"{track['name']} - {artist_names}")
                return f"Top 10 de {artist['name']}", queries

        except Exception as e:
            print(f"Error al procesar URL de Spotify {url}: {e}")
            return None, []

        return None, []