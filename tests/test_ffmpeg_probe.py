import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import MusicPlayer


class DummyCtx:
    def __init__(self):
        self.guild = SimpleNamespace(id=1)
        self.channel = SimpleNamespace(id=1)
        self.bot = SimpleNamespace(voice_clients=[])


async def run():
    mp = MusicPlayer(DummyCtx())

    # Probe an obviously invalid URL to see ffmpeg stderr captured
    result = await mp._probe_ffmpeg('https://example.invalid/nonexistent.mp3', timeout=5)
    print('probe result:', result)
    assert result is not None and 'stderr' in result


if __name__ == '__main__':
    asyncio.run(run())
