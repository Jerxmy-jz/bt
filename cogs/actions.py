import os
import json
import random
import datetime
import asyncio
from pathlib import Path
from typing import Optional

import aiohttp
import discord
from discord.ext import commands

DATA_DIR = Path('data')
DATA_DIR.mkdir(exist_ok=True)
ACTIONS_FILE = DATA_DIR / 'actions.json'
if not ACTIONS_FILE.exists():
    ACTIONS_FILE.write_text(json.dumps({
        'kisses': {},
        'punches': {},
        'hugs': {},
        'dance': {},
        'cry': {},
        'happy': {},
        'bored': {},
    }))

LOCAL_GIFS_DIR = DATA_DIR / 'actions_gifs'
# folder layout: data/actions_gifs/hug/*.gif, kiss/*.gif, punch/*.gif

API_ENDPOINTS = {
    'hug': ['https://nekos.life/api/v2/img/hug', 'https://nekos.best/api/v2/hug'],
    'kiss': ['https://nekos.life/api/v2/img/kiss', 'https://nekos.best/api/v2/kiss'],
    'punch': ['https://nekos.life/api/v2/img/punch', 'https://nekos.best/api/v2/punch'],
    'cry': ['https://nekos.life/api/v2/img/cry', 'https://nekos.best/api/v2/cry'],
    'dance': ['https://nekos.life/api/v2/img/dance', 'https://nekos.best/api/v2/dance'],
    'happy': ['https://nekos.life/api/v2/img/happy', 'https://nekos.best/api/v2/happy'],
    'bored': ['https://nekos.life/api/v2/img/bored', 'https://nekos.best/api/v2/bored'],
}

# default timeout for aiohttp
HTTP_TIMEOUT = 8


class Actions(commands.Cog):
    """Playful social actions: hug, kiss, punch. Kiss increments persistent counters between two users.

    Behavior:
    - Uses a remote API to fetch GIFs (nekos.life / nekos.best). If API fails, uses a random local GIF fallback under data/actions_gifs/<action>/*.gif
    - !kiss increments the count of kisses between the two users (symmetric pair) and shows the total count in the embed.
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._ensure_actions_file()
        # simple per-user cooldowns are enforced by decorators

    def _ensure_actions_file(self) -> None:
        ACTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        if not ACTIONS_FILE.exists():
            ACTIONS_FILE.write_text(json.dumps({
                'kisses': {},
                'punches': {},
                'hugs': {},
                'dance': {},
                'cry': {},
                'happy': {},
                'bored': {},
            }))

    def _load_actions(self) -> dict:
        try:
            with open(ACTIONS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {'kisses': {}, 'punches': {}, 'hugs': {}, 'dance': {}, 'cry': {}, 'happy': {}, 'bored': {}}

    def _save_actions(self, data: dict) -> None:
        try:
            with open(ACTIONS_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    async def _fetch_gif(self, session: aiohttp.ClientSession, action: str) -> Optional[str]:
        """Try API endpoints in order; if none succeed, return a local gif path or None."""
        urls = API_ENDPOINTS.get(action, [])
        for u in urls:
            try:
                async with session.get(u, timeout=HTTP_TIMEOUT) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.json()
                    # different APIs return different shapes
                    if isinstance(data, dict):
                        # nekos.life -> { 'url': '...' }
                        if 'url' in data:
                            return data.get('url')
                        # nekos.best -> { 'results': [{'url': '...'}] } or { 'url': '...'}
                        if 'results' in data and isinstance(data['results'], list) and data['results']:
                            # pick first
                            r0 = data['results'][0]
                            if isinstance(r0, dict) and 'url' in r0:
                                return r0.get('url')
                        if 'image' in data:
                            return data.get('image')
                    # if API returns just text
                    if isinstance(data, str) and data.startswith('http'):
                        return data
            except asyncio.TimeoutError:
                continue
            except Exception:
                continue

        # fallback to local gifs
        d = LOCAL_GIFS_DIR / action
        if d.exists() and d.is_dir():
            files = [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in ('.gif', '.webp', '.png', '.jpg', '.jpeg')]
            if files:
                return str(random.choice(files).as_posix())
        return None

    def _pair_key(self, a: int, b: int) -> str:
        # symmetric key for pair, sort to make undirected
        x, y = sorted((int(a), int(b)))
        return f"{x}:{y}"

    def _increment_kiss(self, guild_id: int, a: int, b: int) -> int:
        data = self._load_actions()
        gk = str(guild_id)
        data['kisses'] = data.get('kisses', {})
        data['kisses'][gk] = data['kisses'].get(gk, {})
        key = self._pair_key(a, b)
        val = data['kisses'][gk].get(key, 0) + 1
        data['kisses'][gk][key] = val
        self._save_actions(data)
        return val

    def _get_kiss_count(self, guild_id: int, a: int, b: int) -> int:
        data = self._load_actions()
        try:
            return int(data.get('kisses', {}).get(str(guild_id), {}).get(self._pair_key(a, b), 0))
        except Exception:
            return 0

    def _increment_punch(self, guild_id: int, a: int, b: int) -> int:
        data = self._load_actions()
        gk = str(guild_id)
        data['punches'] = data.get('punches', {})
        data['punches'][gk] = data['punches'].get(gk, {})
        key = f"{int(a)}:{int(b)}"
        val = data['punches'][gk].get(key, 0) + 1
        data['punches'][gk][key] = val
        self._save_actions(data)
        return val

    def _get_punch_count(self, guild_id: int, a: int, b: int) -> int:
        data = self._load_actions()
        try:
            return int(data.get('punches', {}).get(str(guild_id), {}).get(f"{int(a)}:{int(b)}", 0))
        except Exception:
            return 0

    def _increment_pair_action(self, action: str, guild_id: int, a: int, b: int) -> int:
        """Increment a symmetric (pair) counter for action and return the new total."""
        data = self._load_actions()
        gk = str(guild_id)
        data[action] = data.get(action, {})
        data[action][gk] = data[action].get(gk, {})
        key = self._pair_key(a, b)
        val = data[action][gk].get(key, 0) + 1
        data[action][gk][key] = val
        self._save_actions(data)
        return val

    def _get_pair_count(self, action: str, guild_id: int, a: int, b: int) -> int:
        data = self._load_actions()
        try:
            return int(data.get(action, {}).get(str(guild_id), {}).get(self._pair_key(a, b), 0))
        except Exception:
            return 0

    def _increment_action(self, action: str, guild_id: int, a: int, b: int, directional: bool = False) -> int:
        if directional:
            return self._increment_punch(guild_id, a, b)
        return self._increment_pair_action(action, guild_id, a, b)

    def _get_action_count(self, action: str, guild_id: int, a: int, b: int, directional: bool = False) -> int:
        if directional:
            return self._get_punch_count(guild_id, a, b)
        return self._get_pair_count(action, guild_id, a, b)

    async def _send_action(self, ctx: commands.Context, action: str, target: discord.Member, *, embed_title: str, add_count: bool = False, dm: bool = False, count_kind: Optional[str] = None):
        # prepare HTTP session
        gif_url = None
        async with aiohttp.ClientSession() as session:
            gif_url = await self._fetch_gif(session, action)

        # If we got a local file path (starting with data/...), send as File when not remote url
        is_local = gif_url and (gif_url.startswith('data/') or gif_url.startswith(str(LOCAL_GIFS_DIR)))

        # Build embed
        author = ctx.author
        title = embed_title
        description = ''
        footer = None

        # translate old boolean flag to default kind (action name)
        if count_kind is None and add_count:
            count_kind = action

        # Build description including the counter for supported actions.
        if count_kind == 'punch' and target:
            total = self._increment_action('punches', ctx.guild.id, author.id, target.id, directional=True)
            description = f'👊 **{author.display_name}** golpeó a **{target.display_name}**\nVeces que **{author.display_name}** golpeó a **{target.display_name}**: **{total}**.'
        elif count_kind in ('kiss', 'hug', 'dance', 'cry', 'happy', 'bored') and target:
            # symmetric pair count
            total = self._increment_action(count_kind, ctx.guild.id, author.id, target.id, directional=False)
            # human readable verb for second line
            verb = {
                'kiss': 'besó',
                'hug': 'abrazó',
                'dance': 'bailó con',
                'cry': 'consoló a',
                'happy': 'alegró a',
                'bored': 'aburrió a',
            }.get(count_kind, count_kind)
            # phrase: e.g., 'User besó a User\nLlevan N beso(s)'
            if count_kind == 'kiss':
                description = f'💋 **{author.display_name}** besó a **{target.display_name}**\nLlevan **{total}** beso(s).'
            elif count_kind == 'hug':
                description = f'🤗 **{author.display_name}** abrazó a **{target.display_name}**\nLlevan **{total}** abrazo(s).'
            else:
                # generic phrasing
                description = f'**{author.display_name}** {verb} **{target.display_name}**\nLlevan **{total}** {count_kind}(s).'
        elif target.id == author.id:
            description = f'**{author.display_name}** {embed_title.split(" ", 1)[-1]}'
        else:
            description = f'**{author.display_name}** → **{target.display_name}**' if target else f'**{author.display_name}**'

        emb = discord.Embed(title=title, description=description, color=discord.Color.purple(), timestamp=datetime.datetime.utcnow())
        try:
            emb.set_author(name=self.bot.user.name, icon_url=self.bot.user.display_avatar.url)
        except Exception:
            pass
        if gif_url and not is_local:
            emb.set_image(url=gif_url)
        # otherwise will attach file below

        # send either to channel or DM
        send_target = ctx.author if dm else ctx.channel

        try:
            if gif_url and is_local:
                fpath = gif_url
                try:
                    await send_target.send(embed=emb, file=discord.File(fpath))
                    return
                except Exception:
                    # fallback to sending embed without file
                    pass

            await send_target.send(embed=emb)
        except Exception:
            try:
                # last-ditch: plain text with gif url
                if gif_url:
                    await send_target.send(f"{description}\n{gif_url}")
                else:
                    await send_target.send(description)
            except Exception:
                pass

    # ----------------- Commands -----------------
    @commands.command(name='hug')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def hug(self, ctx, member: Optional[discord.Member] = None, *, dm: bool = False):
        """Hug someone (or yourself). Usage: !hug [@user]"""
        target = member or ctx.author
        title = f"{ctx.author.display_name} abraza a {target.display_name} 🤗"
        await self._send_action(ctx, 'hug', target, embed_title=title, add_count=True, dm=dm)

    @commands.command(name='punch')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def punch(self, ctx, member: Optional[discord.Member] = None):
        """Playful punch (no real harm). Usage: !punch [@user]"""
        target = member or ctx.author
        title = f"{ctx.author.display_name} golpea a {target.display_name} 👊"
        await self._send_action(ctx, 'punch', target, embed_title=title, add_count=False, dm=False, count_kind='punch')

    @commands.command(name='kiss')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def kiss(self, ctx, member: Optional[discord.Member] = None, *, dm: bool = False):
        """Kiss someone. Shows a cumulative kiss count between the two users. Usage: !kiss @user"""
        if not member:
            await ctx.send('Indica a quién quieres besar: `!kiss @user`')
            return
        if member.id == ctx.author.id:
            # self-kiss: allowed but counts not incremented
            title = f"{ctx.author.display_name} se da un beso 😘"
            await self._send_action(ctx, 'kiss', ctx.author, embed_title=title, add_count=False, dm=dm)
            return

        title = f"{ctx.author.display_name} besa a {member.display_name} 💋"
        await self._send_action(ctx, 'kiss', member, embed_title=title, add_count=True, dm=dm)

    @commands.command(name='kisscount')
    @commands.has_permissions(manage_messages=True)
    async def kisscount(self, ctx, a: discord.Member, b: discord.Member):
        """Get total kisses between two users (admin-only). Usage: !kisscount @user1 @user2"""
        count = self._get_kiss_count(ctx.guild.id, a.id, b.id)
        await ctx.send(f'Entre {a.display_name} y {b.display_name} llevan **{count}** beso(s).')

    @commands.command(name='cry')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def cry(self, ctx):
        """Muestra que estás llorando. Uso: !cry"""
        target = ctx.author
        title = f"{ctx.author.display_name} está llorando 😢"
        await self._send_action(ctx, 'cry', target, embed_title=title, add_count=False)

    @commands.command(name='dance')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def dance(self, ctx):
        """Muestra que estás bailando. Uso: !dance"""
        target = ctx.author
        title = f"{ctx.author.display_name} está bailando 💃"
        await self._send_action(ctx, 'dance', target, embed_title=title, add_count=False)

    @commands.command(name='happy')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def happy(self, ctx):
        """Muestra que estás feliz. Uso: !happy"""
        target = ctx.author
        title = f"{ctx.author.display_name} está feliz 😄"
        await self._send_action(ctx, 'happy', target, embed_title=title, add_count=False)

    @commands.command(name='bored')
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def bored(self, ctx):
        """Muestra que estás aburrido. Uso: !bored"""
        target = ctx.author
        title = f"{ctx.author.display_name} está aburrido 😐"
        await self._send_action(ctx, 'bored', target, embed_title=title, add_count=False)

    @commands.command(name='cherrys')
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def cherrys(self, ctx: commands.Context):
        """Envía un GIF de cerezas."""
        action_name = "cherrys"
        gif_folder = LOCAL_GIFS_DIR / action_name
        
        # Comprueba si la carpeta existe y tiene archivos
        if not gif_folder.exists() or not any(gif_folder.iterdir()):
            await ctx.send(f"⚠️ No se encontraron GIFs para este comando. Por favor, añade archivos de imagen a la carpeta: `{gif_folder}`")
            return

        # Elige un GIF al azar de la carpeta
        files = [f for f in gif_folder.iterdir() if f.is_file() and f.suffix.lower() in ('.gif', '.webp', '.png', '.jpg', '.jpeg')]
        if not files:
            await ctx.send(f"⚠️ No se encontraron GIFs válidos en la carpeta: `{gif_folder}`")
            return
        chosen_file = random.choice(files)
        
        # Prepara el archivo y lo envía directamente, sin embed.
        file = discord.File(chosen_file, filename=chosen_file.name)
        await ctx.send(file=file)


async def setup(bot: commands.Bot):
    await bot.add_cog(Actions(bot))
