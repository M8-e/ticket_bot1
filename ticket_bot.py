# Simple Discord Ticket Bot
# Requirements: discord.py (install with: pip install discord.py)
# Replace 'YOUR_BOT_TOKEN' with your bot's token

import discord
from discord.ext import commands
from discord.utils import get
from discord import ui, ButtonStyle
import os
from datetime import datetime
import asyncio
import json

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.messages = True
intents.message_content = True

bot = commands.Bot(command_prefix='#', intents=intents)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user}')

MAX_OPEN_TICKETS_PER_USER = 1

def user_open_ticket_count(guild, user):
    count = 0
    for channel in guild.text_channels:
        if channel.category and "ticket" in channel.name.lower():
            for target, perms in channel.overwrites.items():
                if isinstance(target, discord.Member) and target.id == user.id and perms.read_messages:
                    count += 1
    return count

class TicketTypeSelect(ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(self.TicketTypeDropdown())

    class TicketTypeDropdown(ui.Select):
        def __init__(self):
            options = [
                discord.SelectOption(label="Support", description="Get support from staff", value="support"),
                discord.SelectOption(label="HWID Reset", description="Request a HWID reset", value="hwid-reset"),
                discord.SelectOption(label="Purchase", description="purchase a product", value="purchase"),
                discord.SelectOption(label="Media", description="apply for media", value="media"),
            ]
            super().__init__(placeholder="Choose your ticket type...", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            # Ticket limit check
            if user_open_ticket_count(interaction.guild, interaction.user) >= MAX_OPEN_TICKETS_PER_USER:
                await interaction.response.send_message(f"You already have the maximum number of open tickets ({MAX_OPEN_TICKETS_PER_USER}). Please close your existing ticket before opening a new one.", ephemeral=True)
                return
            guild = interaction.guild
            author = interaction.user
            ticket_type = self.values[0]
            channel_name = f"{ticket_type}-ticket-{author.name}"
            # Only the ticket creator and specific roles have access
            allowed_role_ids = [1438169622204645501, 1438169622204645501]
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(read_messages=False),
                author: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            }
            for role_id in allowed_role_ids:
                role = get(guild.roles, id=role_id)
                if role:
                    overwrites[role] = discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True)
            # Map ticket types to category IDs
            category_ids = {
                "support": 1438169784213831691,
                "hwid-reset": 1438179752220426240,
                "purchase": 1438182132400001227,
                "media": 1438182084765028432,
            }
            category_id = category_ids.get(ticket_type)
            category = get(guild.categories, id=category_id)
            if not category:
                await interaction.response.send_message("Category not found. Please contact an admin.", ephemeral=True)
                return
            actions_view = TicketActions()
            modal = TicketReasonModal(ticket_type, author, overwrites, category, actions_view, interaction)
            await interaction.response.send_modal(modal)

class TicketActions(ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.claimed_by = None

    @ui.button(label="Claim", style=ButtonStyle.success, custom_id="claim_ticket")
    async def claim(self, interaction: discord.Interaction, button: ui.Button):
        if self.claimed_by:
            await interaction.response.send_message(f"This ticket is already claimed by {self.claimed_by.mention}.", ephemeral=True)
            return
        self.claimed_by = interaction.user
        channel = interaction.channel
        new_name = f"{channel.name}-claimed-by-{self.claimed_by.name}"
        if len(new_name) > 100:
            new_name = new_name[:100]
        await channel.edit(name=new_name)
        await channel.send(f"🏷️ This ticket has been claimed by {self.claimed_by.mention}.")
        await interaction.response.send_message(f"You have claimed this ticket.", ephemeral=True)
        self.children[0].disabled = True  # Disable Claim
        self.children[1].disabled = False # Enable Unclaim
        await interaction.message.edit(view=self)

    @ui.button(label="Unclaim", style=ButtonStyle.secondary, custom_id="unclaim_ticket", disabled=True)
    async def unclaim(self, interaction: discord.Interaction, button: ui.Button):
        if not self.claimed_by or self.claimed_by != interaction.user:
            await interaction.response.send_message("Only the staff member who claimed this ticket can unclaim it.", ephemeral=True)
            return
        channel = interaction.channel
        # Remove '-claimed-by-...' from channel name
        base_name = channel.name.split('-claimed-by-')[0]
        await channel.edit(name=base_name)
        await channel.send(f"❌ This ticket is no longer claimed.")
        await interaction.response.send_message(f"You have unclaimed this ticket.", ephemeral=True)
        self.claimed_by = None
        self.children[0].disabled = False # Enable Claim
        self.children[1].disabled = True  # Disable Unclaim
        await interaction.message.edit(view=self)

    @ui.button(label="Close", style=ButtonStyle.danger, custom_id="close_ticket")
    async def close(self, interaction: discord.Interaction, button: ui.Button):
        channel = interaction.channel
        # Only staff or ticket creator can close
        ticket_creator = None
        for target, perms in channel.overwrites.items():
            if isinstance(target, discord.Member) and perms.send_messages and not target.bot:
                ticket_creator = target
                break
        if not (interaction.user.guild_permissions.administrator or (ticket_creator and ticket_creator.id == interaction.user.id)):
            await interaction.response.send_message("Only staff or the ticket creator can close this ticket.", ephemeral=True)
            return
        messages = [message async for message in channel.history(limit=None, oldest_first=True)]
        # Gather info for the closing embed
        opened_at = messages[0].created_at if messages else channel.created_at
        closed_at = datetime.now()
        creator = ticket_creator.mention if ticket_creator else 'Unknown'
        closer = interaction.user.mention
        message_count = len(messages)
        info_embed = discord.Embed(
            title="Ticket Closed",
            color=0x36fff8
        )
        info_embed.add_field(name="Opened", value=opened_at.strftime('%Y-%m-%d %H:%M:%S UTC'), inline=True)
        info_embed.add_field(name="Closed", value=closed_at.strftime('%Y-%m-%d %H:%M:%S UTC'), inline=True)
        info_embed.add_field(name="Creator", value=creator, inline=False)
        info_embed.add_field(name="Closed by", value=closer, inline=False)
        info_embed.add_field(name="Messages", value=str(message_count), inline=False)
        await channel.send(embed=info_embed)
        # Build HTML transcript with Discord dark theme and advanced features
        user_set = {f"{msg.author} ({msg.author.id})" for msg in messages}
        user_list = sorted(user_set)
        html = [
            "<html><head><meta charset='utf-8'><title>Ticket Transcript</title>",
            "<style>",
            "body { background-color: #36393f; color: #dcddde; font-family: 'Segoe UI', 'Arial', sans-serif; margin: 0; padding: 0; }",
            ".container { max-width: 800px; margin: 40px auto; padding: 20px; background: #2f3136; border-radius: 8px; box-shadow: 0 2px 10px #0004; }",
            ".msg { margin-bottom: 18px; padding: 12px 16px; background: #40444b; border-radius: 6px; display: flex; align-items: flex-start; gap: 12px; cursor: pointer; transition: background 0.2s; }",
            ".msg:hover { background: #50545c; }",
            ".author { color: #7289da; font-weight: bold; }",
            ".timestamp { color: #b9bbbe; font-size: 12px; margin-right: 8px; }",
            ".attachment { color: #43b581; font-size: 13px; }",
            ".type-bot { color: #faa61a; font-size: 12px; margin-left: 8px; }",
            ".type-user { color: #43b581; font-size: 12px; margin-left: 8px; }",
            ".type-system { color: #f04747; font-size: 12px; margin-left: 8px; }",
            ".copy-btn { background: #23272a; color: #fff; border: none; border-radius: 4px; padding: 2px 8px; margin-left: 8px; cursor: pointer; font-size: 12px; }",
            ".copy-btn:hover { background: #7289da; }",
            ".jump-btn { position: fixed; bottom: 30px; right: 30px; background: #7289da; color: #fff; border: none; border-radius: 50%; width: 48px; height: 48px; font-size: 24px; cursor: pointer; box-shadow: 0 2px 10px #0004; z-index: 100; }",
            ".search-bar { position: sticky; top: 0; background: #23272a; padding: 16px 0 8px 0; z-index: 10; }",
            ".search-input, .user-filter { width: 100%; padding: 8px 12px; border-radius: 4px; border: none; background: #40444b; color: #fff; font-size: 16px; margin-bottom: 8px; }",
            ".user-filter { width: 100%; margin-top: 8px; }",
            ".details { display: none; margin-top: 8px; }",
            ".msg.expanded .details { display: block; }",
            "hr { border: none; border-top: 1px solid #23272a; margin: 24px 0; }",
            "h2, p { color: #fff; }",
            "</style>",
            "<script>",
            "function filterMessages() {",
            "  var input = document.getElementById('searchInput');",
            "  var filter = input.value.toLowerCase();",
            "  var user = document.getElementById('userFilter').value;",
            "  var msgs = document.getElementsByClassName('msg');",
            "  for (var i = 0; i < msgs.length; i++) {",
            "    var text = msgs[i].innerText.toLowerCase();",
            "    var userMatch = user === '' || msgs[i].getAttribute('data-user') === user;",
            "    msgs[i].style.display = (text.includes(filter) && userMatch) ? 'flex' : 'none';",
            "  }",
            "}",
            "function toggleDetails(idx) {",
            "  var msg = document.getElementById('msg-' + idx);",
            "  if (msg.classList.contains('expanded')) { msg.classList.remove('expanded'); }",
            "  else { msg.classList.add('expanded'); }",
            "}",
            "function copyContent(idx) {",
            "  var content = document.getElementById('content-' + idx).innerText;",
            "  navigator.clipboard.writeText(content);",
            "  alert('Message copied!');",
            "}",
            "function jumpToBottom() { window.scrollTo(0, document.body.scrollHeight); }",
            "</script></head><body>",
            "<div class='container'>",
            "<div class='search-bar'>",
            "<input id='searchInput' class='search-input' type='text' placeholder='Search messages...' onkeyup='filterMessages()'>",
            "<select id='userFilter' class='user-filter' onchange='filterMessages()'>",
            "<option value=''>Filter by user</option>",
        ]
        for user in user_list:
            html.append(f"<option value='{user}'>{user}</option>")
        html.append("</select></div>")
        html.append(f"<h2>Transcript for #{channel.name}</h2>")
        html.append(f"<p>Closed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}</p>")
        html.append("<hr>")
        for idx, msg in enumerate(messages):
            time = msg.created_at.strftime('%Y-%m-%d %H:%M:%S')
            author = f"{msg.author} ({msg.author.id})"
            avatar_url = msg.author.display_avatar.url if hasattr(msg.author, 'display_avatar') else msg.author.avatar_url if hasattr(msg.author, 'avatar_url') else ''
            content = msg.content.replace("\n", "<br>")
            # Message type
            if msg.type.name == 'default':
                mtype = "<span class='type-user'>(user)</span>"
            elif msg.type.name == 'bot':
                mtype = "<span class='type-bot'>(bot)</span>"
            else:
                mtype = f"<span class='type-system'>({msg.type.name})</span>"
            html.append(f"<div class='msg' id='msg-{idx}' data-user='{author}' onclick='toggleDetails({idx})'>"
                        f"<img src='{avatar_url}' alt='avatar' width='40' height='40' style='border-radius:50%;margin-right:10px;'>"
                        f"<div><span class='timestamp'>[{time}]</span> <span class='author'>{author}:</span> {mtype} "
                        f"<span id='content-{idx}'>{content}</span>"
                        f"<button class='copy-btn' onclick='event.stopPropagation();copyContent({idx});'>Copy</button>"
                        f"<div class='details'>")
            # Attachments with image preview
            for att in msg.attachments:
                if att.content_type and att.content_type.startswith('image/'):
                    html.append(f'<br><span class="attachment">Attachment:</span> <a href="{att.url}">{att.filename}</a><br><img src="{att.url}" alt="{att.filename}" style="max-width:200px;max-height:200px;border-radius:8px;margin-top:4px;">')
                else:
                    html.append(f'<br><span class="attachment">Attachment:</span> <a href="{att.url}">{att.filename}</a>')
            # Show reactions
            if msg.reactions:
                html.append('<div style="margin-top:6px;">')
                for reaction in msg.reactions:
                    emoji = reaction.emoji
                    count = reaction.count
                    html.append(f'<span style="margin-right:8px;font-size:18px;">{emoji} <span style="color:#b9bbbe;font-size:14px;">{count}</span></span>')
                html.append('</div>')
            html.append("</div></div></div>")
        html.append("<button class='jump-btn' onclick='jumpToBottom()' title='Jump to bottom'>&#8595;</button>")
        html.append("</div></body></html>")
        transcript = "\n".join(html)
        filename = f"transcript-{channel.name}-{datetime.now().strftime('%Y%m%d%H%M%S')}.html"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(transcript)
        log_channel = interaction.guild.get_channel(1397998639699464227)
        if log_channel:
            await log_channel.send(embed=info_embed)
            await log_channel.send(file=discord.File(filename), content=f"Transcript for {channel.mention} closed by {interaction.user.mention}")
        # Send transcript to ticket creator's DMs
        if ticket_creator:
            try:
                await ticket_creator.send("Here is the transcript for your closed ticket:", file=discord.File(filename))
            except Exception:
                pass  # Ignore DM failures
        await channel.delete()
        os.remove(filename)

# Store ticket inactivity tasks and ticket owners
# Remove inactivity_tasks, ticket_owners, start_inactivity_timer, reset_inactivity_timer

class TicketReasonModal(ui.Modal, title="Ticket Reason"):
    reason = ui.TextInput(label="Describe your issue or request", style=discord.TextStyle.paragraph, required=True, max_length=1000)

    def __init__(self, ticket_type, author, overwrites, category, actions_view, interaction):
        super().__init__()
        self.ticket_type = ticket_type
        self.author = author
        self.overwrites = overwrites
        self.category = category
        self.actions_view = actions_view
        self.interaction = interaction

    async def on_submit(self, modal_interaction: discord.Interaction):
        try:
            guild = modal_interaction.guild
            channel_name = f"{self.ticket_type}-ticket-{self.author.name}"
            channel = await guild.create_text_channel(channel_name, overwrites=self.overwrites, category=self.category)
            embed = discord.Embed(
                title="New Ticket Created",
                description=f"**Ticket type:** {self.ticket_type.replace('-', ' ').title()}\n**Reason:** {self.reason.value}",
                color=0x36fff8
            )
            embed.set_author(name=str(self.author), icon_url=self.author.display_avatar.url if hasattr(self.author, 'display_avatar') else self.author.avatar_url if hasattr(self.author, 'avatar_url') else discord.Embed.Empty)
            embed.set_footer(text=f"User ID: {self.author.id}")
            await channel.send(f"Hello {self.author.mention}, a <@&1438169622204645501> will be with you shortly.", embed=embed, view=self.actions_view)
            # Remove ticket_owners and reset_inactivity_timer lines
            await modal_interaction.response.send_message(f"Your ticket has been created: {channel.mention}", ephemeral=True)
        except Exception as e:
            print(f"Error in TicketReasonModal.on_submit: {e}")

PANEL_SETTINGS_FILE = 'panel_settings.json'

def load_panel_settings():
    try:
        with open(PANEL_SETTINGS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {
            'title': "Please submit a ticket for any questions or concerns you may have. We appreciate your interest and look forward to helping you!",
            'description': "\nDo Not Open Multiple Tickets.\n\nList Your Issue Carefully With All Details, Screenshots, And Anything To Help Us Fix It Quicker & Easier.\n\nCorporation Is 100% Required, Failure To Do So We Will Simply Not Help You, Please Make This  is easier for both of us.\n\nPlease Be Kind & Have Respect As We Will Do The Same!\n\n---- **Payment options** ----\n\n•  (Crypto, LTC, BTC ,ETH\n• (Credit/Debit Cards)\n•   (PayPal, Friends & Family)\n•)",
            'image': "https://cdn.discordapp.com/attachments/1438169803490721903/1438176867185070080/ChatGPT_Image_12_2025_05_40_30_.png?ex=6915ee15&is=69149c95&hm=1e4991f064d7d42806806b06e4d21bcbf842c5c7423ce0fd022ebca6e6d3e6cf&"
        }

def save_panel_settings(settings):
    with open(PANEL_SETTINGS_FILE, 'w', encoding='utf-8') as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)

panel_settings = load_panel_settings()

@bot.group()
@commands.has_permissions(administrator=True)
async def panel(ctx):
    if ctx.invoked_subcommand is None:
        await ctx.send('Usage: !panel set_title <title> | set_description <desc> | set_image <url> | show')

@panel.command(name='set_title')
async def panel_set_title(ctx, *, title: str):
    panel_settings['title'] = title
    save_panel_settings(panel_settings)
    await ctx.send('Panel title updated.')

@panel.command(name='set_description')
async def panel_set_description(ctx, *, desc: str):
    panel_settings['description'] = desc
    save_panel_settings(panel_settings)
    await ctx.send('Panel description updated.')

@panel.command(name='set_image')
async def panel_set_image(ctx, url: str):
    panel_settings['image'] = url
    save_panel_settings(panel_settings)
    await ctx.send('Panel image updated.')

@panel.command(name='show')
async def panel_show(ctx):
    embed = discord.Embed(
        title=panel_settings['title'],
        description=panel_settings['description'],
        color=0x36fff8
    )
    embed.set_image(url=panel_settings['image'])
    await ctx.send(embed=embed)

# Update the ticket command to use panel_settings
@bot.command()
async def ticket(ctx):
    view = TicketTypeSelect()
    embed = discord.Embed(
        title=panel_settings['title'],
        description=panel_settings['description'],
        color=0x36fff8
    )
    embed.set_image(url=panel_settings['image'])
    await ctx.send(embed=embed, view=view)

@bot.command()
async def close(ctx):
    if ctx.channel.category and "ticket" in ctx.channel.name.lower():
        await ctx.send("Closing ticket...")
        await ctx.channel.delete()
    else:
        await ctx.send("This command can only be used in a ticket channel.")

@bot.command()
async def applepay(ctx):
    await ctx.send("**Apple Pay Payment Info:**\nSend payment to: `your-applepay-address-or-email` (Contact staff if you need a QR code)")

@bot.command()
async def crypto(ctx):
    await ctx.send("**Crypto Payment Info:**\nBTC: `bc1qxsr5plr375pmfdnaqmdkdwsxqkv64r73jqduap`\nLTC: `LesyjMN8TE1pCqohMj7ZrJyy2muikvwN9f`\nETH: `0x2Ab526e4514419CDb6eB0751C79bC01DD2889D30`")

# To run the bot, replace 'YOUR_BOT_TOKEN' with your bot's token below
TOKEN = ''
bot.run(TOKEN)
@bot.event
async def on_message(message):
    # Only track ticket channels and ignore bot messages
    if (
        message.guild
        and message.channel.category
        and "ticket" in message.channel.name.lower()
        and not message.author.bot
    ):
        # Remove inactivity timer logic
        pass
    await bot.process_commands(message)
