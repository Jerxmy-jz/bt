import asyncio
import os, sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import YTDLSource

async def run():
    spotify_track = 'https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC'
    print('Inspecting Spotify mapping for:', spotify_track)
    r = await YTDLSource.from_url(spotify_track)
    print('Result (full):')
    print(r)

if __name__ == '__main__':
    asyncio.run(run())
