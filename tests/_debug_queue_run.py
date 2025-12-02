import asyncio,sys,os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from types import SimpleNamespace
from cogs.music import MusicPlayer

class DummyCtx:
    def __init__(self):
        self.guild = SimpleNamespace(id=1)
        async def send(*args, **kwargs):
            print('channel send called', args, kwargs)
            return None
        self.channel = SimpleNamespace(send=send)
        self.author = SimpleNamespace(id=2)
        self.bot = SimpleNamespace(voice_clients=[])

async def main():
    mp = MusicPlayer(DummyCtx())
    print('player task created, done?', mp.player_task.done())

    import discord
    class StubSrc:
        def __init__(self, target, **kwargs):
            self.target = target
            self.process = None
        def cleanup(self): pass
    discord.FFmpegOpusAudio = StubSrc
    discord.FFmpegPCMAudio = StubSrc

    class DummyVoiceClient:
        def __init__(self):
            self._call_count = 0
            self._playing = False
        def is_connected(self): return True
        def is_playing(self): return self._playing
        def play(self, src, after=None):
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
    mp.voice_client = DummyVoiceClient()

    async def fake_play(info):
        class FakeSrc:
            def cleanup(self): pass
        mp.voice_client.play(FakeSrc(), after=lambda e: None)
        await asyncio.sleep(0.1)

    mp.play_url = fake_play

    mp.enqueue({'url':'t1','title':'one'})
    mp.enqueue({'url':'t2','title':'two'})
    mp.enqueue({'url':'t3','title':'three'})

    await asyncio.sleep(0.6)
    print('played calls', mp.voice_client._call_count)
    print('player task done?', mp.player_task.done())

asyncio.run(main())
