"""Optional guild-scoped scanner management. Webhook alerts run separately."""
import asyncio
import os
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv

import scanner_settings as settings
from watchlist import WATCHLIST
from instant_scan import scan_now


def can_manage_scanner(interaction, guild_id, role_id):
    member = interaction.user
    return (
        interaction.guild_id == guild_id
        and isinstance(member, discord.Member)
        and (
            interaction.permissions.manage_guild
            or (role_id is not None and any(role.id == role_id for role in member.roles))
        )
    )


def build_bot(guild_id, role_id=None):
    guild = discord.Object(id=guild_id)

    class TradingEchoBot(discord.Client):
        async def setup_hook(self):
            await tree.sync(guild=guild)

    intents = discord.Intents.none()
    # Discord sends the guild role definitions through the Guilds intent.
    intents.guilds = True
    client = TradingEchoBot(intents=intents)
    tree = app_commands.CommandTree(client)
    scans = asyncio.Lock()

    async def authorized(interaction):
        if can_manage_scanner(interaction, guild_id, role_id):
            return True
        await interaction.response.send_message("Scanner management permission required.", ephemeral=True)
        return False

    @tree.command(name="scanner", description="Show, pause or resume the scanner", guild=guild)
    async def scanner(interaction: discord.Interaction, action: str = "status"):
        if not await authorized(interaction):
            return
        if action in ("pause", "resume"):
            settings.set_paused(action == "pause")
        elif action != "status":
            await interaction.response.send_message("Use status, pause or resume.", ephemeral=True)
            return
        state = "paused" if settings.is_paused() else "enabled"
        await interaction.response.send_message(f"Scanner is {state}.", ephemeral=True)

    @tree.command(name="watchlist", description="List, add stocks, set ETF pairs or remove stocks", guild=guild)
    async def watchlist(interaction: discord.Interaction, action: str = "list",
                        symbol: str = "", long: str = "", inverse: str = ""):
        if not await authorized(interaction):
            return
        try:
            if action == "list":
                pairs, _ = settings.effective_watchlist(WATCHLIST)
                rows = [
                    f"{key}  {pair.get('long') or '—'} / {pair.get('inverse') or '—'}" if pair else f"{key}  Stock only"
                    for key, pair in sorted(pairs.items())
                ]
                body = "\n".join(rows) or "Watchlist is empty."
                if len(body) > 1900:
                    from io import BytesIO
                    await interaction.response.send_message(
                        file=discord.File(BytesIO(body.encode()), filename="watchlist.txt"), ephemeral=True)
                    return
            elif action == "add" and not (long or inverse):
                symbol = settings.ticker(symbol)
                pairs, _ = settings.effective_watchlist(WATCHLIST)
                if symbol in pairs:
                    body = "That stock is already on your watchlist."
                else:
                    settings.add_stock(symbol)
                    body = "Stock saved."
            elif action in {"add", "set"} and long and inverse:
                settings.set_pair(symbol, long, inverse)
                body = "Pair saved."
            elif action == "remove":
                settings.set_pair(symbol)
                body = "Symbol removed."
            else:
                body = "Use list, add with a stock ticker, set with all three tickers, or remove with a stock ticker."
        except ValueError as error:
            body = str(error)
        await interaction.response.send_message(body, ephemeral=True)

    @tree.command(name="scan", description="Scan a ticker or the current watchlist now", guild=guild)
    async def scan(interaction: discord.Interaction, symbol: str = ""):
        if not await authorized(interaction):
            return
        try:
            symbols = [settings.ticker(symbol)] if symbol else sorted(settings.effective_watchlist(WATCHLIST)[0])
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        if not symbols or len(symbols) > 30:
            await interaction.response.send_message("Enter a ticker to scan. Watchlist scans support 1–30 stocks.",
                                                    ephemeral=True)
            return
        if scans.locked():
            await interaction.response.send_message("A scan is already running. Try again shortly.", ephemeral=True)
            return
        async with scans:
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                rows = await asyncio.to_thread(scan_now, symbols)
            except Exception as error:
                rows = [f"Scan failed ({type(error).__name__}). Check the bot settings and Webull access."]
        from io import BytesIO
        body = "\n".join(rows)
        if len(body) <= 1900:
            await interaction.followup.send(body, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        else:
            await interaction.followup.send("Scan complete.",
                file=discord.File(BytesIO(body.encode()), filename="trading-echo-scan.txt"), ephemeral=True)

    @tree.command(name="swing", description="Show the latest bullish and bearish daily setups", guild=guild)
    async def swing_watch(interaction: discord.Interaction):
        if await authorized(interaction):
            from swing import latest
            await interaction.response.send_message(latest(), ephemeral=True)

    return client


def main():
    load_dotenv(dotenv_path=Path.cwd() / ".env")
    token, guild = os.getenv("DISCORD_BOT_TOKEN"), os.getenv("DISCORD_GUILD_ID")
    if not token or not guild:
        raise SystemExit("Set DISCORD_BOT_TOKEN and DISCORD_GUILD_ID locally.")
    role = os.getenv("DISCORD_ADMIN_ROLE_ID")
    try:
        build_bot(int(guild), int(role) if role else None).run(token)
    except (ValueError, discord.DiscordException) as error:
        raise SystemExit(f"Discord bot failed: {type(error).__name__}") from None


if __name__ == "__main__":
    main()
