import asyncio
import os, sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import YTDLSource

async def run():
    url = 'https://open.spotify.com/artist/6eUKZXaKkcviH0Ku9w2n3V'
    print('Inspecting artist mapping for:', url)
    r = await YTDLSource.from_url(url)
    print('Result type:', type(r))
    if isinstance(r, list):
        print('Entries:', len(r))
        for i, it in enumerate(r[:8], start=1):
            print(i, it.get('title')[:70], '->', bool(it.get('url')))
    else:
        print(r)

if __name__ == '__main__':
    asyncio.run(run())
