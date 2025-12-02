import asyncio
import os, sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from cogs.music import YTDLSource

async def run():
    url = 'https://www.youtube.com/watch?v=7E9-c2Z6adU&list=RDLUTRdo5g6LE&index=2'
    print('\nDirect YouTube link should be treated as unsupported:')
    res1 = await YTDLSource.from_url(url, allow_playlist=False)
    print('Type (expect None):', type(res1))
    print(res1)

    print('\nNow test name-based search (should return a dict)')
    res2 = await YTDLSource.from_url('Daft Punk Get Lucky')
    print('Type:', type(res2))
    print(res2)

if __name__ == '__main__':
    asyncio.run(run())
