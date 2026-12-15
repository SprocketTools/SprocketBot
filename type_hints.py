# type_hints.py
from discord.ext import commands
from tools.AITools import AITools
from tools.blueprintAnalysisTools import blueprintAnalysisTools
from tools.campaignTools import campaignTools
from tools.errorTools import errorTools
from tools.SQLtools import SQLtools
from tools.UItools import UItools
import discord
from datetime import datetime
from typing import Any

class SprocketBot(commands.Bot):
    ai: AITools
    analyzer: blueprintAnalysisTools
    campaign: campaignTools
    error: errorTools
    sql: SQLtools
    ui: UItools

class CustomTextChannel(discord.TextChannel):
    async def send(
        self,
        content: Any = None,
        *,
        webhook: str | None = None,
        schedule_for: int | float | datetime | None = None,
        skip_formatting: bool = False,
        **kwargs: Any,
    ) -> discord.Message | None: ...