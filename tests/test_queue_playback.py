import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import MusicPlayer
from pathlib import Path


class DummyCtx:
    def __init__(self):
        self.guild = SimpleNamespace(id=1)
        async def send(*args, **kwargs):
            return None
        self.channel = SimpleNamespace(send=send)
        self.author = SimpleNamespace(id=2)
        self.bot = SimpleNamespace(voice_clients=[])


class DummyVoiceClient:
    def __init__(self):
        self._call_count = 0
        self._playing = False

    def is_connected(self):
        return True

    def is_playing(self):
        return self._playing

    def play(self, src, after=None):
        # increment and call 'after' after ~0.1s to simulate playing
        self._call_count += 1
        self._playing = True

        async def finish():
            await asyncio.sleep(0.05)
            self._playing = False
            if after:
                try:
                    after(None)
                except Exception:
                    pass

        asyncio.get_event_loop().create_task(finish())


async def run():
    mp = MusicPlayer(DummyCtx())
    mp.voice_client = DummyVoiceClient()

    # stub ffmpeg classes to avoid actual ffmpeg invocation
    import discord
    class StubSrc:
        def __init__(self, target, **kwargs):
            self.target = target
            self.process = None
        def cleanup(self):
            pass

    discord.FFmpegOpusAudio = StubSrc
    discord.FFmpegPCMAudio = StubSrc

    # monkeypatch mp.play_url with a short simulator that uses voice_client.play
    async def fake_play(info):
        # construct a fake src object and rely on DummyVoiceClient.play
        class FakeSrc:
            def cleanup(self):
                pass

        # call play (which schedules a finished event) and return after a short wait
        mp.voice_client.play(FakeSrc(), after=lambda e: None)
        await asyncio.sleep(0.1)

    mp.play_url = fake_play

    # enqueue 3 short tracks
    mp.enqueue({'url': 't1', 'title': 'one'})
    mp.enqueue({'url': 't2', 'title': 'two'})
    mp.enqueue({'url': 't3', 'title': 'three'})

    # wait for the queue to be processed (should be quick)
    await asyncio.sleep(0.6)

    print('played calls:', mp.voice_client._call_count)
    assert mp.voice_client._call_count == 3


if __name__ == '__main__':
    asyncio.run(run())
