import asyncio
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import SimpleYTDL


async def run():
    print('Testing name search (ytsearch1)')
    res = await SimpleYTDL.search_by_name('Rick Astley Never Gonna Give You Up')
    print('Result:', type(res), 'title:', res.get('title') if res else None)


if __name__ == '__main__':
    asyncio.run(run())
