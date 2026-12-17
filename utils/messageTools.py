import json
import discord, aiohttp
from datetime import datetime
from discord.ext import commands

webhook_list = ["[jarvis]", "[sc]", "[sc1]", "[sc2]", "[dyno]", "[mee6]", "[yag]", "[nobody]", "[imp]"]
webhook_data = {
    "jarvis": {"name": "J.A.R.V.I.S.", "avatar": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/b/bf/JARVIS.png/revision/latest?cb=20230923172229"},
    "sc": {"name": "Sprocket Chan", "avatar": "https://cdn.discordapp.com/attachments/1142053423370481747/1487790115345535036/image.png"},
    "sc1": {"name": "Sprocket Chan", "avatar": "https://media.discordapp.net/attachments/788364081345200148/1225711958066729010/Sprocket_chan_Aprilful_2.jpg?ex=6ac0b1b7&is=6abf6037&hm=2a5624d1308a6adc11524dcbf01d10e38428b5d299546205b54893fd0bc1b4b7&=&format=webp&width=1024&height=1024"},
    "sc2": {"name": "Sprocket Chan", "avatar": "https://cdn.discordapp.com/attachments/1119198688884051978/1555539590008541204/Sprocket_Chan_2025_Profile_Avatar.png?backend=b2&ex=6ac0e4a2&is=6abf9322&hm=85910d793f5850190ae189b66076869233c7185f5f9472576b475090770d991f&"},
    "dyno": {"name": "Dyno", "avatar": "https://cdn.discordapp.com/avatars/155149108183695360/48b214485b1c46ff77712bbce443ba3e.png?size=4096"},
    "mee6": {"name": "MEE6", "avatar": "https://cdn.discordapp.com/avatars/159985870458322944/765030df32975c5b23f8dfe86d6ff520.png?size=4096"},
    "yag": {"name": "YAGPDB.xyz", "avatar": "https://cdn.discordapp.com/avatars/204255221017214977/a_f745fbd1c07799ac4ec443e988e2b766.gif?size=4096"},
    "nobody": {"name": "???", "avatar": "https://cdn.discordapp.com/attachments/1092616531353026611/1555540910727761920/image.png?backend=b2&ex=6ac0e5dd&is=6abf945d&hm=fd71cc4e73d0ac6f198d7c39c6309692c66b9f7dc7cba4eb5d899a5bf6736e48&"}
}

_original_send = discord.abc.Messageable.send
LOG_CHANNEL_ID = 1277386106144555070
LOG_WEBHOOK_URL = "https://discord.com/api/webhooks/1582382886571741227/szbBb8BU1NYA0VmQUORQOU6w-W_wUtvI-C7AHImVZoREfu77MI2YN9Oiyls-rTX6yzp3"

async def _log_error(message: str):
    try:
        async with aiohttp.ClientSession() as session:
            webhook = discord.Webhook.from_url(LOG_WEBHOOK_URL, session=session)
            await webhook.send(content=message)
    except Exception as e:
        print(f"Failed to send error log webhook: {e}")

def patch_channel_send(bot):
    async def custom_channel_send(self, content=None, **kwargs):
        if any(k in kwargs for k in ("webhook", "schedule_for", "skip_formatting")):
            return await dispatch_message(bot, self, content=content, **kwargs)
        return await _original_send(self, content=content, **kwargs)

    discord.abc.Messageable.send = custom_channel_send

async def dispatch_message(bot, channel, content=None, ctx=None, **kwargs):
    """Shared sender used by both ctx.send() and the scheduled message loop."""
    try:
        if isinstance(channel, (discord.User, discord.Member)):
            channel = channel.dm_channel or await channel.create_dm()
        # 1. Resolve [imp] immediately so it works even if scheduled for later
        author = kwargs.pop("author", ctx.author if ctx else None)
        if kwargs.get("webhook") in ("[imp]", "imp") and author is not None:
            kwargs.pop("webhook")
            kwargs["webhook_override"] = {
                "name": author.display_name,
                "avatar": author.display_avatar.url,
            }

        # 2. Schedule for later if requested
        schedule_for = kwargs.pop("schedule_for", None)
        if schedule_for is not None:
            send_at = int(schedule_for.timestamp()) if isinstance(schedule_for, datetime) else int(schedule_for)

            embeds = list(kwargs.pop("embeds", []))
            single_embed = kwargs.pop("embed", None)
            if single_embed is not None:
                embeds.append(single_embed)
            if embeds:
                kwargs["embeds_data"] = [e.to_dict() for e in embeds]

            ref = kwargs.pop("reference", None)
            if ref is not None:
                kwargs["reply_to_id"] = ref.message_id

            kwargs.pop("file", None)
            kwargs.pop("files", None)

            await bot.sql.databaseExecuteDynamic(
                """
                INSERT INTO scheduled_messages (channel_id, content, kwargs_json, send_at)
                VALUES ($1, $2, $3, $4)
                """,
                [channel.id, content, json.dumps(kwargs), send_at]
            )
            return None

        skip_formatting = kwargs.pop("skip_formatting", False)
        webhook_key = kwargs.pop("webhook", None)
        webhook_override = kwargs.pop("webhook_override", None)

        # Normalize single file -> files list
        single_file = kwargs.pop("file", None)
        file_list = kwargs.pop("files", None)
        files = list(file_list) if file_list else []
        if single_file is not None:
            files.append(single_file)

        # Rehydrate serialized embeds/references when called from the scheduler
        if "embeds_data" in kwargs:
            kwargs["embeds"] = [discord.Embed.from_dict(e) for e in kwargs.pop("embeds_data")]
        if "reply_to_id" in kwargs:
            kwargs["reference"] = discord.MessageReference(
                message_id=kwargs.pop("reply_to_id"),
                channel_id=channel.id,
                fail_if_not_exists=False
            )

        # Apply text formatting unless skipped
        if not skip_formatting and content is not None and ctx is not None:
            target = ctx or channel
            content = await bot.error.errorfyText(target, content)
            if "[error]" in content.lower():
                content = content.replace("[error]", await bot.error.retrieveError(target))

        # Webhook path
        if isinstance(channel, discord.DMChannel):
            webhook_key = None
            webhook_override = None
        if webhook_key or webhook_override:
            if webhook_override:
                username_out = webhook_override["name"]
                avatar_out = webhook_override["avatar"]
            else:
                ch_name = webhook_key.replace("[", "").replace("]", "")
                username_out = webhook_data[ch_name]["name"]
                avatar_out = webhook_data[ch_name]["avatar"]

            # Normalize single embed -> embeds list for webhook.send()
            embeds = list(kwargs.get("embeds", []))
            if kwargs.get("embed") is not None:
                embeds.append(kwargs["embed"])

            webhook = None
            try:
                webhook = await channel.create_webhook(name=username_out)
                return await webhook.send(
                    content=content,
                    username=username_out,
                    avatar_url=avatar_out,
                    embeds=embeds,
                    files=files,
                    allowed_mentions=kwargs.pop("allowed_mentions", bot.allowed_mentions),
                    wait=True
                )
            except discord.Forbidden:
                print("Failed to send webhook; permissions blocked?")
            except Exception as e:
                print(f"Failed to send webhook: {e}")
            finally:
                if webhook:
                    await webhook.delete()
            return None

        # Standard channel send path
        if files:
            kwargs["files"] = files

            # Preserve hybrid/slash command interactions and ephemeral=True
        if ctx is not None and channel.id == ctx.channel.id:
            return await commands.Context.send(ctx, content=content, **kwargs)

            # Messageable.send() never accepts ephemeral
        kwargs.pop("ephemeral", None)
        return await _original_send(channel, content=content, **kwargs)

    except Exception as e:
        await _log_error(f"Failed to send message: {e}\n\n{ctx or channel}")
        return None


class messageTools(commands.Context):
    async def send(self, content=None, **kwargs):
        target_channel = kwargs.pop("channel", self.channel)
        return await dispatch_message(self.bot, target_channel, content=content, ctx=self, **kwargs)