import asyncio
import sys, os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from cogs.music import YTDLSource

async def run():
    # This project intentionally does not accept raw YouTube links.
    url = 'https://www.youtube.com/watch?v=7E9-c2Z6adU&list=RDLUTRdo5g6LE&index=2'
    print('Testing direct YouTube link (should be unsupported):', url)
    info = await YTDLSource.from_url(url)
    print('Result (expected None):', info)

    # Try a name based search which should return a result
    search = 'Ed Sheeran Shape of You'
    print('\nTesting name-based search for:', search)
    info2 = await YTDLSource.from_url(search)
    print('Result type:', type(info2))
    print(info2)

if __name__ == '__main__':
    asyncio.run(run())
