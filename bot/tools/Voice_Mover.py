import os
import asyncio
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from dotenv import load_dotenv
import discord

# ============================================================
# KONFIGURATION
# ============================================================
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# ============================================================
# BOT KLASSE
# ============================================================
class VoiceManagerBot(discord.Client):
    def __init__(self, ui_callback, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ui_callback = ui_callback  # Funktion die aufgerufen wird, wenn Daten bereit sind

    async def on_ready(self):
        print(f"✅ Bot eingeloggt als {self.user}")
        await self.push_data_to_ui()

    async def on_voice_state_update(self, member, before, after):
        # UI aktualisieren wenn jemand Voice-Channel wechselt
        await self.push_data_to_ui()

    async def on_guild_channel_update(self, before, after):
        await self.push_data_to_ui()

    async def push_data_to_ui(self):
        """Sammelt alle Server/Voice-Channels/Members und schickt sie an die UI"""
        data = []
        for guild in self.guilds:
            guild_data = {
                "name": guild.name,
                "id": guild.id,
                "channels": [],
            }
            for channel in guild.voice_channels:
                members = [
                    {"name": m.display_name, "id": m.id, "avatar": str(m.display_avatar.url) if m.display_avatar else None}
                    for m in channel.members
                ]
                guild_data["channels"].append({
                    "name": channel.name,
                    "id": channel.id,
                    "members": members,
                })
            data.append(guild_data)

        # Callback im Main-Thread ausführen
        try:
            self.ui_callback(data)
        except Exception as e:
            print(f"UI Callback Fehler: {e}")


# ============================================================
# TKINTER UI
# ============================================================
class DiscordVoiceUI:
    def __init__(self, root, bot, loop):
        self.root = root
        self.bot = bot
        self.loop = loop
        self.root.title("Discord Voice Manager")
        self.root.geometry("1200x800")
        self.root.configure(bg="#2b2d31")

        self.data = []
        self.guild_combobox = None
        self.tree = None
        self.drag_item = None

        self.build_ui()

    # --------------------------------------------------------
    def build_ui(self):
        # Top bar
        top = tk.Frame(self.root, bg="#1e1f22", height=60)
        top.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(10, 5))

        tk.Label(top, text="Server:", bg="#1e1f22", fg="white", font=("Arial", 11, "bold")).pack(side=tk.LEFT, padx=(10, 5), pady=15)

        self.guild_combobox = ttk.Combobox(top, state="readonly", width=40)
        self.guild_combobox.pack(side=tk.LEFT, padx=5, pady=15)
        self.guild_combobox.bind("<<ComboboxSelected>>", self.on_guild_selected)

        self.refresh_btn = tk.Button(top, text="🔄 Refresh", command=self.request_refresh, bg="#5865f2", fg="white", relief=tk.FLAT, padx=15, pady=5)
        self.refresh_btn.pack(side=tk.RIGHT, padx=10, pady=15)

        self.status_label = tk.Label(top, text="Verbinde...", bg="#1e1f22", fg="#b5bac1", font=("Arial", 10))
        self.status_label.pack(side=tk.RIGHT, padx=10, pady=15)

        # Legend / Info
        info = tk.Frame(self.root, bg="#2b2d31")
        info.pack(fill=tk.X, padx=10)
        tk.Label(info, text="💡 Tipp: Ziehe einen User (Kind) auf einen Voice-Channel, um ihn zu verschieben.",
                 bg="#2b2d31", fg="#b5bac1", font=("Arial", 10)).pack(anchor="w", padx=10, pady=5)

        # Treeview
        tree_frame = tk.Frame(self.root, bg="#2b2d31")
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background="#313338", foreground="white", fieldbackground="#313338", rowheight=26)
        style.configure("Treeview.Heading", background="#1e1f22", foreground="white", font=("Arial", 10, "bold"))
        style.map("Treeview", background=[("selected", "#5865f2")])

        self.tree = ttk.Treeview(tree_frame, selectmode="browse")
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.configure(yscrollcommand=scrollbar.set)

        # Drag & Drop Bindings
        self.tree.bind("<ButtonPress-1>", self.on_drag_start)
        self.tree.bind("<ButtonRelease-1>", self.on_drag_release)
        self.tree.bind("<B1-Motion>", self.on_drag_motion)

    # --------------------------------------------------------
    def request_refresh(self):
        """Fragt den Bot nach aktuellen Daten"""
        asyncio.run_coroutine_threadsafe(self.bot.push_data_to_ui(), self.loop)

    # --------------------------------------------------------
    def update_data(self, data):
        """Wird vom Bot (via Callback) aufgerufen wenn neue Daten da sind"""
        self.data = data
        current = self.guild_combobox.get()

        names = [g["name"] for g in data]
        self.guild_combobox["values"] = names

        if names:
            if current in names:
                self.guild_combobox.set(current)
            else:
                self.guild_combobox.set(names[0])
            self.populate_tree()
        self.status_label.config(text=f"✅ {len(data)} Server geladen")

    # --------------------------------------------------------
    def on_guild_selected(self, event=None):
        self.populate_tree()

    # --------------------------------------------------------
    def find_guild(self):
        name = self.guild_combobox.get()
        for g in self.data:
            if g["name"] == name:
                return g
        return None

    # --------------------------------------------------------
    def populate_tree(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

        guild = self.find_guild()
        if not guild:
            return

        for ch in guild["channels"]:
            ch_id = f"ch_{ch['id']}"
            ch_label = f"🔊 {ch['name']}  ({len(ch['members'])} User)"
            self.tree.insert("", "end", iid=ch_id, text=ch_label, open=True, values=("channel", ch["id"]))

            for m in ch["members"]:
                m_id = f"m_{m['id']}"
                self.tree.insert(ch_id, "end", iid=m_id, text=f"👤 {m['name']}", values=("member", m["id"]))

    # --------------------------------------------------------
    # Drag & Drop
    # --------------------------------------------------------
    def on_drag_start(self, event):
        row = self.tree.identify_row(event.y)
        if row and row.startswith("m_"):
            self.drag_item = row

    def on_drag_motion(self, event):
        if not self.drag_item:
            return
        target = self.tree.identify_row(event.y)
        if target and target.startswith("ch_"):
            self.tree.selection_set(target)
            self.tree.see(target)

    def on_drag_release(self, event):
        if not self.drag_item:
            return

        target = self.tree.identify_row(event.y)
        source = self.drag_item
        self.drag_item = None

        if not target or not target.startswith("ch_"):
            return

        # Ziel-Channel
        target_values = self.tree.item(target, "values")
        if not target_values or target_values[0] != "channel":
            return
        target_channel_id = int(target_values[1])

        # Member-ID
        member_values = self.tree.item(source, "values")
        if not member_values or member_values[0] != "member":
            return
        member_id = int(member_values[1])

        # Move in Discord ausführen
        asyncio.run_coroutine_threadsafe(
            self.move_member(member_id, target_channel_id), self.loop
        )

    # --------------------------------------------------------
    async def move_member(self, member_id, channel_id):
        channel = self.bot.get_channel(channel_id)
        if not channel:
            print("Channel nicht gefunden")
            return

        member = channel.guild.get_member(member_id)
        if not member:
            # Fallback: Suche in allen Voice-Channels
            for ch in channel.guild.voice_channels:
                for m in ch.members:
                    if m.id == member_id:
                        member = m
                        break

        if not member:
            print(f"Member {member_id} nicht gefunden")
            return

        try:
            await member.move_to(channel)
            print(f"✅ {member.display_name} → {channel.name}")
        except discord.Forbidden:
            print("❌ Keine Berechtigung zum Verschieben")
        except Exception as e:
            print(f"❌ Fehler beim Verschieben: {e}")


# ============================================================
# MAIN / THREADING
# ============================================================
def main():
    if not TOKEN:
        print("❌ DISCORD_TOKEN nicht in .env gefunden!")
        return

    # Event Loop im Hintergrund-Thread
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    # Tkinter root
    root = tk.Tk()

    # UI-Callback (wird vom Bot aufgerufen, läuft im Bot-Thread → mit after in Main-Thread schedulen)
    ui_holder = {}

    def ui_callback(data):
        try:
            root.after(0, lambda: ui_holder["ui"].update_data(data))
        except Exception as e:
            print(f"Callback Fehler: {e}")

    intents = discord.Intents.default()
    intents.members = True
    intents.voice_states = True
    intents.guilds = True

    bot = VoiceManagerBot(ui_callback, intents=intents)
    ui = DiscordVoiceUI(root, bot, loop)
    ui_holder["ui"] = ui

    # Bot im Hintergrund-Thread starten
    def run_bot():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(bot.start(TOKEN))
        except Exception as e:
            print(f"Bot Fehler: {e}")
            root.after(0, lambda: messagebox.showerror("Bot Fehler", str(e)))

    bot_thread = threading.Thread(target=run_bot, daemon=True)
    bot_thread.start()

    # Cleanup beim Schließen
    def on_close():
        try:
            asyncio.run_coroutine_threadsafe(bot.close(), loop)
        except Exception:
            pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()