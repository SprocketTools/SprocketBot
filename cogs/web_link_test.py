import os
import datetime
import asyncio
from discord.ext import commands, tasks
from supabase import create_client, Client
import type_hints

OWNER_ID = 712509599135301673

VALID_IMAGE_CATEGORIES = [
    "Featured", "Anime", "Basic Shapes", "Chalk", "Fictional Insignia", "Flags",
    "Headlights", "Historical Insignia", "Inscriptions", "Labels", "Letters",
    "Miscellaneous", "Memes", "Numbers", "Optics", "Seams", "Sprocket Chan",
    "Symbols", "Textures", "Weathering", "Welding"
]
VALID_PAINT_CATEGORIES = [
    "Featured", "WWI", "WWII", "Cold War", "Modern", "Fictional", "Memes", "Other"
]

class WebSync(commands.Cog):
    def __init__(self, bot: type_hints.SprocketBot):
        self.bot = bot
        self.supabase: Client = create_client(bot.supaurl, bot.supakey)
        self.heartbeat_loop.start()
        self.edit_queue_loop.start()

    def cog_unload(self):
        self.heartbeat_loop.cancel()
        self.edit_queue_loop.cancel()

    @tasks.loop(seconds=60)
    async def heartbeat_loop(self):
        """Updates bot_status in Supabase every minute so the site knows the Pi is online."""
        try:
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            # Run synchronous supabase-py call in a thread so it doesn't block the event loop
            await asyncio.to_thread(
                lambda: self.supabase.table("bot_status").upsert({
                    "id": 1,
                    "last_heartbeat": now,
                    "status": "online"
                }).execute()
            )
        except Exception as e:
            print(f"[WebSync] Heartbeat error: {e}")

    @tasks.loop(seconds=30)
    async def edit_queue_loop(self):
        """Polls decal_edit_queue for pending user edits."""
        try:
            res = await asyncio.to_thread(
                lambda: self.supabase.table("decal_edit_queue")
                .select("*")
                .eq("status", "pending")
                .order("created_at")
                .execute()
            )
            pending = res.data or []
            if not pending:
                return

            any_updated = False

            for item in pending:
                row_id = item["id"]
                strippedname = item["strippedname"].strip().lower()
                action = item["action"]
                new_value = (item.get("new_value") or "").strip()
                requester_id = int(item["requested_by"])

                # 1. Verify the decal exists in local SQL
                rows = await self.bot.sql.databaseFetchdictDynamic(
                    "SELECT * FROM imagecatalog WHERE strippedname = $1",
                    [strippedname]
                )
                if not rows:
                    await self._mark_row(row_id, "error", f"{strippedname} not found in catalog.")
                    continue

                decal = rows[0]

                # 2. Verify ownership (or owner override)
                if int(decal["ownerid"]) != requester_id and requester_id != OWNER_ID:
                    await self._mark_row(row_id, "rejected", "You do not own this decal.")
                    continue

                # 3. Apply the requested edit
                try:
                    if action == "rename":
                        if not new_value or len(new_value) > 32:
                            await self._mark_row(row_id, "error", "Name must be 1–32 characters.")
                            continue
                        await self.bot.sql.databaseExecuteDynamic(
                            "UPDATE imagecatalog SET name = $1 WHERE strippedname = $2",
                            [new_value.lower(), strippedname]
                        )
                        await self._mark_row(row_id, "completed")
                        any_updated = True

                    elif action == "retag":
                        if len(new_value) > 64:
                            await self._mark_row(row_id, "error", "Tags must be under 64 characters.")
                            continue
                        await self.bot.sql.databaseExecuteDynamic(
                            "UPDATE imagecatalog SET tags = $1 WHERE strippedname = $2",
                            [new_value, strippedname]
                        )
                        await self._mark_row(row_id, "completed")
                        any_updated = True

                    elif action == "recategorize":
                        valid_cats = VALID_PAINT_CATEGORIES if decal.get("type") == "paint" else VALID_IMAGE_CATEGORIES
                        if new_value not in valid_cats:
                            await self._mark_row(row_id, "error", f"Invalid category: {new_value}")
                            continue
                        await self.bot.sql.databaseExecuteDynamic(
                            "UPDATE imagecatalog SET category = $1 WHERE strippedname = $2",
                            [new_value, strippedname]
                        )
                        await self._mark_row(row_id, "completed")
                        any_updated = True

                    elif action == "delete":
                        await self.bot.sql.databaseExecuteDynamic(
                            "DELETE FROM imagecatalog WHERE strippedname = $1",
                            [strippedname]
                        )
                        # Remove files on disk if present
                        from cogs.githubTools import GithubDirectory, OSslashLine, imgCatalogFolder, imgDisplayFolder
                        for folder in (imgCatalogFolder, imgDisplayFolder):
                            path = f"{GithubDirectory}{OSslashLine}{folder}{OSslashLine}{strippedname}"
                            if os.path.isfile(path):
                                os.remove(path)
                        await self._mark_row(row_id, "completed")
                        any_updated = True

                    else:
                        await self._mark_row(row_id, "error", f"Unknown action: {action}")

                except Exception as e:
                    await self._mark_row(row_id, "error", str(e))

            if any_updated:
                print("[WebSync] Local imagecatalog updated. Trigger updateHTML/JSON push here.")
                # Once you make ctx optional in githubTools.updateHTML(self, ctx=None):
                # gh_cog = self.bot.get_cog("githubTools")
                # if gh_cog:
                #     await gh_cog.updateHTML(None)

        except Exception as e:
            print(f"[WebSync] Queue loop error: {e}")

    async def _mark_row(self, row_id: int, status: str, error_msg: str = None):
        await asyncio.to_thread(
            lambda: self.supabase.table("decal_edit_queue")
            .update({"status": status, "error_msg": error_msg})
            .eq("id", row_id)
            .execute()
        )

    @heartbeat_loop.before_loop
    @edit_queue_loop.before_loop
    async def before_loops(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(WebSync(bot))