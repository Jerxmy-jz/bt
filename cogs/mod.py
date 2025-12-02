import re
import os
import datetime
import discord
from discord.ext import commands
import asyncio
import json
from pathlib import Path
from typing import Optional


class Moderation(commands.Cog):
    """Comandos de moderación: ban, kick, mute, unmute, avatar, banner."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._warns_file = Path('data') / 'warns.json'
        # CSV/Excel style histories (CSV used for portability)
        self._warns_csv = Path('data') / 'warns_history.csv'
        self._bans_csv = Path('data') / 'bans_history.csv'
        # ensure file exists
        self._ensure_warns_file()
        self._ensure_history_files()
        # reschedule any pending warn expirations on startup
        try:
            # schedule the rescheduler as a background task
            asyncio.create_task(self._reschedule_expirations())
        except Exception:
            pass

    async def ensure_muted_role(self, guild: discord.Guild):
        role = discord.utils.get(guild.roles, name="Muted")
        if role is None:
            perms = discord.Permissions(send_messages=False, speak=False)
            role = await guild.create_role(name="Muted", permissions=perms, reason="Rol creado por bot para mutear")
            # apply channel overrides
            for ch in guild.channels:
                try:
                    if isinstance(ch, discord.TextChannel):
                        await ch.set_permissions(role, send_messages=False, add_reactions=False)
                    elif isinstance(ch, discord.VoiceChannel):
                        await ch.set_permissions(role, speak=False, connect=True)
                except Exception:
                    pass
        return role

    async def send_mod_log(self, guild: discord.Guild, action: str, target: discord.abc.Snowflake, moderator: discord.abc.Snowflake, *, reason: Optional[str] = None, duration: Optional[str] = None):
        """Send a moderation log embed to configured channel or to a channel named 'mod-logs' in the guild."""
        channel = None
        env_id = os.getenv('MOD_LOG_CHANNEL_ID')
        if env_id:
            try:
                cid = int(env_id)
                channel = self.bot.get_channel(cid)
            except Exception:
                channel = None

        if channel is None:
            # try to find a channel in the guild called mod-logs or logs
            for ch in guild.text_channels:
                if ch.name in ('mod-logs', 'mod_logs', 'logs'):
                    channel = ch
                    break

        if channel is None:
            return

        # Use purple chrome-like color for logs, keep serious actions in red
        if action.lower() in ('ban', 'kick'):
            color = discord.Color.dark_red()
        else:
            color = discord.Color.from_rgb(115, 0, 230)

        # Build the moderation log embed
        embed = discord.Embed(title=f"🔔 Acción de moderación: {action}", color=color, timestamp=datetime.datetime.utcnow())
        try:
            embed.set_author(name=self.bot.user.name, icon_url=self.bot.user.display_avatar.url)
        except Exception:
            pass
        # decorative image thumb for logs if provided
        EMBED_IMAGE_URL = os.getenv('EMBED_IMAGE_URL')
        if EMBED_IMAGE_URL:
            try:
                embed.set_thumbnail(url=EMBED_IMAGE_URL)
            except Exception:
                pass

        embed.add_field(name="👤 Usuario", value=f"{target} (ID: {getattr(target, 'id', str(target))})", inline=False)
        embed.add_field(name="🛡️ Moderador", value=f"{moderator} (ID: {getattr(moderator, 'id', str(moderator))})", inline=False)
        if reason:
            embed.add_field(name="📌 Motivo", value=reason, inline=False)
        if duration:
            embed.add_field(name="⏱️ Duración", value=str(duration), inline=False)

        try:
            await channel.send(embed=embed)
        except Exception:
            pass

    def _ensure_warns_file(self) -> None:
        self._warns_file.parent.mkdir(parents=True, exist_ok=True)
        if not self._warns_file.exists():
            self._warns_file.write_text(json.dumps({}))

    def _ensure_history_files(self) -> None:
        """Ensure CSV history files exist with headers."""
        p = self._warns_csv
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            try:
                with open(p, 'w', encoding='utf-8', newline='') as fh:
                    fh.write('guild_id,warn_id,user_id,moderator_id,reason,duration,duration_seconds,timestamp,expires_at\n')
            except Exception:
                pass

        pb = self._bans_csv
        if not pb.exists():
            try:
                with open(pb, 'w', encoding='utf-8', newline='') as fh:
                    fh.write('guild_id,user_id,moderator_id,reason,timestamp\n')
            except Exception:
                pass

    def _load_warns(self) -> dict:
        self._ensure_warns_file()
        try:
            with open(self._warns_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_warns(self, data: dict) -> None:
        self._ensure_warns_file()
        with open(self._warns_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def _add_warn(self, guild_id: int, user_id: int, moderator_id: int, reason: Optional[str], duration: Optional[str] = None, duration_seconds: int = 0) -> int:
        data = self._load_warns()
        g = str(guild_id)
        entry = data.get(g, [])
        next_id = 1
        if entry:
            # next id is max existing id + 1
            try:
                next_id = max(w.get('id', 0) for w in entry) + 1
            except Exception:
                next_id = len(entry) + 1

        warn = {
            'id': next_id,
            'user_id': user_id,
            'moderator_id': moderator_id,
            'reason': reason or 'Sin motivo especificado',
            'duration': duration,
            'duration_seconds': int(duration_seconds) if duration_seconds else 0,
            'timestamp': datetime.datetime.utcnow().isoformat(),
        }

        # if we have a duration, compute expiry timestamp
        if duration_seconds and duration_seconds > 0:
            try:
                expires = (datetime.datetime.utcnow() + datetime.timedelta(seconds=int(duration_seconds))).isoformat()
                warn['expires_at'] = expires
            except Exception:
                warn['expires_at'] = None
        entry.append(warn)
        data[g] = entry
        self._save_warns(data)
        # append to CSV history (best-effort)
        try:
            import csv
            with open(self._warns_csv, 'a', encoding='utf-8', newline='') as fh:
                writer = csv.writer(fh)
                writer.writerow([
                    str(guild_id),
                    str(next_id),
                    str(user_id),
                    str(moderator_id),
                    reason or '',
                    duration or '',
                    str(int(duration_seconds) if duration_seconds else 0),
                    warn.get('timestamp') or '',
                    warn.get('expires_at') or ''
                ])
        except Exception:
            # ignore CSV write failures — do not disrupt the warn flow
            pass
        return next_id

    async def _schedule_warn_expiry(self, guild_id: int, warn_id: int, user_id: int, delay_seconds: int):
        """Background task: wait delay_seconds and remove the warn if still present."""
        try:
            await asyncio.sleep(int(delay_seconds))
        except Exception:
            return

        try:
            # attempt to delete the warn
            deleted = self._delete_warn(guild_id, user_id, warn_id)
            if deleted:
                # log the expiration in mod logs
                guild = self.bot.get_guild(int(guild_id))
                if guild:
                    try:
                        user_obj = await self.bot.fetch_user(user_id)
                    except Exception:
                        user_obj = user_id
                    # report expiration in mod log (no public spam)
                    self.bot.loop.create_task(self.send_mod_log(guild, 'WarnExpired', user_obj, 'system', reason=f'Advertencia ID {warn_id} expiró automáticamente'))
        except Exception:
            pass

    async def _reschedule_expirations(self):
        """On startup, schedule expiry tasks for all warns with remaining time."""
        try:
            data = self._load_warns()
        except Exception:
            return

        now = datetime.datetime.utcnow()
        for guild_key, warns in data.items():
            for w in warns:
                ds = w.get('duration_seconds') or 0
                if not ds:
                    continue
                expires_iso = w.get('expires_at')
                if not expires_iso:
                    continue
                try:
                    expires_dt = datetime.datetime.fromisoformat(expires_iso)
                    remaining = (expires_dt - now).total_seconds()
                    if remaining <= 0:
                        # expired already, delete now
                        try:
                            self._delete_warn(int(guild_key), w.get('user_id'), w.get('id'))
                        except Exception:
                            pass
                    else:
                        # schedule expiry
                        try:
                            asyncio.create_task(self._schedule_warn_expiry(int(guild_key), w.get('id'), w.get('user_id'), int(remaining)))
                        except Exception:
                            pass
                except Exception:
                    continue

    def _get_warns_for(self, guild_id: int, user_id: int) -> list:
        data = self._load_warns()
        entry = data.get(str(guild_id), [])
        return [w for w in entry if w.get('user_id') == user_id]

    def _format_timestamp(self, iso_str: str) -> str:
        """Turn an ISO timestamp into a human-readable UTC string."""
        try:
            dt = datetime.datetime.fromisoformat(iso_str)
            return dt.strftime('%Y-%m-%d %H:%M:%S UTC')
        except Exception:
            return iso_str

    def _delete_warn(self, guild_id: int, user_id: int, warn_id: int) -> bool:
        data = self._load_warns()
        g = str(guild_id)
        changed = False
        if g not in data:
            return False
        entry = data[g]
        new_entry = [w for w in entry if not (w.get('user_id') == user_id and w.get('id') == warn_id)]
        if len(new_entry) != len(entry):
            data[g] = new_entry
            self._save_warns(data)
            changed = True
        return changed

    @commands.command(name="ban")
    @commands.has_permissions(ban_members=True)
    async def ban(self, ctx, member: discord.Member, *, reason: str = None):
        try:
            await member.ban(reason=reason)
            await ctx.send(f"{member} ha sido baneado. Motivo: {reason}")
            await self.send_mod_log(ctx.guild, 'Ban', member, ctx.author, reason=reason)
            # record in CSV ban history (best-effort)
            try:
                import csv
                with open(self._bans_csv, 'a', encoding='utf-8', newline='') as fh:
                    writer = csv.writer(fh)
                    writer.writerow([str(ctx.guild.id), str(member.id), str(ctx.author.id), reason or '', datetime.datetime.utcnow().isoformat()])
            except Exception:
                pass
        except discord.Forbidden:
            await ctx.send("No tengo permisos para banear a ese usuario.")
        except Exception as e:
            await ctx.send(f"Error al banear: {e}")

    @commands.command(name="kick")
    @commands.has_permissions(kick_members=True)
    async def kick(self, ctx, member: discord.Member, *, reason: str = None):
        try:
            await member.kick(reason=reason)
            await ctx.send(f"{member} expulsado. Motivo: {reason}")
            await self.send_mod_log(ctx.guild, 'Kick', member, ctx.author, reason=reason)
        except discord.Forbidden:
            await ctx.send("No tengo permisos para expulsar a ese usuario.")
        except Exception as e:
            await ctx.send(f"Error al expulsar: {e}")

    def parse_duration(self, s: Optional[str]) -> int:
        """Parses duration strings using the following units:

        - s = seconds (e.g. 10s)
        - d = days (e.g. 3d)
        - m = months (approx 30 days, e.g. 1m)

        Returns the duration in seconds (int). If the value is invalid or absent, returns 0.
        """
        if not s:
            return 0
        if isinstance(s, int):
            return int(s)
        s = str(s).strip().lower()
        m = re.match(r"^(\d+)(s|d|m)?$", s)
        if not m:
            return 0
        val = int(m.group(1))
        unit = m.group(2)
        # default / seconds
        if unit is None or unit == 's':
            return val
        if unit == 'd':
            return val * 86400
        if unit == 'm':
            # interpret months as 30 days
            return val * 30 * 86400
        return 0

    @commands.command(name="mute")
    @commands.has_permissions(manage_roles=True)
    async def mute(self, ctx, member: discord.Member, duration: Optional[str] = None):
        role = await self.ensure_muted_role(ctx.guild)
        try:
            await member.add_roles(role, reason=f"Muted por {ctx.author}")
            dur_seconds = self.parse_duration(duration)
            if dur_seconds > 0:
                await ctx.send(f"{member} silenciado por {duration}.")
                await self.send_mod_log(ctx.guild, 'Mute', member, ctx.author, reason=None, duration=duration)
                await asyncio.sleep(dur_seconds)
                await member.remove_roles(role)
                await ctx.send(f"{member} desmuteado automáticamente.")
                await self.send_mod_log(ctx.guild, 'Unmute', member, ctx.author, reason='Auto unmute', duration=None)
            else:
                await ctx.send(f"{member} silenciado indefinidamente.")
                await self.send_mod_log(ctx.guild, 'Mute', member, ctx.author, reason=None, duration='indefinido')
        except discord.Forbidden:
            await ctx.send("No tengo permisos para asignar roles/mutar a ese usuario.")
        except Exception as e:
            await ctx.send(f"Error al mutear: {e}")

    @commands.command(name="unmute")
    @commands.has_permissions(manage_roles=True)
    async def unmute(self, ctx, member: discord.Member):
        role = discord.utils.get(ctx.guild.roles, name="Muted")
        if role:
            await member.remove_roles(role)
        await ctx.send(f"{member} desmuteado.")
        await self.send_mod_log(ctx.guild, 'Unmute', member, ctx.author, reason=None)

    @commands.command(name='clear', aliases=['limpiar'])
    @commands.has_permissions(manage_messages=True)
    async def clear(self, ctx, amount: int):
        """Limpia una cantidad específica de mensajes del canal."""
        if amount <= 0:
            await ctx.send("La cantidad debe ser un número positivo.", delete_after=5)
            return
        
        # Se suma 1 para borrar también el comando !clear
        deleted = await ctx.channel.purge(limit=amount + 1)
        await ctx.send(f'Se han borrado {len(deleted) - 1} mensajes.', delete_after=5)

    @clear.error
    async def clear_error(self, ctx, error):
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send('Uso: `n!clear <cantidad>` — ej: `n!clear 5`')
        elif isinstance(error, commands.BadArgument):
            await ctx.send('La cantidad debe ser un número.')
        else:
            await ctx.send(f'Error al intentar limpiar mensajes: {error}') 

    # ---------------------- Warn commands ----------------------
    @commands.command(name='warn')
    @commands.has_permissions(manage_messages=True)
    async def warn(self, ctx, member: discord.Member, duration: Optional[str] = None, *, reason: Optional[str] = None):
        """Issue a warning to a guild member, DM them and log it persistently."""
        try:
            # Determine whether the second argument is a duration token
            dur_seconds = 0
            dur_str = None
            # if a duration token was provided and looks like a valid duration, use it
            if duration:
                parsed = self.parse_duration(duration)
                if parsed > 0:
                    dur_seconds = parsed
                    dur_str = duration
                else:
                    # not a duration token, treat it as part of the reason
                    if reason:
                        reason = f"{duration} {reason}"
                    else:
                        reason = duration

            warn_id = self._add_warn(ctx.guild.id, member.id, ctx.author.id, reason, duration=dur_str, duration_seconds=dur_seconds)
            # fetch the warn we just created so we can show its stored timestamp
            created_warn = None
            try:
                warns_for = self._get_warns_for(ctx.guild.id, member.id)
                for w in warns_for:
                    if w.get('id') == warn_id:
                        created_warn = w
                        break
            except Exception:
                created_warn = None

            # DM the warned user
            dm_sent = True
            try:
                emb = discord.Embed(title=f"Has sido advertido en {ctx.guild.name}", color=discord.Color.red(), timestamp=datetime.datetime.utcnow())
                emb.add_field(name='ID', value=str(warn_id), inline=True)
                emb.add_field(name='Moderador', value=str(ctx.author), inline=True)
                # prefer the stored warn timestamp when available
                ts = created_warn.get('timestamp') if created_warn else datetime.datetime.utcnow().isoformat()
                emb.add_field(name='Fecha', value=self._format_timestamp(ts), inline=False)
                if created_warn and created_warn.get('duration'):
                    emb.add_field(name='Duración', value=created_warn.get('duration'), inline=False)
                emb.add_field(name='Motivo', value=reason or 'Sin motivo especificado', inline=False)
                await member.send(embed=emb)
            except Exception:
                dm_sent = False

            # Confirm to channel with a concise embed (and still log)
            channel_emb = discord.Embed(title='🔔 Advertencia emitida', color=discord.Color.orange(), timestamp=datetime.datetime.utcnow())
            channel_emb.add_field(name='Usuario', value=f'{member} (ID: {member.id})', inline=False)
            channel_emb.add_field(name='ID', value=str(warn_id), inline=True)
            # show the timestamp of the stored warn if we found it
            try:
                ts = created_warn.get('timestamp') if created_warn else datetime.datetime.utcnow().isoformat()
                channel_emb.add_field(name='Fecha', value=self._format_timestamp(ts), inline=True)
                if created_warn and created_warn.get('duration'):
                    channel_emb.add_field(name='Duración', value=created_warn.get('duration'), inline=True)
            except Exception:
                pass
            channel_emb.add_field(name='Moderador', value=f'{ctx.author} (ID: {ctx.author.id})', inline=True)
            channel_emb.add_field(name='Motivo', value=reason or 'Sin motivo especificado', inline=False)
            try:
                channel_emb.set_thumbnail(url=member.display_avatar.url)
            except Exception:
                pass
            # Send a single, clear embed in-channel showing the warning details.
            # Keep private DM for the warned user and logging to mod-logs for state changes.
            try:
                await ctx.send(embed=channel_emb)
            except Exception:
                # fallback to plain confirmation if embedding fails for any reason
                await ctx.send(f'Advertencia registrada (ID: {warn_id}).')
            await self.send_mod_log(ctx.guild, 'Warn', member, ctx.author, reason=reason, duration=created_warn.get('duration') if created_warn else None)
            # If this warn has an expiration, schedule a background task to remove it
            try:
                if dur_seconds and int(dur_seconds) > 0:
                    # schedule the expiry watcher
                    asyncio.create_task(self._schedule_warn_expiry(ctx.guild.id, warn_id, member.id, int(dur_seconds)))
            except Exception:
                # best-effort scheduling; failures shouldn't break the command
                pass
        except Exception as e:
            await ctx.send(f'Error al crear advertencia: {e}')

    @commands.command(name='warns')
    @commands.has_permissions(manage_messages=True)
    async def warns(self, ctx, member: discord.Member):
        """Send the target member their warning history via DM and show a brief summary here."""
        try:
            # Prefer authoritative CSV history if present; otherwise use JSON store
            warns = []
            try:
                import csv
                if self._warns_csv.exists():
                    with open(self._warns_csv, 'r', encoding='utf-8', newline='') as fh:
                        reader = csv.DictReader(fh)
                        for row in reader:
                            try:
                                if str(row.get('guild_id', '')) != str(ctx.guild.id):
                                    continue
                                if str(row.get('user_id', '')) != str(member.id):
                                    continue
                                w = {
                                    'id': int(row.get('warn_id') or 0),
                                    'user_id': int(row.get('user_id') or 0),
                                    'moderator_id': int(row.get('moderator_id') or 0),
                                    'reason': row.get('reason') or '',
                                    'duration': row.get('duration') or None,
                                    'duration_seconds': int(row.get('duration_seconds') or 0),
                                    'timestamp': row.get('timestamp') or '',
                                    'expires_at': row.get('expires_at') or None
                                }
                                warns.append(w)
                            except Exception:
                                continue
            except Exception:
                warns = []

            # fall back to json storage if no CSV rows exist
            if not warns:
                warns = self._get_warns_for(ctx.guild.id, member.id)
            if not warns:
                await ctx.send(f'{member.mention} no tiene advertencias registradas.')
                return

            # Build an embed and post the warning history in the current channel
            emb = discord.Embed(title=f'Historial de advertencias de {member}', color=discord.Color.orange(), timestamp=datetime.datetime.utcnow())
            # top info about the user
            try:
                emb.add_field(name='Usuario', value=f'{member} (ID: {member.id})', inline=False)
            except Exception:
                emb.add_field(name='Usuario', value=str(member), inline=False)

            # sort by id then timestamp
            try:
                warns = sorted(warns, key=lambda x: (int(x.get('id') or 0), str(x.get('timestamp') or '')))
            except Exception:
                pass

            for w in warns[:25]:
                rid = w.get('id')
                ts = w.get('timestamp')
                reason = w.get('reason')
                mod = w.get('moderator_id')
                try:
                    mod_user = await self.bot.fetch_user(mod)
                    mod_str = f'{mod_user} (ID: {mod})'
                except Exception:
                    mod_str = str(mod)
                name = f'ID {rid} — {self._format_timestamp(ts)}'
                value = f'Motivo: {reason}\nModerador: {mod_str}'
                if w.get('duration'):
                    value += f"\nDuración: {w.get('duration')}"
                emb.add_field(name=name, value=value, inline=False)

            if len(warns) > 25:
                emb.add_field(name='Nota', value=f'Total advertencias: {len(warns)} — muestra las primeras 25.', inline=False)

            await ctx.send(embed=emb)
            # Don't create a moderation log entry when merely viewing the warn history.
            # The mod log should track actions that change state (warn/delwarn/ban/kick),
            # so we intentionally avoid logging simple history display.
        except Exception as e:
            await ctx.send(f'Error al obtener advertencias: {e}')

    # ---------------------- Usage hints for commands ----------------------
    @warn.error
    async def warn_error(self, ctx, error):
        from discord.ext.commands import MissingRequiredArgument, BadArgument, CommandInvokeError
        if isinstance(error, MissingRequiredArgument):
            await ctx.send('Uso: `n!warn @usuario [duración] [motivo]` — ej: `n!warn @user 1d comportamiento inapropiado`. Duración opcional (s/d/m).')
        elif isinstance(error, BadArgument):
            await ctx.send('No pude encontrar ese usuario. Uso: `n!warn @usuario [motivo]`')
        else:
            # fallback for other errors
            await ctx.send(f'Error al usar `n!warn`: {error}')

    @warns.error
    async def warns_error(self, ctx, error):
        from discord.ext.commands import MissingRequiredArgument, BadArgument
        if isinstance(error, MissingRequiredArgument):
            await ctx.send('Uso: `n!warns @usuario` — especifica el usuario para ver su historial de advertencias.')
        elif isinstance(error, BadArgument):
            await ctx.send('No pude encontrar ese usuario. Uso: `n!warns @usuario`')
        else:
            await ctx.send(f'Error al usar `n!warns`: {error}')

    # NOTE: delwarn.error handler is declared after the delwarn command definition below

    @commands.command(name='delwarn')
    @commands.has_permissions(manage_messages=True)
    async def delwarn(self, ctx, member: discord.Member, warn_id: str):
        """Delete a specific warning by ID for a member, or 'all' to remove all warnings for that member.

        Usage: n!delwarn @member 3   -> removes warning ID 3
               n!delwarn @member all -> removes all warnings for the member
        """
        try:
            if warn_id.lower() == 'all':
                data = self._load_warns()
                guild_key = str(ctx.guild.id)
                original = len(data.get(guild_key, []))
                new_list = [w for w in data.get(guild_key, []) if w.get('user_id') != member.id]
                data[guild_key] = new_list
                self._save_warns(data)
                removed = original - len(new_list)
                await ctx.send(f'Removidas {removed} advertencias de {member.mention}.')
                await self.send_mod_log(ctx.guild, 'DelWarnAll', member, ctx.author, reason=f'Removidas {removed} advertencias')
                return

            # numeric id
            try:
                wid = int(warn_id)
            except ValueError:
                await ctx.send('ID inválida. Debe ser un número o "all".')
                return

            # Look up the specific warn BEFORE deleting it so we can show its details
            data = self._load_warns()
            guild_key = str(ctx.guild.id)
            found = None
            for w in data.get(guild_key, []):
                if w.get('user_id') == member.id and w.get('id') == wid:
                    found = w
                    break

            if not found:
                await ctx.send(f'No encontré la advertencia ID {wid} para {member.mention}.')
                return

            # delete the warn now
            ok = self._delete_warn(ctx.guild.id, member.id, wid)
            if ok:
                # prepare details of the deleted warn for confirmation
                ts = found.get('timestamp')
                reason = found.get('reason')
                mod_id = found.get('moderator_id')
                try:
                    mod_user = await self.bot.fetch_user(mod_id)
                    mod_str = f'{mod_user} (ID: {mod_id})'
                except Exception:
                    mod_str = str(mod_id)

                emb = discord.Embed(title='✅ Advertencia eliminada', color=discord.Color.green(), timestamp=datetime.datetime.utcnow())
                emb.add_field(name='Usuario', value=f'{member} (ID: {member.id})', inline=False)
                emb.add_field(name='ID borrada', value=str(wid), inline=True)
                emb.add_field(name='Fecha original', value=self._format_timestamp(ts), inline=True)
                emb.add_field(name='Motivo', value=reason or 'Sin motivo especificado', inline=False)
                if found.get('duration'):
                    emb.add_field(name='Duración original', value=found.get('duration'), inline=False)
                emb.add_field(name='Moderador original', value=mod_str, inline=False)
                await ctx.send(embed=emb)
                await self.send_mod_log(ctx.guild, 'DelWarn', member, ctx.author, reason=f'Borrada advertencia ID {wid}')
            else:
                await ctx.send(f'No encontré la advertencia ID {wid} para {member.mention}.')
        except Exception as e:
            await ctx.send(f'Error al eliminar advertencia: {e}')

    @delwarn.error
    async def delwarn_error(self, ctx, error):
        from discord.ext.commands import MissingRequiredArgument, BadArgument
        if isinstance(error, MissingRequiredArgument):
            await ctx.send('Uso: `n!delwarn @usuario <id|all>` — indica el ID de advertencia o `all` para todas.')
        elif isinstance(error, BadArgument):
            await ctx.send('Argumentos inválidos. Uso: `n!delwarn @usuario <id|all>`')
        else:
            await ctx.send(f'Error al usar `n!delwarn`: {error}')

    @commands.command(name="avatar")
    async def avatar(self, ctx, member: discord.Member = None):
        member = member or ctx.author
        embed = discord.Embed(title=f"Avatar de {member}")
        embed.set_image(url=member.display_avatar.url)
        await ctx.send(embed=embed)

    @commands.command(name="banner")
    async def banner(self, ctx, user: discord.User = None):
        user = user or ctx.author
        # banner is not cached for members; fetch user
        try:
            u = await self.bot.fetch_user(user.id)
            if u.banner:
                embed = discord.Embed(title=f"Banner de {u}")
                embed.set_image(url=u.banner.url)
                await ctx.send(embed=embed)
            else:
                await ctx.send("Ese usuario no tiene banner.")
        except discord.NotFound:
            await ctx.send("Usuario no encontrado.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))
