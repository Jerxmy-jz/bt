import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import MusicPlayer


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

    def stop(self):
        self._playing = False

    def play(self, src, after=None):
        # increment and call 'after' after ~0.2s to simulate playing
        self._call_count += 1
        self._playing = True

        async def finish():
            await asyncio.sleep(0.2)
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

    # stub play_url so we don't need ffmpeg; uses voice_client.play
    async def fake_play(info):
        class FakeSrc:
            def cleanup(self):
                pass

        mp.voice_client.play(FakeSrc(), after=lambda e: None)
        # return when play is scheduled
        await asyncio.sleep(0.01)

    mp.play_url = fake_play

    mp.enqueue({'url': 't1', 'title': 'one'})
    mp.enqueue({'url': 't2', 'title': 'two'})

    # first track should start
    await asyncio.sleep(0.05)
    # now request skip
    ok = await mp.skip()
    print('skip requested:', ok)

    # let second track start
    await asyncio.sleep(0.4)

    print('played calls:', mp.voice_client._call_count)
    assert mp.voice_client._call_count >= 2


if __name__ == '__main__':
    asyncio.run(run())
