import os
import asyncio
import logging
from dotenv import load_dotenv
import discord 
from discord.ext import commands

load_dotenv()
TOKEN = os.getenv('DISCORD_TOKEN') 
PREFIX = os.getenv('PREFIX', 'n!')
try:
    # Normalize whitespace that might accidentally be included in .env
    PREFIX = PREFIX.strip()
except Exception:
    pass

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

logging.basicConfig(level=logging.INFO)


class MyBot(commands.Bot):
    async def setup_hook(self) -> None:
        # load known cogs asynchronously during setup
        for ext in ("cogs.mod", "cogs.music", "cogs.misc", "cogs.actions", "cogs.reputation"):
            try:
                await self.load_extension(ext)
                print(f"Cog cargado: {ext}")
            except Exception as e:
                print(f"No se pudo cargar {ext}: {e}")


# Accept both the configured prefix and '!' as a safe fallback so users who
# type the common exclamation prefix won't be left without commands if .env
# accidentally sets a different prefix (like the inverted '¡').  Also allow
# mentioning the bot as a prefix.
fallback_prefixes = [p for p in (PREFIX, '!') if p]
bot = MyBot(command_prefix=commands.when_mentioned_or(*fallback_prefixes), intents=intents, help_command=None)


@bot.event
async def on_ready():
    print(f"Bot listo: {bot.user} (ID: {bot.user.id}) — Prefixes: {fallback_prefixes}")


def run_bot():
    """Función para iniciar el bot."""
    if not TOKEN:
        print("ERROR: no se encontró DISCORD_TOKEN en .env. Copia .env.example -> .env y añade tu token.")
        return
    bot.run(TOKEN)

if __name__ == '__main__':
    run_bot()
