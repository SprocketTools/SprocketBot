# main.py
from pathlib import Path

import asyncpg, datetime, sys, os
import asyncio
import platform
import tempfile # ADDED

from tools.AITools import AITools, GeminiAITools
# ... (rest of imports are unchanged) ...
from tools.SQLtools import SQLtools
from tools.UItools import UItools
from tools.errorTools import errorTools
from tools.campaignTools import campaignTools
from tools.blueprintAnalysisTools import blueprintAnalysisTools
import discord, configparser, nest_asyncio
from discord.ext import commands
from utils.messageTools import messageTools, patch_channel_send

# ... (config loading is unchanged) ...
nest_asyncio.apply()
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = False
intents.voice_states = True
utc = datetime.timezone.utc
if len(sys.argv) > 1: configName = sys.argv[1]
else: configName = "development" if platform.system() == "Windows" else "official"
if platform.system() == "Windows": config_base_path = "C:\\SprocketBot\\"
else: config_base_path = os.path.join(os.path.expanduser("~"), "")
configurationFilepath = os.path.join(config_base_path, "configuration.ini")
instanceFilepath = os.path.join(config_base_path, "bots", f"{configName}.ini")
baseConfig = configparser.ConfigParser(); baseConfig.read(configurationFilepath)
instanceConfig = configparser.ConfigParser(); instanceConfig.read(instanceFilepath)
botMode = instanceConfig.getboolean(f"botinfo", "master", fallback=False)
discordToken = instanceConfig[f"botinfo"]["Token"]
prefix = instanceConfig[f"botinfo"]["prefix"]
SQLsettings = baseConfig["SECURITY"]
SQLsettings["database"] = instanceConfig[f"botinfo"]["sqldatabase"]
ownerID = int(baseConfig["settings"]["ownerID"])
githubPAT = baseConfig["settings"]["githubpat"]
updateGithub = instanceConfig.getboolean("botinfo", "updateGithub", fallback=False)
safe_mentions = discord.AllowedMentions(
    everyone=False,
    roles=False,
    users=True,         # Allows the bot to ping specific users (e.g., the winner of a contest)
    replied_user=True   # Allows the bot to ping a user when replying to their message
)
cogsList = {}
    # A long list of almost everything.  
cogsList["core"] = ["cogs.textTools", "cogs.adminFunctions", "cogs.errorFunctions", "cogs.antiScamTools", "cogs.channelFunctions", "cogs.onjoinVerifyTools"]
cogsList["ai"] = ["cogs.aiAssistants"]
cogsList["sprockettools"] = ["cogs.githubTools"]
cogsList["moderation"] = ["cogs.serverFunctions"]
cogsList["sprocket"] = ["cogs.SprocketOfficialFunctions","cogs.blueprintFunctions", "cogs.blueprintFunctions2", "cogs.contestFunctions", "cogs.helpFunctions"]
cogsList["campaigns"] = ["cogs.campaignMapsFunctions", "cogs.campaignInfoFunctions", "cogs.campaignTransactionFunctions", "cogs.campaignRegisterFunctions", "cogs.campaignUpdateFunctions", "cogs.campaignFinanceFunctions", "cogs.campaignResearchFunctions", "cogs.campaignFactoryFunctions", "cogs.campaignManageFunctions"]
cogsList["utilities"] = ["cogs.VCfunctions", "cogs.imageFunctions", "cogs.autoResponderFunctions", "cogs.timedMessageTools", "cogs.starboardFunctions", "cogs.roleColorTools"]
cogsList["extras"] = ["cogs.registerFunctions", "cogs.inviteTracker", "cogs.testingFunctions", "cogs.contestAnonFunctions", "cogs.flyoutTools", "cogs.trollFunctions", "cogs.clickupFunctions", "cogs.observatoryFunctions", "cogs.web_link_test"]


class Bot(commands.Bot):
    def __init__(self, ai_wrapper: AITools):
        super().__init__(command_prefix=commands.when_mentioned_or(prefix), help_command=None, intents=intents, case_insensitive=True, allowed_mentions=safe_mentions)
        self.cogslist = cogsList; self.baseConfig = baseConfig; self.ownerid = ownerID; self.configurationFilepath = configurationFilepath
        self.botMode = botMode; self.geminikey = baseConfig['settings']['geminiapis'].split(",")
        self.modules = instanceConfig[f"botinfo"]["modules"]
        self.AI = ai_wrapper; self.sql: SQLtools = None; self.ui: UItools = None
        self.pool: asyncpg.Pool = None; self.campaignTools: campaignTools = None; self.error: errorTools = None; self.analyzer = None; self.operational = True
        self.supaurl = None
        self.supakey = None

    # custom ctx.send and ctx.reply hookin
    async def get_context(self, origin, /, *, cls=None):
        return await super().get_context(origin, cls=cls or messageTools)

    async def setup_hook(self):
        patch_channel_send(self)
        self.pool = await asyncpg.create_pool(**SQLsettings, command_timeout=20, max_inactive_connection_lifetime=60)
        self.sql = SQLtools(self.pool); self.ui = UItools(self); self.campaignTools = campaignTools(self); self.analyzer = blueprintAnalysisTools(self); self.error = errorTools(self); self.modules = instanceConfig[f"botinfo"]["modules"]; self.baseConfig = baseConfig; self.sql.settings = SQLsettings; self.configurationFilepath = configurationFilepath; self.operational = True
        self.supaurl = baseConfig["settings"]["supabase_url"]
        self.supakey = baseConfig["settings"]["supabase_service_key"]
        # if updateGithub: cogsList.append("cogs.githubTools")

        # regular files
        for ext in self.cogslist:
            if ext in instanceConfig[f"botinfo"]["modules"]:
                for item in self.cogslist[ext]: await self.load_extension(item)
        # sideloaded files
        try:
            sideloadPath = os.path.join(config_base_path, "sideload", SQLsettings["database"])
            custom_dir = Path(sideloadPath).resolve()
            if str(custom_dir) not in sys.path:
                sys.path.append(str(custom_dir))

            print(f"Files found in sideloading directory: {os.listdir(sideloadPath)}")
            for file in os.listdir(sideloadPath):
                if not file.endswith(".py") or file.startswith("_"):
                    continue

                module_name = Path(file).stem
                print(f"attempting to load {module_name}")
                await self.load_extension(module_name)
                print(f"{module_name} sideloaded.")
        except Exception as e:
            print(f"Skipping sideloading: {e}")

    async def monitor_shutdown_signal(self):
        # MODIFIED: Use the full path in the temp directory
        signal_file = os.path.join(tempfile.gettempdir(), "shutdown.signal")
        await self.wait_until_ready()
        while not self.is_closed():
            if os.path.exists(signal_file):
                print(f"[{configName}] Shutdown signal file detected. Shutting down gracefully.")
                await self.close()
                break
            await asyncio.sleep(5)

    async def on_ready(self): # ... (unchanged)
        await self.wait_until_ready()
        self.loop.create_task(self.monitor_shutdown_signal())
        channel = self.get_channel(1152377925916688484)
        if channel:
            await channel.send(f"### I am now online!\nID: {self.user.id} on instance: `{configName}`\nModules: {self.modules.replace(',', ', ')}")
        print(f'Logged in as {self.user} (ID: {self.user.id}) on instance: {configName}')
        print('------')

    async def close(self): # ... (unchanged)
        print(f"[{configName}] Closing database connection pool.")
        if self.pool:
            await self.pool.close()
        await super().close()

# ... (Main Execution Block is unchanged) ...
gemini_api_keys = tuple(baseConfig['settings']['geminiapis'].split(","))
gemini_ai_wrapper = GeminiAITools(APIkeys=gemini_api_keys)
bot = Bot(gemini_ai_wrapper)
bot.ishost = botMode
async def main():
    try:
        await bot.start(discordToken)
    except KeyboardInterrupt:
        await bot.close()
if __name__ == "__main__":
    asyncio.run(main())