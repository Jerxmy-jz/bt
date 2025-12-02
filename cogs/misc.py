import os
import re
import discord
from discord.ext import commands
import datetime

EMBED_IMAGE_URL = os.getenv('EMBED_IMAGE_URL')

import json
from pathlib import Path
from io import BytesIO
import aiohttp
from PIL import Image, ImageDraw, ImageFont, ImageOps
import textwrap

# persistent per-guild embed settings
# Make DATA_DIR absolute to the script's parent directory's 'data' folder
# This resolves issues where the bot is run from a different working directory.
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
DATA_DIR.mkdir(exist_ok=True)
EMBED_SETTINGS = DATA_DIR / "embed_settings.json"
if not EMBED_SETTINGS.exists():
    EMBED_SETTINGS.write_text(json.dumps({}))

def load_embed_settings():
    try:
        return json.loads(EMBED_SETTINGS.read_text())
    except Exception:
        return {}

def save_embed_settings(d):
    try:
        EMBED_SETTINGS.write_text(json.dumps(d, indent=2))
    except Exception:
        pass

# chat triggers storage
CHAT_TRIGGERS = DATA_DIR / 'chat_triggers.json'
if not CHAT_TRIGGERS.exists():
    CHAT_TRIGGERS.write_text(json.dumps({}))

def load_chat_triggers():
    try:
        return json.loads(CHAT_TRIGGERS.read_text())
    except Exception:
        return {}

def save_chat_triggers(d):
    try:
        CHAT_TRIGGERS.write_text(json.dumps(d, indent=2, ensure_ascii=False))
    except Exception:
        pass


def owner_or_allowed():
    """Return a commands.check decorator that allows either the bot owner or an env-configured ID to run the command."""
    async def predicate(ctx):
        # If specific admin id is configured, allow it
        allowed = os.getenv('HELP_BG_ALLOWED_ID')
        if allowed:
            try:
                if ctx.author.id == int(allowed):
                    return True
            except Exception:
                pass
        # fallback to library owner-check
        return await ctx.bot.is_owner(ctx.author)

    return commands.check(predicate)


class HelpView(discord.ui.View):
    """Interactive View for the paginated help command."""
    def __init__(self, ctx, pages_content, render_callback):
        super().__init__(timeout=180)
        self.ctx = ctx
        self.pages = pages_content
        self.render_callback = render_callback
        self.current_page = 0
        self.message = None

    async def start(self):
        """Starts the view and sends the initial message."""
        try:
            self.ctx.author_dm = self.ctx.author_dm or await self.ctx.author.create_dm()
            img_bytes = await self.render_callback(self.pages[self.current_page], self.current_page, len(self.pages))
            if not img_bytes:
                await self.ctx.author_dm.send("Lo siento, no pude generar la imagen de ayuda.")
                return

            self.message = await self.ctx.author_dm.send(file=discord.File(img_bytes, filename=f'help_page_{self.current_page}.png'), view=self)
        except discord.Forbidden:
            await self.ctx.send("No pude enviarte la ayuda por DM. Asegúrate de permitir mensajes privados desde este servidor.")
        except Exception as e:
            print(f"Error sending initial help message: {e}")

    async def update_message(self):
        """Updates the message with the new page content."""
        if not self.message:
            return

        # Disable buttons while processing
        self.previous_button.disabled = True
        self.next_button.disabled = True
        await self.message.edit(view=self)

        img_bytes = await self.render_callback(self.pages[self.current_page], self.current_page, len(self.pages))
        if not img_bytes:
            # Re-enable buttons on failure
            self.previous_button.disabled = self.current_page == 0
            self.next_button.disabled = self.current_page == len(self.pages) - 1
            await self.message.edit(view=self)
            return

        # Re-enable buttons after processing
        self.previous_button.disabled = self.current_page == 0
        self.next_button.disabled = self.current_page == len(self.pages) - 1

        attachment = discord.File(img_bytes, filename=f'help_page_{self.current_page}.png')
        await self.message.edit(attachments=[attachment], view=self)

    @discord.ui.button(label="Anterior", style=discord.ButtonStyle.grey, disabled=True)
    async def previous_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if self.current_page > 0:
            self.current_page -= 1
            await self.update_message()

    @discord.ui.button(label="Siguiente", style=discord.ButtonStyle.grey)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if self.current_page < len(self.pages) - 1:
            self.current_page += 1
            await self.update_message()

    async def on_timeout(self):
        if not self.message:
            return
        # Remove buttons on timeout
        for item in self.children:
            item.disabled = True
        try:
            await self.message.edit(view=self)
        except discord.NotFound:
            pass # Message was deleted

class Misc(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # cooldown (guild, target_user, channel) -> timestamp
        self.session = aiohttp.ClientSession()
        self._trigger_cooldowns = {}
        self.afk_users = {}  # guild_id -> {user_id: {'reason': str, 'time': datetime}}

    @commands.command(name="ping")
    async def ping(self, ctx):
        """Muestra la latencia del bot."""
        latency_ms = self.bot.latency * 1000
        await ctx.send(embed=discord.Embed(title="Latencia", description=f"{latency_ms:.2f} ms", color=discord.Color.blue()))

    @commands.command(name="commands", aliases=["cmds", "help"])
    async def commands_embed(self, ctx):
        """Send an embed with a short guide of available commands and permissions."""
        # Purple chrome-like color
        color = discord.Color.from_rgb(115, 0, 230)
        embed = discord.Embed(title="✨ Guía rápida de comandos ✨", description="Aquí tienes los comandos principales organizados por categoría.", color=color, timestamp=datetime.datetime.utcnow())
        # Author + thumbnail with bot avatar
        try:
            embed.set_author(name=f"{self.bot.user.name}", icon_url=self.bot.user.display_avatar.url)
            # use bot avatar as thumbnail and optionally a decorative image
            embed.set_thumbnail(url=self.bot.user.display_avatar.url)
            # Prefer an image file placed in data/help_embed.png (so the embed can attach and display it)
            help_img_path = DATA_DIR / 'help_embed.png'
            if help_img_path.exists():
                # we'll attach the file when sending the message and reference it in the embed
                embed.set_image(url=f"attachment://{help_img_path.name}")
            elif EMBED_IMAGE_URL:
                # fall back to the configured EMBED_IMAGE_URL
                embed.set_image(url=EMBED_IMAGE_URL)
        except Exception:
            pass

        # Public embed: only show Music and Moderation
        embed.add_field(name="🎵 Música", value="`n!play <url o búsqueda>` — Reproduce/encola (soporta playlists)", inline=False)
        embed.add_field(name="🛡️ Moderación", value="`n!ban` `n!kick` `n!mute` `n!unmute` `n!warn` `n!warns`", inline=False)

        # Public note that full help is sent privately
        embed.add_field(name="Guía completa", value="Te he enviado la lista completa de comandos por mensaje privado (DM).", inline=False)
        embed.add_field(name="🔎 Consejos", value="Usa enlaces válidos o términos de búsqueda para `n!play`. Si la canción falla se mostrará un error en rojo.", inline=False)
        embed.set_footer(text="Bot creado — Asegúrate de conceder permisos: Manage Roles, Ban Members, Connect, Speak, Send Messages")

        # Send the minimal public embed first
        await ctx.send(embed=embed)

        # Build the full help text (re-use the full listings previously present)
        pages_content = [
            ("🛡️ Comandos de Moderación",
             [
                 ("`!ban <user> [motivo]`", "Banea a un usuario del servidor."),
                 ("`!kick <user> [motivo]`", "Expulsa a un usuario del servidor."),
                 ("`!mute <user> [duración]`", "Silencia a un usuario (ej: 1h, 1d)."),
                 ("`!unmute <user>`", "Le quita el silencio a un usuario."),
                 ("`!warn <user> [motivo]`", "Añade una advertencia a un usuario."),
                 ("`!warns <user>`", "Muestra el historial de advertencias."),
                 ("`!delwarn <user> <id|all>`", "Elimina una o todas las advertencias.")
             ]),
            ("🎵 Comandos de Música",
             [
                 ("`!play <url o búsqueda>`", "Reproduce o añade una canción a la cola."),
                 ("`!stop`", "Detiene la música y vacía la cola."),
                 ("`!skip`", "Salta a la siguiente canción en la cola."),
                 ("`!queue`", "Muestra la lista de canciones en espera."),
                 ("`!join` / `!leave`", "El bot entra o sale de tu canal de voz.")
             ]),
            ("⚙️ Utilidades y Perfiles",
             [
                 ("**Utilidades**", ""),
                 ("`!ping`", "Muestra la latencia del bot."),
                 ("`!avatar [usuario]`", "Muestra el avatar de un usuario."),
                 ("`!banner [usuario]`", "Muestra el banner de un usuario."),
                 ("**Perfiles y Reputación**", ""),
                 ("`!profile [usuario]`", "Muestra el perfil de reputación."),
                 ("`!rep <usuario>`", "Otorga un punto de reputación (diario)."),
                 ("`!daily`", "Reclama tu recompensa diaria."),
                 ("`!toprep`", "Muestra el top de reputación del servidor."),
                 ("`!setbio <texto>`", "Establece tu biografía en el perfil."),
                 ("`!setcolor <#hex>`", "Establece el color de tu perfil."),
                 ("`!setbg <url>`", "Establece el fondo de tu perfil.")
             ])
        ]

        # Use a View for paginated help in DMs
        ctx.author_dm = None # To cache the DM channel
        view = HelpView(ctx, pages_content, self._render_help_image)
        await view.start()

    @commands.command(name='afk')
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def afk(self, ctx, *, reason: str = "Sin razón especificada"):
        """Te marca como AFK con un embed personalizado. El bot responderá a quienes te mencionen."""
        guild_id = ctx.guild.id
        user_id = ctx.author.id

        if guild_id not in self.afk_users:
            self.afk_users[guild_id] = {}

        self.afk_users[guild_id][user_id] = {
            'reason': reason,
            'time': datetime.datetime.now(datetime.timezone.utc),
            'original_nick': ctx.author.nick or ctx.author.name
        }

        if ctx.author != ctx.guild.owner:
            try:
                new_nick = f"[AFK] {ctx.author.nick or ctx.author.name}"
                await ctx.author.edit(nick=new_nick[:32])
            except (discord.Forbidden, Exception):
                pass # Ignorar silenciosamente si no se puede cambiar el apodo

        # Generar y enviar el embed con imagen de fondo
        img_bytes = await self._render_afk_image(ctx.author, reason)
        if img_bytes:
            await ctx.send(file=discord.File(img_bytes, filename="afk_status.png"))
        else:
            # Fallback a un embed simple si la imagen falla
            embed = discord.Embed(title="🌙 Estado AFK activado", color=discord.Color.blue())
            embed.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
            embed.add_field(name="Razón", value=reason, inline=False)
            embed.set_footer(text="El bot informará a quienes te mencionen.")
            await ctx.send(embed=embed)

    @commands.command(name="say")
    @commands.has_permissions(manage_messages=True)
    async def say(self, ctx, *, message: str):
        await ctx.message.delete()
        await ctx.send(message)

    @commands.command(name='setchat')
    @commands.has_permissions(manage_guild=True)
    async def setchat(self, ctx, member: str, *, message: str):
        """Set a trigger message for a member. Every time they are mentioned or their name is said, the bot will show the set message in channel."""
        if not message or not message.strip():
            await ctx.send('Uso: `n!setchat @usuario|<id> <mensaje>` — escribe el mensaje a mostrar cuando alguien mencione al usuario.')
            return

        # Accept a mention/member string or a numeric ID
        target_id = None
        target_member = None
        try:
            # if passed a mention like <@!123> or <@123>
            if member.startswith('<@') and member.endswith('>'):
                # strip non-digits
                import re

                found = re.search(r"(\d+)", member)
                if found:
                    target_id = int(found.group(1))
            elif member.isdigit():
                target_id = int(member)
            else:
                # try to resolve by name within guild as fallback
                try:
                    target_member = await commands.MemberConverter().convert(ctx, member)
                    target_id = target_member.id
                except Exception:
                    target_id = None
        except Exception:
            target_id = None

        if not target_id:
            await ctx.send('No pude resolver ese objetivo. Usa una mención o un ID de usuario válido.')
            return

        # try to show a nice mention in confirmation
        try:
            target_member = ctx.guild.get_member(target_id) or await self.bot.fetch_user(target_id)
        except Exception:
            target_member = None

        data = load_chat_triggers()
        g = str(ctx.guild.id)
        data[g] = data.get(g, {})
        data[g][str(target_id)] = message.strip()
        save_chat_triggers(data)

        if isinstance(target_member, discord.Member):
            await ctx.send(f'Mensaje guardado para {target_member.mention}.')
        else:
            await ctx.send(f'Mensaje guardado para ID {target_id}.')

    @commands.command(name='unsetchat')
    @commands.has_permissions(manage_guild=True)
    async def unsetchat(self, ctx, member: str):
        # Accept mention or numeric id
        target_id = None
        try:
            if member.startswith('<@') and member.endswith('>'):
                import re

                found = re.search(r"(\d+)", member)
                if found:
                    target_id = int(found.group(1))
            elif member.isdigit():
                target_id = int(member)
            else:
                try:
                    mobj = await commands.MemberConverter().convert(ctx, member)
                    target_id = mobj.id
                except Exception:
                    target_id = None
        except Exception:
            target_id = None

        if not target_id:
            await ctx.send('No pude resolver ese objetivo. Usa una mención o un ID de usuario válido.')
            return

        data = load_chat_triggers()
        g = str(ctx.guild.id)
        if g not in data or str(target_id) not in data[g]:
            try:
                u = ctx.guild.get_member(target_id) or await self.bot.fetch_user(target_id)
                display = u.mention if isinstance(u, discord.Member) else f'ID {target_id}'
            except Exception:
                display = f'ID {target_id}'
            await ctx.send(f'No hay mensaje establecido para {display}.')
            return

        del data[g][str(target_id)]
        save_chat_triggers(data)
        try:
            u = ctx.guild.get_member(target_id) or await self.bot.fetch_user(target_id)
            display = u.mention if isinstance(u, discord.Member) else f'ID {target_id}'
        except Exception:
            display = f'ID {target_id}'
        await ctx.send(f'Mensaje eliminado para {display}.')

    @commands.command(name='listchats')
    @commands.has_permissions(manage_guild=True)
    async def listchats(self, ctx):
        data = load_chat_triggers()
        g = str(ctx.guild.id)
        items = data.get(g, {})
        if not items:
            await ctx.send('No hay mensajes establecidos en este servidor.')
            return
        emb = discord.Embed(title='Mensajes configurados', color=discord.Color.blurple())
        for uid, msg in items.items():
            try:
                m = await self.bot.fetch_user(int(uid))
                emb.add_field(name=f'{m} (ID: {uid})', value=msg if len(msg) < 200 else msg[:197] + '...', inline=False)
            except Exception:
                emb.add_field(name=f'ID: {uid}', value=msg if len(msg) < 200 else msg[:197] + '...', inline=False)
        await ctx.send(embed=emb)

    @commands.command(name='sethelpimg', hidden=True)
    @owner_or_allowed()
    async def set_help_image(self, ctx, url: str = None):
        """(Owner/Admin) Establece la imagen de fondo para la tarjeta de ayuda. Puedes pasar una URL o adjuntar una imagen al comando."""
        help_img_path = DATA_DIR / 'help_embed.png'
        # If attachment present, prefer it
        if ctx.message.attachments:
            att = ctx.message.attachments[0]
            try:
                async with self.session.get(att.url) as resp:
                    if resp.status == 200:
                        help_img_path.write_bytes(await resp.read())
                        await ctx.send('Imagen de fondo de ayuda guardada desde attachment.')
                    return
            except Exception as e:
                await ctx.send(f'Error al descargar attachment: {e}')
                return

        if url:
            if not (url.startswith('http://') or url.startswith('https://')):
                await ctx.send('Proporciona una URL válida (http/https) o adjunta una imagen.')
                return
            try:
                async with self.session.get(url) as resp:
                    if resp.status == 200:
                        help_img_path.write_bytes(await resp.read())
                        await ctx.send('Imagen de fondo de ayuda guardada desde URL.')
                        return
                    else:
                        await ctx.send(f'No pude descargar la URL (status {resp.status}).')
                        return
            except Exception as e:
                await ctx.send(f'Error al descargar la URL: {e}')
                return

        await ctx.send('Usa `n!sethelpimg <url>` o ejecuta el comando con una imagen adjunta.')

    async def _render_help_image(self, page_content: tuple, page_num: int, total_pages: int) -> BytesIO:
        """Render the provided help text onto an image using the configured help background if available.
        Returns BytesIO with PNG bytes or None on error."""
        try:
            help_img_path = DATA_DIR / 'help_embed.png'
            category_title, commands_list = page_content
            
            width = 1200
            padding = 40
            if help_img_path.exists():
                bg = Image.open(str(help_img_path)).convert('RGBA')
                # resize background to width while preserving aspect
                ratio = width / bg.width
                height = int(bg.height * ratio)
                bg = bg.resize((width, max(height, 800))) # Ensure a minimum height
            else: # Fallback to a default URL if no image is set
                default_bg_url = "https://i.pinimg.com/736x/e0/34/3e/e0343e31006509a6eaec71656c364369.jpg"
                try:
                    async with self.session.get(default_bg_url) as resp:
                        if resp.status == 200:
                            bg_bytes = await resp.read()
                            bg = Image.open(BytesIO(bg_bytes)).convert('RGBA')
                            ratio = width / bg.width
                            height = int(bg.height * ratio)
                            bg = bg.resize((width, max(height, 800)))
                        else: # Final fallback to a plain color
                            height = 800
                            bg = Image.new('RGBA', (width, height), (30, 30, 30))
                except Exception:
                    height = 800
                    bg = Image.new('RGBA', (width, height), (30, 30, 30))

            # Add a semi-transparent dark overlay for text readability
            overlay = Image.new('RGBA', bg.size, (0, 0, 0, 180))
            bg = Image.alpha_composite(bg, overlay)

            draw = ImageDraw.Draw(bg)

            # try fonts from data dir like other cog; fallback to default
            try:
                # Use bundled fonts to avoid dependency on local files
                font_main_title = ImageFont.truetype("arialbd.ttf", 48)
                font_category = ImageFont.truetype("arialbd.ttf", 38)
                font_cmd = ImageFont.truetype("consola.ttf", 26) # Monospaced for commands
                font_desc = ImageFont.truetype("arial.ttf", 26)
            except Exception:
                font_main_title = ImageFont.load_default(size=48)
                font_category = ImageFont.load_default(size=38)
                font_cmd = ImageFont.load_default(size=26)
                font_desc = ImageFont.load_default(size=26)

            # Draw bot avatar top-left
            try:
                avatar_url = self.bot.user.display_avatar.replace(size=128).url
                async with self.session.get(avatar_url) as resp:
                    if resp.status == 200:
                        av_bytes = await resp.read()
                        av = Image.open(BytesIO(av_bytes)).convert('RGBA').resize((100, 100))
                        # Create a circular mask for the avatar
                        mask = Image.new('L', av.size, 0)
                        draw_mask = ImageDraw.Draw(mask)
                        draw_mask.ellipse((0, 0) + av.size, fill=255)
                        bg.paste(av, (padding, padding), mask)
            except Exception as e:
                pass

            # Title
            title_x = padding + 120
            title_y = padding + 10
            draw.text((title_x, title_y), f"Guía de Comandos — {self.bot.user.name}", font=font_main_title, fill=(255, 255, 255))

            # --- Draw commands list ---
            y = padding + 150
            content_x = padding + 30
            content_width = width - (padding * 2) - 60
            
            # Calculate total height to draw the background box
            total_text_height = 40 # Initial padding
            total_text_height += font_category.getbbox(category_title)[3] - font_category.getbbox(category_title)[1] + 25
            for cmd, desc in commands_list:
                if "**" in cmd: # Sub-category
                    total_text_height += 35
                else:
                    total_text_height += 40 # Space per command

            # Draw the rounded rectangle background for the text
            draw.rounded_rectangle(
                (content_x - 20, y - 20, content_x + content_width + 20, y + total_text_height),
                radius=20,
                fill=(40, 40, 40, 180) # Semi-transparent dark grey
            )

            # Draw Category Title
            draw.text((content_x, y), category_title, font=font_category, fill=(255, 255, 150))
            y += font_category.getbbox(category_title)[3] - font_category.getbbox(category_title)[1] + 25

            # Draw Commands
            for cmd, desc in commands_list:
                if "**" in cmd: # It's a sub-category title like "**Utilidades**"
                    y += 15 # Extra space before sub-category
                    draw.text((content_x, y), cmd.replace("**", ""), font=font_category, fill=(220, 220, 220))
                    y += 40
                else:
                    draw.text((content_x, y), cmd, font=font_cmd, fill=(204, 102, 255)) # Command in purple
                    draw.text((content_x + 420, y), f"— {desc}", font=font_desc, fill=(230, 230, 230)) # Description in white
                    y += 40
            
            # Page number
            page_text = f"Página {page_num + 1} / {total_pages}"
            page_text_bbox = draw.textbbox((0,0), page_text, font=font_desc)
            page_text_width = page_text_bbox[2] - page_text_bbox[0]
            draw.text((width - page_text_width - padding, bg.height - 50), page_text, font=font_desc, fill=(200, 200, 200))
            
            out = BytesIO()
            bg.save(out, format='PNG')
            out.seek(0)
            return out
        except Exception as e:
            print(f"ERROR: Fallo al renderizar la imagen de ayuda: {e}")
            return None

    async def _render_afk_image(self, author: discord.Member, reason: str) -> BytesIO:
        """Renderiza una tarjeta de estado AFK con una imagen de fondo."""
        try:
            # Busca la imagen de fondo en data/images/afk.png (o .jpg)
            image_dir = DATA_DIR / 'images'
            image_path = None
            for ext in ['png', 'jpg', 'jpeg']:
                if (image_dir / f'afk.{ext}').exists():
                    image_path = image_dir / f'afk.{ext}'
                    break
            
            # Imprimir la ruta para depuración
            try:
                print(f"[AFK Render] Buscando imagen en: {image_path if image_path else 'No encontrada'}")
            except:
                pass

            width, height = 400, 120
            padding = 13

            if image_path:
                bg = Image.open(str(image_path)).convert('RGBA')
                # Redimensionar fondo para que coincida con el ancho, manteniendo el aspecto
                ratio = width / bg.width
                new_height = int(bg.height * ratio) if bg.height * ratio > height else height
                bg = bg.resize((width, new_height))
                # Recortar al centro para obtener la altura deseada
                top = (new_height - height) // 2
                bg = bg.crop((0, top, width, top + height))
            else:
                # Fallback a un color sólido si no se encuentra la imagen
                bg = Image.new('RGBA', (width, height), (35, 39, 42))

            # Superposición oscura para legibilidad del texto
            overlay = Image.new('RGBA', bg.size, (0, 0, 0, 180))
            bg = Image.alpha_composite(bg, overlay)

            draw = ImageDraw.Draw(bg)

            # Cargar fuentes
            try:
                font_title = ImageFont.truetype("arialbd.ttf", 22)
                font_reason = ImageFont.truetype("arial.ttf", 18)
                font_footer = ImageFont.truetype("arial.ttf", 16)
            except IOError:
                font_title = ImageFont.load_default(size=22)
                font_reason = ImageFont.load_default(size=18)
                font_footer = ImageFont.load_default(size=16)

            # Dibujar avatar del usuario
            avatar_size = 70
            try:
                async with self.session.get(author.display_avatar.replace(size=128).url) as resp:
                    if resp.status == 200:
                        av_bytes = await resp.read()
                        av = Image.open(BytesIO(av_bytes)).convert('RGBA').resize((avatar_size, avatar_size))
                        # Máscara circular para el avatar
                        mask = Image.new('L', av.size, 0)
                        draw_mask = ImageDraw.Draw(mask)
                        draw_mask.ellipse((0, 0) + av.size, fill=255)
                        bg.paste(av, (padding, (height - avatar_size) // 2), mask)
            except Exception:
                pass # Ignorar si falla la descarga del avatar

            # --- Dibujar texto ---
            text_x = padding + avatar_size + 20

            # Título
            draw.text((text_x, padding + 5), "Estado Ausente Establecido", font=font_title, fill=(255, 255, 255))

            # Razón (con ajuste de línea)
            reason_text = f"Motivo: {reason}"
            max_text_width = width - text_x - padding
            
            # Truncar el texto si es más largo que el espacio disponible para que quepa en una línea
            if font_reason.getbbox(reason_text)[2] > max_text_width:
                while font_reason.getbbox(reason_text + '...')[2] > max_text_width and len(reason_text) > 0:
                    reason_text = reason_text[:-1]
                reason_text += '...'

            draw.text((text_x, padding + 45), reason_text, font=font_reason, fill=(220, 220, 220))

            # Pie de página
            footer_text = "El bot informará a quienes te mencionen."
            draw.text((text_x, height - padding - 15), footer_text, font=font_footer, fill=(180, 180, 180))

            out = BytesIO()
            bg.save(out, format='PNG')
            out.seek(0)
            return out
        except Exception as e:
            print(f"ERROR: Fallo al renderizar la imagen de AFK: {e}")
            return None

    @commands.command(name='dbg_cmds')
    @owner_or_allowed()
    async def dbg_commands(self, ctx: commands.Context):
        """Diagnostics: list registered commands and whether sethelpimg is present."""
        # stamp the list and whether sethelpimg is registered
        all_names = sorted([c.name for c in ctx.bot.commands])
        present = 'sethelpimg' in all_names
        short = ', '.join(all_names[:40]) + (', ...' if len(all_names) > 40 else '')
        await ctx.send(f"Registered commands ({len(all_names)}): {short}\nsethelpimg present: {present}")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # ignore bots and webhooks
        if not message.guild or message.author.bot:
            return

        guild_id = message.guild.id
        author_id = message.author.id

        # Check if the message is the AFK command itself to prevent immediate removal
        ctx = await self.bot.get_context(message)
        if ctx.valid and ctx.command and ctx.command.name == 'afk':
            return # Do not process AFK removal for the command message itself

        # --- Manejo de regreso de AFK ---
        if guild_id in self.afk_users and author_id in self.afk_users[guild_id]:
            afk_data = self.afk_users[guild_id].pop(author_id)
            if not self.afk_users[guild_id]:
                del self.afk_users[guild_id]

            time_afk = datetime.datetime.now(datetime.timezone.utc) - afk_data['time']

            # Restore original nickname
            try:
                original_nick = afk_data.get('original_nick')
                await message.author.edit(nick=original_nick)
            except discord.Forbidden:
                pass # Can't change nick, but still remove AFK status
            
            # Formatear el tiempo de AFK
            s = time_afk.total_seconds()
            days, remainder = divmod(s, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, _ = divmod(remainder, 60)
            
            time_str = ""
            if days > 0: time_str += f"{int(days)}d "
            if hours > 0: time_str += f"{int(hours)}h "
            if minutes > 0: time_str += f"{int(minutes)}m"
            time_str = time_str.strip()

            # Enviar un mensaje de texto de bienvenida
            try:
                welcome_message = f"👋 ¡Bienvenido de vuelta, {message.author.mention}! Tu estado AFK ha sido eliminado."
                if time_str:
                    welcome_message += f" (Estuviste ausente por: **{time_str}**)"
                await message.channel.send(welcome_message, delete_after=15)
            except Exception:
                pass # Silently ignore if message sending fails

        # --- Manejo de menciones a usuarios AFK ---
        if message.mentions:
            for user in message.mentions:
                # Comprobar si el usuario mencionado está AFK y no es el autor del mensaje
                if guild_id in self.afk_users and user.id in self.afk_users[guild_id] and user.id != author_id:
                    afk_info = self.afk_users[guild_id][user.id]
                    afk_time = discord.utils.format_dt(afk_info['time'], style='R')
                    await message.reply(f"**{user.display_name}** está AFK: {afk_info['reason']} ({afk_time})", mention_author=False)
                    await message.reply(f"**{user.display_name}** está AFK: {afk_info['reason']} ({afk_time})", mention_author=False, delete_after=5)

        # avoid triggering on commands
        content = (message.content or '').strip()
        if not content:
            return
        
        # Check if the message starts with any of the bot's prefixes
        prefixes = await self.bot.get_prefix(message)
        if isinstance(prefixes, str): # It might return a single string
            prefixes = [prefixes]
        if any(content.startswith(p) for p in prefixes):
            return # It's a command, so don't process for chat triggers

        # If the message starts with a bot mention and the next word is an action command
        # like 'hug', 'kiss' or 'punch', treat it as a command and do not trigger setchat.
        content_stripped = content.lstrip()
        # check for direct mention invocation, e.g. "@Bot hug @user"
        if content_stripped.startswith(self.bot.user.mention):
            remaining = content_stripped[len(self.bot.user.mention):].strip().lower()
            if remaining.split(' ', 1)[0] in ('hug', 'kiss', 'punch'):
                return
        # also support slash-commands or prefix-less invocations like '/hug' or 'hug' at start
        if content_stripped.startswith(('/',)):
            lw = content_stripped[1:].lower()
            if lw.startswith(('hug', 'kiss', 'punch')):
                return

        guild_id = str(message.guild.id)
        data = load_chat_triggers()
        entries = data.get(guild_id, {})
        if not entries:
            return

        now = datetime.datetime.utcnow().timestamp()
        responded = False

        # first check explicit mentions
        for m in message.mentions:
            key = str(m.id)
            if key in entries:
                # cooldown by (guild, target, channel)
                ck = (guild_id, key, str(message.channel.id))
                last = self._trigger_cooldowns.get(ck, 0)
                if now - last < 30:
                    continue
                self._trigger_cooldowns[ck] = now
                # send the configured message as a plain bot message (not embed)
                try:
                    # Preserve the original text exactly — behave like `!say` (plain message)
                    await message.channel.send(entries[key])
                except Exception:
                    # Fallback: try to send as embed if plain sending fails for some reason
                    try:
                        emb = discord.Embed(description=entries[key], color=discord.Color.green())
                        emb.set_author(name=f'Mensaje para {m}', icon_url=m.display_avatar.url if m.display_avatar else None)
                        await message.channel.send(embed=emb)
                    except Exception:
                        # last-resort: silently ignore
                        pass
                responded = True

        if responded:
            return

        # also check plain text occurrences of the target's name/display_name
        lower = content.lower()
        for key, val in list(entries.items()):
            try:
                uid = int(key)
            except Exception:
                continue
            member = message.guild.get_member(uid)
            if not member:
                continue
            name_matches = False
            if member.name and member.name.lower() in lower:
                name_matches = True
            if member.display_name and member.display_name.lower() in lower:
                name_matches = True
            if name_matches:
                ck = (guild_id, key, str(message.channel.id))
                last = self._trigger_cooldowns.get(ck, 0)
                if now - last < 30:
                    continue
                self._trigger_cooldowns[ck] = now
                try:
                    # Plain text message like `!say`
                    await message.channel.send(val)
                except Exception:
                    # Fallback to embed when plain sending fails
                    try:
                        emb = discord.Embed(description=val, color=discord.Color.green())
                        emb.set_author(name=f'Mensaje para {member}', icon_url=member.display_avatar.url if member.display_avatar else None)
                        await message.channel.send(embed=emb)
                    except Exception:
                        pass
                # don't spam multiple triggers in same message
                break

    @commands.command(name="setembed")
    @commands.has_permissions(manage_guild=True)
    async def set_embed(self, ctx, url: str = None):
        """Set a decorative embed image for this server. Usage: upload an image and reply with `n!setembed` or `n!setembed <url>`"""
        settings = load_embed_settings()
        guild_id = str(ctx.guild.id)

        # prefer attachment if present
        attach_url = None
        if ctx.message.attachments:
            attach_url = ctx.message.attachments[0].url

        chosen = attach_url or url
        if not chosen:
            await ctx.send("Proporciona una URL o sube una imagen adjunta con el comando.")
            return

        # basic validation of url
        if not (chosen.startswith('http://') or chosen.startswith('https://')):
            await ctx.send("La URL debe empezar por http:// o https://")
            return

        settings[guild_id] = chosen
        save_embed_settings(settings)
        embed = discord.Embed(title="Imagen de embed establecida ✅", description="La imagen para los embeds de este servidor ha sido guardada.", color=discord.Color.from_rgb(115, 0, 230))
        embed.set_image(url=chosen)
        await ctx.send(embed=embed)

    @commands.command(name="showembed")
    async def show_embed(self, ctx):
        settings = load_embed_settings()
        chosen = settings.get(str(ctx.guild.id)) or EMBED_IMAGE_URL
        if not chosen:
            await ctx.send("No hay imagen configurada para este servidor.")
            return
        embed = discord.Embed(title="Imagen configurada para embeds", color=discord.Color.from_rgb(115, 0, 230))
        embed.set_image(url=chosen)
        await ctx.send(embed=embed)

    async def cog_unload(self):
        # Close the aiohttp session when the cog is unloaded
        await self.session.close()


async def setup(bot: commands.Bot):
    await bot.add_cog(Misc(bot))
