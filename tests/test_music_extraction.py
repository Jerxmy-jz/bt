import asyncio
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import SimpleYTDL

async def run():
    # Use name-based youtube search and spotify mapping (no direct YouTube links)
    search_term = 'Rick Astley Never Gonna Give You Up'
    spotify_track = 'https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC'

    print('Testing name-based search extraction...')
    v = await SimpleYTDL.search_by_name(search_term)
    print('Result type:', type(v))
    print('Keys:', (v.keys() if isinstance(v, dict) else 'N/A'))
    print('title:', (v.get('title') if isinstance(v, dict) else v))

    print('\nTesting spotify single-track mapping (oEmbed -> search)...')
    # spotify single-track mapping is not supported in the lightweight music.cog
    # we only perform YouTube name searches; the following checks the search API
    p = await SimpleYTDL.search_by_name('Never Gonna Give You Up Rick Astley')
    print('Result type:', type(p))
    if isinstance(p, list):
        print('Entries:', len(p))
        if p:
            print('First title:', p[0].get('title'))

    print('\nDone — explicit YouTube links are not supported by these tests.')

if __name__ == '__main__':
    asyncio.run(run())
