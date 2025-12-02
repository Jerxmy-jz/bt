import sqlite3
import os
import datetime
import random
from pathlib import Path
from io import BytesIO

import discord
from discord.ext import commands
import aiohttp
from PIL import Image, ImageDraw, ImageFont

DATA_DIR = Path("data")
DB_PATH = DATA_DIR / "profiles.db"
REP_COOLDOWN_HOURS = 24
DAILY_COOLDOWN_HOURS = 24

# --- Rutas de las fuentes (asegúrate de que estos archivos estén en tu carpeta /data) ---
FONT_REGULAR = str(DATA_DIR / "Roboto-Regular.ttf")
FONT_BOLD = str(DATA_DIR / "Roboto-Bold.ttf")
FONT_TITLE = str(DATA_DIR / "RobotoCondensed-Bold.ttf")


# --- Funciones de cálculo de nivel ---
def get_xp_for_level(level: int) -> int:
    """Calcula la XP necesaria para alcanzar un nivel."""
    return 5 * (level ** 2) + 50 * level + 100

def get_level_from_xp(xp: int) -> int:
    """Calcula el nivel actual basado en la XP total."""
    level = 0
    while True:
        xp_needed = get_xp_for_level(level)
        if xp < xp_needed:
            return level
        level += 1

class Reputation(commands.Cog):
    """Sistema avanzado de perfiles, reputación y economía."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session = aiohttp.ClientSession() # Para descargar imágenes
        DATA_DIR.mkdir(exist_ok=True)
        self.db = sqlite3.connect(DB_PATH)
        self.db.row_factory = sqlite3.Row
        self._setup_database()

    def _setup_database(self):
        cursor = self.db.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS profiles (
                user_id INTEGER NOT NULL,
                guild_id INTEGER NOT NULL,
                reputation INTEGER DEFAULT 0,
                bio TEXT,
                xp INTEGER DEFAULT 0,
                level INTEGER DEFAULT 0,
                credits INTEGER DEFAULT 0,
                profile_color TEXT,
                profile_bg_url TEXT,
                PRIMARY KEY (user_id, guild_id)
            )
        """)
        cursor.execute("PRAGMA table_info(profiles)")
        columns = [row['name'] for row in cursor.fetchall()]
        expected_columns = {
            "xp": "INTEGER DEFAULT 0", "level": "INTEGER DEFAULT 0",
            "credits": "INTEGER DEFAULT 0", "profile_color": "TEXT", "profile_bg_url": "TEXT"
        }
        for col, col_type in expected_columns.items():
            if col not in columns:
                print(f"Añadiendo columna '{col}' a la tabla de perfiles...")
                cursor.execute(f"ALTER TABLE profiles ADD COLUMN {col} {col_type}")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rep_cooldowns (
                giver_id INTEGER NOT NULL, guild_id INTEGER NOT NULL,
                last_rep_timestamp INTEGER NOT NULL, PRIMARY KEY (giver_id, guild_id)
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS daily_cooldowns (
                user_id INTEGER NOT NULL, guild_id INTEGER NOT NULL,
                last_daily_timestamp INTEGER NOT NULL, PRIMARY KEY (user_id, guild_id)
            )
        """)
        self.db.commit()

    def _get_or_create_profile(self, user_id: int, guild_id: int):
        cursor = self.db.cursor()
        cursor.execute("SELECT * FROM profiles WHERE user_id = ? AND guild_id = ?", (user_id, guild_id))
        profile = cursor.fetchone()
        if not profile:
            cursor.execute("INSERT INTO profiles (user_id, guild_id) VALUES (?, ?)", (user_id, guild_id))
            self.db.commit()
            cursor.execute("SELECT * FROM profiles WHERE user_id = ? AND guild_id = ?", (user_id, guild_id))
            profile = cursor.fetchone()
        return profile

    def _add_xp(self, user_id: int, guild_id: int, amount: int):
        profile = self._get_or_create_profile(user_id, guild_id)
        new_xp = profile['xp'] + amount
        new_level = get_level_from_xp(new_xp)
        cursor = self.db.cursor()
        cursor.execute("UPDATE profiles SET xp = ?, level = ? WHERE user_id = ? AND guild_id = ?", (new_xp, new_level, user_id, guild_id))
        self.db.commit()
        return new_level > profile['level']

    @commands.command(name='rep')
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def give_rep(self, ctx: commands.Context, member: discord.Member):
        """Da un punto de reputación a otro usuario (una vez cada 24h)."""
        giver = ctx.author
        receiver = member
        if giver.id == receiver.id:
            return await ctx.send(embed=discord.Embed(description="No puedes darte reputación a ti mismo.", color=discord.Color.orange()))
        if receiver.bot:
            return await ctx.send(embed=discord.Embed(description="No puedes dar reputación a un bot.", color=discord.Color.orange()))
        cursor = self.db.cursor()
        cursor.execute("SELECT last_rep_timestamp FROM rep_cooldowns WHERE giver_id = ? AND guild_id = ?", (giver.id, ctx.guild.id))
        cooldown_record = cursor.fetchone()
        now = int(datetime.datetime.utcnow().timestamp())
        if cooldown_record:
            last_rep_time = cooldown_record['last_rep_timestamp']
            cooldown_seconds = REP_COOLDOWN_HOURS * 3600
            if (now - last_rep_time) < cooldown_seconds:
                remaining_time = cooldown_seconds - (now - last_rep_time)
                hours, rem = divmod(remaining_time, 3600)
                minutes, _ = divmod(rem, 60)
                return await ctx.send(embed=discord.Embed(description=f"Ya has dado reputación hoy. Podrás dar otra en **{int(hours)}h {int(minutes)}m**.", color=discord.Color.red()))
        profile = self._get_or_create_profile(receiver.id, ctx.guild.id)
        new_rep = profile['reputation'] + 1
        cursor.execute("UPDATE profiles SET reputation = ? WHERE user_id = ? AND guild_id = ?", (new_rep, receiver.id, ctx.guild.id))
        self._add_xp(giver.id, ctx.guild.id, random.randint(10, 25))
        self._add_xp(receiver.id, ctx.guild.id, random.randint(15, 30))
        cursor.execute("INSERT OR REPLACE INTO rep_cooldowns (giver_id, guild_id, last_rep_timestamp) VALUES (?, ?, ?)", (giver.id, ctx.guild.id, now))
        self.db.commit()
        embed = discord.Embed(description="¡Un nuevo punto de reputación ha sido entregado!", color=discord.Color.green(), timestamp=datetime.datetime.utcnow())
        embed.set_author(name=f"{giver.display_name} → {receiver.display_name}", icon_url=giver.display_avatar.url)
        embed.set_thumbnail(url=receiver.display_avatar.url)
        embed.add_field(name="Receptor", value=f"{receiver.mention} ahora tiene **{new_rep}** puntos de reputación.")
        await ctx.send(embed=embed)

    @commands.command(name='daily')
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def claim_daily(self, ctx: commands.Context):
        """Reclama tu recompensa diaria de créditos."""
        user = ctx.author
        cursor = self.db.cursor()
        cursor.execute("SELECT last_daily_timestamp FROM daily_cooldowns WHERE user_id = ? AND guild_id = ?", (user.id, ctx.guild.id))
        cooldown_record = cursor.fetchone()
        now = int(datetime.datetime.utcnow().timestamp())
        if cooldown_record:
            last_daily_time = cooldown_record['last_daily_timestamp']
            cooldown_seconds = DAILY_COOLDOWN_HOURS * 3600
            if (now - last_daily_time) < cooldown_seconds:
                remaining_time = cooldown_seconds - (now - last_daily_time)
                hours, rem = divmod(remaining_time, 3600)
                minutes, _ = divmod(rem, 60)
                return await ctx.send(embed=discord.Embed(description=f"Ya has reclamado tu recompensa diaria. Vuelve en **{int(hours)}h {int(minutes)}m**.", color=discord.Color.red()))
        reward = random.randint(100, 500)
        profile = self._get_or_create_profile(user.id, ctx.guild.id)
        new_credits = profile['credits'] + reward
        cursor.execute("UPDATE profiles SET credits = ? WHERE user_id = ? AND guild_id = ?", (new_credits, user.id, ctx.guild.id))
        cursor.execute("INSERT OR REPLACE INTO daily_cooldowns (user_id, guild_id, last_daily_timestamp) VALUES (?, ?, ?)", (user.id, ctx.guild.id, now))
        leveled_up = self._add_xp(user.id, ctx.guild.id, random.randint(20, 40))
        self.db.commit()
        embed = discord.Embed(title="🎁 Recompensa Diaria", description=f"¡Has reclamado **{reward}** créditos! Ahora tienes un total de **{new_credits}**.", color=discord.Color.gold())
        if leveled_up:
            new_profile = self._get_or_create_profile(user.id, ctx.guild.id)
            embed.set_footer(text=f"🎉 ¡Felicidades! ¡Has subido al nivel {new_profile['level']}!")
        await ctx.send(embed=embed)

    @commands.command(name='profile')
    async def view_profile(self, ctx: commands.Context, member: discord.Member = None):
        """Muestra tu perfil o el de otro usuario como una imagen."""
        target = member or ctx.author
        profile = self._get_or_create_profile(target.id, ctx.guild.id)
        
        await ctx.defer() # El procesamiento de imagen puede tardar

        # --- Generación de la tarjeta de perfil ---
        card = await self.create_profile_card(target, profile)
        
        # Delete recent bot embed messages (if any) so the channel only shows the generated image
        try:
            now = datetime.datetime.utcnow()
            async for msg in ctx.channel.history(limit=8, before=ctx.message):
                # only consider our bot's messages
                if msg.author.id != self.bot.user.id:
                    continue
                # delete messages that contain an embed and were sent very recently (<=10s)
                if msg.embeds:
                    age = (now - msg.created_at).total_seconds()
                    if age <= 10:
                        try:
                            await msg.delete()
                        except Exception:
                            # ignore delete errors (missing perms, etc.)
                            pass
        except Exception:
            # ignore history errors
            pass

        # Send only the generated image file (no embed)
        with BytesIO() as image_binary:
            card.save(image_binary, 'PNG')
            image_binary.seek(0)
            await ctx.send(file=discord.File(fp=image_binary, filename='profile.png'))

    async def create_profile_card(self, user: discord.Member, profile_data: sqlite3.Row) -> Image:
        # --- Descargar imágenes ---
        bg_url = profile_data['profile_bg_url'] or "https://i.imgur.com/S2pS1gG.png" # Un fondo por defecto
        avatar_url = user.display_avatar.url
        
        try:
            async with self.session.get(bg_url) as resp:
                if resp.status == 200:
                    bg_bytes = await resp.read()
                    bg_image = Image.open(BytesIO(bg_bytes)).convert("RGBA")
                else: # Fallback si la URL del fondo falla
                    bg_image = Image.new("RGBA", (900, 600), (20, 20, 20))
        except Exception:
            bg_image = Image.new("RGBA", (900, 600), (20, 20, 20))

        try:
            async with self.session.get(avatar_url) as resp:
                if resp.status == 200:
                    avatar_bytes = await resp.read()
                    avatar_image = Image.open(BytesIO(avatar_bytes)).convert("RGBA")
                else:
                    avatar_image = None
        except Exception:
            avatar_image = None

        # --- Preparar lienzo ---
        card = Image.new("RGBA", (900, 600))
        
        # Fondo
        bg_image = bg_image.resize((900, 600))
        card.paste(bg_image, (0, 0))
        
        # Capa oscura para legibilidad
        overlay = Image.new("RGBA", (900, 600), (0, 0, 0, 150))
        card.paste(overlay, (0, 0), mask=overlay) # Usar paste con máscara para transparencia

        draw = ImageDraw.Draw(card)
        
        # --- Avatar ---
        avatar_size = 180
        if avatar_image:
            avatar_image = avatar_image.resize((avatar_size, avatar_size))
            # Máscara circular para el avatar
            mask = Image.new('L', (avatar_size, avatar_size), 0)
            draw_mask = ImageDraw.Draw(mask)
            draw_mask.ellipse((0, 0, avatar_size, avatar_size), fill=255)
            card.paste(avatar_image, (50, 50), mask)
        else: # Dibuja un círculo si el avatar falla
            draw.ellipse((50, 50, 50 + avatar_size, 50 + avatar_size), fill=(80, 80, 80))


        # --- Textos ---
        try:
            font_user = ImageFont.truetype(FONT_BOLD, 48)
            font_title = ImageFont.truetype(FONT_TITLE, 32)
            font_text = ImageFont.truetype(FONT_REGULAR, 24)
        except IOError:
            font_user = ImageFont.load_default()
            font_title = ImageFont.load_default()
            font_text = ImageFont.load_default()

        # Nombre de usuario
        draw.text((260, 70), user.display_name, font=font_user, fill=(255, 255, 255))
        
        # --- Barra de XP ---
        xp_for_next_level = get_xp_for_level(profile_data['level'])
        xp_in_current_level = profile_data['xp'] - (get_xp_for_level(profile_data['level'] - 1) if profile_data['level'] > 0 else 0)
        xp_needed_for_this_level = xp_for_next_level - (get_xp_for_level(profile_data['level'] - 1) if profile_data['level'] > 0 else 0)
        progress = xp_in_current_level / xp_needed_for_this_level if xp_needed_for_this_level > 0 else 0
        
        # Color de la barra
        try:
            bar_color = tuple(int(profile_data['profile_color'].lstrip('#')[i:i+2], 16) for i in (0, 2, 4))
        except:
            bar_color = (114, 137, 218) # Color azul de Discord por defecto

        # Barra de fondo
        draw.rectangle((260, 140, 850, 170), fill=(70, 70, 70))
        # Barra de progreso
        if progress > 0:
            draw.rectangle((260, 140, 260 + (590 * progress), 170), fill=bar_color)
        # Texto de XP
        xp_text = f"{xp_in_current_level} / {xp_needed_for_this_level} XP"
        draw.text((270, 142), xp_text, font=font_text, fill=(255, 255, 255))
        
        # Nivel
        draw.text((800, 100), f"NIVEL {profile_data['level']}", font=font_title, fill=(255, 255, 255), anchor="ra")

        # --- Stats ---
        draw.text((50, 300), "CRÉDITOS", font=font_title, fill=(200, 200, 200))
        draw.text((50, 340), f"{profile_data['credits']}", font=font_user, fill=(255, 255, 255))
        
        draw.text((350, 300), "REPUTACIÓN", font=font_title, fill=(200, 200, 200))
        draw.text((350, 340), f"{profile_data['reputation']}", font=font_user, fill=(255, 255, 255))

        # --- Biografía ---
        draw.line([(50, 420), (850, 420)], fill=(70, 70, 70), width=2)
        bio = profile_data['bio'] or "Sin biografía establecida."
        lines = []
        if len(bio) > 50:
            words = bio.split(' ')
            current_line = ""
            for word in words:
                if len(current_line) + len(word) + 1 < 50:
                    current_line += word + " "
                else:
                    lines.append(current_line)
                    current_line = word + " "
            lines.append(current_line)
        else:
            lines.append(bio)
        
        draw.text((50, 440), "\n".join(lines[:3]), font=font_text, fill=(220, 220, 220))

        return card

    @commands.command(name='setbio')
    async def set_bio(self, ctx: commands.Context, *, bio_text: str):
        """Establece tu biografía personal para tu perfil."""
        if len(bio_text) > 200:
            return await ctx.send(embed=discord.Embed(description="Tu biografía no puede tener más de 200 caracteres.", color=discord.Color.red()))
        cursor = self.db.cursor()
        cursor.execute("INSERT OR IGNORE INTO profiles (user_id, guild_id) VALUES (?, ?)", (ctx.author.id, ctx.guild.id))
        cursor.execute("UPDATE profiles SET bio = ? WHERE user_id = ? AND guild_id = ?", (bio_text, ctx.author.id, ctx.guild.id))
        self.db.commit()
        await ctx.send(embed=discord.Embed(description="✅ Tu biografía ha sido actualizada.", color=discord.Color.green()))

    @commands.command(name='setcolor')
    async def set_color(self, ctx: commands.Context, hex_color: str):
        """Establece el color de tu perfil. Usa un código HEX (ej: #7289DA)."""
        try:
            color = discord.Color.from_str(hex_color)
        except ValueError:
            return await ctx.send(embed=discord.Embed(description="Formato de color inválido. Usa un código hexadecimal, por ejemplo: `#FF5733`.", color=discord.Color.red()))
        cursor = self.db.cursor()
        cursor.execute("INSERT OR IGNORE INTO profiles (user_id, guild_id) VALUES (?, ?)", (ctx.author.id, ctx.guild.id))
        cursor.execute("UPDATE profiles SET profile_color = ? WHERE user_id = ? AND guild_id = ?", (str(color), ctx.author.id, ctx.guild.id))
        self.db.commit()
        embed = discord.Embed(description="✅ El color de tu perfil ha sido actualizado.", color=color)
        await ctx.send(embed=embed)

    @commands.command(name='setbg')
    async def set_background(self, ctx: commands.Context, image_url: str):
        """Establece una imagen de fondo para tu perfil."""
        if not (image_url.startswith('http://') or image_url.startswith('https://')) or not any(image_url.endswith(ext) for ext in ['.png', '.jpg', '.jpeg', '.gif', '.webp']):
            return await ctx.send(embed=discord.Embed(description="URL inválida. Asegúrate de que sea un enlace directo a una imagen (png, jpg, gif, etc.).", color=discord.Color.red()))
        cursor = self.db.cursor()
        cursor.execute("INSERT OR IGNORE INTO profiles (user_id, guild_id) VALUES (?, ?)", (ctx.author.id, ctx.guild.id))
        cursor.execute("UPDATE profiles SET profile_bg_url = ? WHERE user_id = ? AND guild_id = ?", (image_url, ctx.author.id, ctx.guild.id))
        self.db.commit()
        embed = discord.Embed(description="✅ La imagen de fondo de tu perfil ha sido actualizada.", color=discord.Color.green())
        embed.set_image(url=image_url)
        await ctx.send(embed=embed)

    @commands.command(name='toprep', aliases=['leaderboard'])
    async def rep_leaderboard(self, ctx: commands.Context):
        """Muestra el top 10 de reputación en el servidor."""
        cursor = self.db.cursor()
        cursor.execute("SELECT user_id, reputation FROM profiles WHERE guild_id = ? AND reputation > 0 ORDER BY reputation DESC LIMIT 10", (ctx.guild.id,))
        leaderboard = cursor.fetchall()
        if not leaderboard:
            return await ctx.send(embed=discord.Embed(description="Nadie tiene puntos de reputación en este servidor todavía.", color=discord.Color.gold()))
        embed = discord.Embed(title=f"🏆 Top 10 de Reputación en {ctx.guild.name}", color=discord.Color.gold(), timestamp=datetime.datetime.utcnow())
        description = ""
        for i, row in enumerate(leaderboard):
            user = self.bot.get_user(row['user_id'])
            user_name = user.display_name if user else f"Usuario Desconocido ({row['user_id']})"
            rank_emoji = {0: '🥇', 1: '🥈', 2: '🥉'}.get(i, f'**#{i+1}**')
            description += f"{rank_emoji} **{user_name}** — `{row['reputation']}` puntos\n"
        embed.description = description
        await ctx.send(embed=embed)

    @commands.command(name='profileedit')
    async def profile_edit_link(self, ctx: commands.Context):
        """Devuelve un enlace a la web donde el usuario puede iniciar sesión y editar su perfil."""
        # Base URL configurable via environment variable (useful for production)
        base = os.getenv('WEB_BASE_URL', 'http://127.0.0.1:5000')
        # Ensure we include the user and guild in the query so the site can prefill
        url = f"{base}/?user_id={ctx.author.id}&guild_id={ctx.guild.id}"
        embed = discord.Embed(title="Editar perfil en la web", description=f"Haz clic en el siguiente enlace para abrir el editor de perfil y seguir los pasos para iniciar sesión con Discord:\n\n{url}", color=discord.Color.blurple())
        embed.set_footer(text="Necesitarás iniciar sesión con Discord en la web para poder editar tu perfil")
        await ctx.send(embed=embed)

    async def cog_unload(self):
        await self.session.close()
        self.db.close()

async def setup(bot: commands.Bot):
    await bot.add_cog(Reputation(bot))