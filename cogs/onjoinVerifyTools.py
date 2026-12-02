import random
import discord
from discord.ext import commands, tasks

class VerifyModal(discord.ui.Modal, title="Server Verification"):
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

        self.num1 = random.randint(1, 9)
        self.num2 = random.randint(1, 9)
        self.expected = self.num1 + self.num2

        self.answer_input = discord.ui.TextInput(
            label=f"What is {self.num1} + {self.num2}?",
            placeholder="Enter the number...",
            required=True,
            max_length=3
        )
        self.add_item(self.answer_input)

    async def on_submit(self, interaction: discord.Interaction):
        # Defer immediately so the DB query never times out
        await interaction.response.defer(ephemeral=True)

        user_input = self.answer_input.value.strip()
        if user_input != str(self.expected):
            return await interaction.followup.send(
                "Incorrect answer. Click the Verify button again to try a new question.",
                ephemeral=True
            )

        try:

            guild = interaction.guild
            serverData = (await self.bot.sql.databaseFetchdictDynamic(
                '''SELECT onjoinverify FROM serverconfig WHERE serverid = $1;''',
                [guild.id]
            ))[0]

            if not serverData or serverData['onjoinverify'] == 'disabled':
                return await interaction.followup.send(
                    "Verification is currently disabled on this server.", ephemeral=True
                )

            verify_setting = serverData['onjoinverify']
            if str(verify_setting).isdigit():
                role = guild.get_role(int(verify_setting))
                if not role:
                    return await interaction.followup.send(
                        "The configured verification role no longer exists.", ephemeral=True
                    )

                if role in interaction.user.roles:
                    return await interaction.followup.send(
                        "You are already verified!", ephemeral=True
                    )

                try:
                    await interaction.user.add_roles(role, reason="Passed math verification")
                except discord.Forbidden:
                    return await interaction.followup.send(
                        "I don't have permission to assign that role. Check my role hierarchy.",
                        ephemeral=True
                    )

            # Clear the 1-hour kick timer
            try:
                await self.bot.sql.databaseExecuteDynamic(
                    '''DELETE FROM pending_verifications WHERE serverid = $1 AND userid = $2;''',
                    [guild.id, interaction.user.id]
                )
            except Exception as e:
                print(e)

            await interaction.followup.send("You have been verified!", ephemeral=True)
        except Exception as e:
            print(f"Failed to verify user: {e}")


class VerifyView(discord.ui.View):
    def __init__(self, bot: commands.Bot):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(
        label="Verify",
        style=discord.ButtonStyle.green,
        custom_id="persistent_verify:button"
    )
    async def verify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        # Opens instantly with zero DB delay
        await interaction.response.send_modal(VerifyModal(self.bot))


class VerificationCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(VerifyView(self.bot))
        self.check_expired_verifications.start()

    async def cog_unload(self):
        self.check_expired_verifications.cancel()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return

        try:
            rows = await self.bot.sql.databaseFetchdictDynamic(
                '''SELECT onjoinverify FROM serverconfig WHERE serverid = $1;''',
                [member.guild.id]
            )
            if not rows or rows[0]['onjoinverify'] == 'disabled':
                return

            # Start or reset the timer
            await self.bot.sql.databaseExecuteDynamic(
                '''
                INSERT INTO pending_verifications (serverid, userid, expires_at)
                VALUES ($1, $2, NOW() + INTERVAL '1 hour')
                ON CONFLICT (serverid, userid)
                DO UPDATE SET expires_at = EXCLUDED.expires_at;
                ''',
                [member.guild.id, member.id]
            )
        except Exception as e:
            logChannel = self.bot.get_channel(1152377925916688484)
            if logChannel:
                await logChannel.send(f"on_member_join failed: `{e}`")

    @tasks.loop(minutes=1)
    async def check_expired_verifications(self):
        try:
            expired = await self.bot.sql.databaseFetch('''SELECT serverid, userid FROM pending_verifications WHERE expires_at <= NOW();''')
            if not expired:
                return

            for row in expired:
                # Works whether your SQL wrapper returns dicts or lists/tuples
                server_id = row['serverid'] if isinstance(row, dict) else row[0]
                user_id = row['userid'] if isinstance(row, dict) else row[1]

                guild = self.bot.get_guild(server_id)
                if guild:
                    member = guild.get_member(user_id)
                    if not member:
                        try:
                            member = await guild.fetch_member(user_id)
                        except discord.NotFound:
                            member = None  # User already left

                    if member:
                        if len(member.roles) > 1:
                            pass
                        else:
                            try:
                                await member.kick(reason="Failed to verify within 1 hour.")
                                print(f"[Verify] Kicked {member} ({user_id}) from {guild.name}")
                            except discord.Forbidden:
                                print(f"[Verify] Missing permission/hierarchy to kick {user_id} in {guild.name}")
                            except Exception as e:
                                print(f"[Verify] Failed to kick {user_id}: {e}")

                await self.bot.sql.databaseExecuteDynamic(
                    '''DELETE FROM pending_verifications WHERE serverid = $1 AND userid = $2;''',
                    [server_id, user_id]
                )
        except Exception as e:
            logChannel = self.bot.get_channel(1152377925916688484)
            await logChannel.send(f"Auto-kick loop failed: {e}")

    @check_expired_verifications.before_loop
    async def before_check_expired(self):
        await self.bot.wait_until_ready()
        try:
            await self.bot.sql.databaseExecuteDynamic(
                '''
                UPDATE pending_verifications
                SET expires_at = NOW() + INTERVAL '30 minutes'
                WHERE expires_at < NOW() + INTERVAL '30 minutes';
                ''',
                []
            )
        except Exception as e:
            logChannel = self.bot.get_channel(1152377925916688484)
            if logChannel:
                await logChannel.send(f"Failed to extend pending timers on startup: `{e}`")

    @commands.command()
    @commands.is_owner()
    async def setup_verify_db(self, ctx: commands.Context):
        try:
            await self.bot.sql.databaseExecuteDynamic(
                '''
                CREATE TABLE IF NOT EXISTS pending_verifications (
                    serverid BIGINT NOT NULL,
                    userid BIGINT NOT NULL,
                    expires_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (serverid, userid)
                );
                ''',
                []
            )
            await ctx.send("Verification database table is ready.")
        except Exception as e:
            await ctx.send(f"Failed to set up database table: `{e}`")

    @commands.command()
    @commands.has_permissions(kick_members=True)
    async def createVerifyPanel(self, ctx: commands.Context):
        embed = discord.Embed(
            title=f"Server Verification: {ctx.guild.name}",
            description=f"Click the button below within 1 hour to verify and gain access to {ctx.guild.name}!",
            color=discord.Color.green()
        )
        embed.set_thumbnail(url=ctx.guild.icon.url)
        await ctx.send(embed=embed, view=VerifyView(self.bot))


async def setup(bot: commands.Bot):
    await bot.add_cog(VerificationCog(bot))