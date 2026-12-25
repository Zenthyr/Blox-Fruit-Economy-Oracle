"""Blox Fruits Oracle Discord bot. Run: python bot/bot.py (settings come from environment variables).

Public repo data carries only keyed hashes of users. Real Discord IDs stay in the local SQLite file.
"""
import asyncio, csv, hashlib, hmac, io, json, logging, os, random, re, sqlite3, sys, uuid
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks
from github import Auth, Github, GithubException

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
import predictor  # noqa: E402
import solver     # noqa: E402
import ocr_scanner  # noqa: E402

log = logging.getLogger("oracle")
ITEMS = {x["id"]: x for x in json.loads((ROOT / "data" / "items_master.json").read_text())["items"]}
THIRD_SEA_BADGE = 2125253113
FEED = "data/discord_trades.json"
MAX_LISTINGS = 3
WORDS = "apple river cloud stone maple ocean lemon tiger candle forest pebble comet".split()
DB = sqlite3.connect(os.getenv("DB_PATH", ROOT / "bot" / "oracle.db"))
DB.row_factory = sqlite3.Row
DB.executescript("""
CREATE TABLE IF NOT EXISTS users(uid INTEGER PRIMARY KEY, rbx_id INTEGER, created TEXT, third_sea INTEGER DEFAULT 0,
  code TEXT, pending INTEGER, verified INTEGER DEFAULT 0, xp INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS listings(id TEXT PRIMARY KEY, uid INTEGER, have TEXT, want TEXT, region TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS matches(id TEXT PRIMARY KEY, a INTEGER, b INTEGER, a_gives TEXT, b_gives TEXT, region TEXT,
  a_ok INTEGER DEFAULT 0, b_ok INTEGER DEFAULT 0, state TEXT DEFAULT 'open', ts TEXT, image TEXT, listings TEXT);
CREATE TABLE IF NOT EXISTS alerts(uid INTEGER, item TEXT, kind TEXT, threshold REAL, last TEXT DEFAULT '',
  PRIMARY KEY(uid, item, kind));
""")


def sql(query, *args):
    with DB:
        return DB.execute(query, args).fetchall()


def one(query, *args):
    rows = sql(query, *args)
    return rows[0] if rows else None


def now():
    return datetime.now(timezone.utc)


def keyed(value):
    return hmac.new(os.environ["ID_SALT"].encode(), str(value).encode(), hashlib.sha256).hexdigest()[:20]


# ------------------------------------------------------------- GitHub storage
class Store:
    def __init__(self):
        self.lock = asyncio.Lock()
        gh = Github(auth=Auth.Token(os.environ["GITHUB_TOKEN"]))
        self.repo = gh.get_repo(os.environ["GITHUB_REPO"], lazy=True)
        self.branch = os.getenv("GITHUB_BRANCH", "main")

    def _get(self, path):
        f = self.repo.get_contents(path, ref=self.branch)
        if f.encoding == "base64":
            return f.decoded_content.decode(), f.sha
        import base64                                   # files over 1 MB need the blob API
        return base64.b64decode(self.repo.get_git_blob(f.sha).content).decode(), f.sha

    async def read(self, path):
        return (await asyncio.to_thread(self._get, path))[0]

    def _update_feed(self, mutate, message):
        for attempt in range(4):
            text, sha = self._get(FEED)
            feed = json.loads(text)
            mutate(feed)
            old = now() - timedelta(days=60)            # engine needs 30; git history keeps the rest
            feed["trades"] = [t for t in feed["trades"] if solver.parse_ts(t["ts"]) > old]
            fresh = now() - timedelta(hours=72)
            feed["listings"] = [x for x in feed["listings"] if solver.parse_ts(x["ts"]) > fresh]
            try:
                self.repo.update_file(FEED, message, json.dumps(feed, separators=(",", ":")), sha, branch=self.branch)
                return
            except GithubException as exc:
                if exc.status not in (409, 422) or attempt == 3:
                    raise

    async def update_feed(self, mutate, message):
        async with self.lock:
            await asyncio.to_thread(self._update_feed, mutate, message)


def user_record(row):
    age = (now() - solver.parse_ts(row["created"])).days
    return {"verified": bool(row["verified"]), "account_age_days": age,
            "third_sea": bool(row["third_sea"]), "rbx": keyed(f"r:{row['rbx_id']}")}


def put_user(feed, user_hash, row):
    """Write a trader's public record; one Roblox account only counts for one Discord user."""
    record = user_record(row)
    if any(u.get("rbx") == record["rbx"] and h != user_hash for h, u in feed["users"].items()):
        record["verified"] = False
    feed["users"][user_hash] = record


# ------------------------------------------------------------- helpers
def parse_bundle(text):
    """'2x kitsune, perm buddha' -> {'kitsune': 2, 'perm_buddha': 1}."""
    names = ocr_scanner.aliases(ITEMS)
    names.update({ocr_scanner.norm(i): i for i in ITEMS})
    out = Counter()
    for part in filter(None, (p.strip() for p in text.split(","))):
        m = re.fullmatch(r"(?:([1-4])\s*[x×]\s+)?(.+)", part, re.I)
        item = names.get(ocr_scanner.norm(m.group(2)))
        if not item:
            raise ValueError(f"Unknown item: {part[:40]}")
        out[item] += int(m.group(1) or 1)
    if not 1 <= sum(out.values()) <= solver.SLOTS:
        raise ValueError("Each side needs 1 to 4 items.")
    return dict(out)


def label(bundle):
    return ", ".join(f"{q}× {ITEMS[i]['name']}" for i, q in bundle.items())


async def market():
    try:
        return json.loads(await bot.store.read("data/market_data.json"))
    except (GithubException, json.JSONDecodeError):
        log.exception("market data unavailable")
        return {"items": {}}


def grade_text(give, get, data):
    rows = data.get("items", {})
    v = predictor.evaluate_trade(give, get, rows)
    show = lambda r: f"{r['verdict']} ({r['pct']:+}%)" if r["pct"] is not None else "Unknown (not enough data)"
    warnings = []
    for i in {*give, *get}:
        row = rows.get(i, {})
        if row.get("fair") is None:
            warnings.append(f"{ITEMS[i]['name']}: no verified price")
        elif row.get("confidence") is not None and row["confidence"] < 40:
            warnings.append(f"{ITEMS[i]['name']}: low confidence, easier to manipulate")
        warnings += [f"{ITEMS[i]['name']}: {f['text']}" for f in row.get("flags", [])]
    lines = [f"Gives: {label(give)}", f"Gets: {label(get)}", f"Today: {show(v['today'])}",
             f"14-day estimate (untested model): {show(v['day14'])}",
             f"40% Beli rule: {solver.beli_check(give, get, ITEMS)}", *warnings[:8]]
    return "\n".join(lines)[:1900]


def require_verified(uid):
    row = one("SELECT * FROM users WHERE uid=? AND verified=1", uid)
    if not row:
        raise ValueError("Link your Roblox account with /verify first.")
    return row


def new_match(a, b, a_gives, b_gives, region, image=None, listing_ids=()):
    mid = uuid.uuid4().hex[:12]
    sql("INSERT INTO matches(id,a,b,a_gives,b_gives,region,ts,image,listings) VALUES(?,?,?,?,?,?,?,?,?)",
        mid, a, b, json.dumps(a_gives), json.dumps(b_gives), region, now().isoformat(), image,
        json.dumps(list(listing_ids)))
    return mid


# ------------------------------------------------------------- confirmation buttons (survive restarts)
class TradeButton(discord.ui.DynamicItem[discord.ui.Button], template=r"oracle:(?P<act>ok|no|swap):(?P<mid>[0-9a-f]{12})"):
    STYLE = {"ok": ("✅ Confirm Trade Done", discord.ButtonStyle.success),
             "swap": ("Swap sides", discord.ButtonStyle.secondary), "no": ("Cancel", discord.ButtonStyle.danger)}

    def __init__(self, act, mid):
        text, style = self.STYLE[act]
        super().__init__(discord.ui.Button(label=text, style=style, custom_id=f"oracle:{act}:{mid}"))
        self.act, self.mid = act, mid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], match["mid"])

    async def callback(self, i: discord.Interaction):
        m = one("SELECT * FROM matches WHERE id=?", self.mid)
        if not m or m["state"] != "open" or i.user.id not in (m["a"], m["b"]):
            return await i.response.send_message("This trade is closed, or you're not part of it.", ephemeral=True)
        if now() - solver.parse_ts(m["ts"]) > timedelta(hours=24):
            sql("UPDATE matches SET state='expired' WHERE id=?", self.mid)
            return await i.response.send_message("Expired. Start a new one.", ephemeral=True)
        if self.act == "no":
            sql("UPDATE matches SET state='cancelled' WHERE id=?", self.mid)
            return await i.response.send_message("Trade cancelled. Nothing was recorded.")
        if self.act == "swap":
            sql("UPDATE matches SET a_gives=b_gives, b_gives=a_gives, a_ok=0, b_ok=0 WHERE id=?", self.mid)
            m = one("SELECT * FROM matches WHERE id=?", self.mid)
            return await i.response.send_message(
                f"Swapped. <@{m['a']}> gives {label(json.loads(m['a_gives']))}; "
                f"<@{m['b']}> gives {label(json.loads(m['b_gives']))}. Both confirm again.")
        await i.response.defer()
        sql(f"UPDATE matches SET {'a_ok' if i.user.id == m['a'] else 'b_ok'}=1 WHERE id=?", self.mid)
        claimed = DB.execute("UPDATE matches SET state='saving' WHERE id=? AND state='open' AND a_ok=1 AND b_ok=1",
                             (self.mid,))
        DB.commit()
        if claimed.rowcount != 1:
            return await i.followup.send(f"{i.user.mention} confirmed. Waiting for the other trader.")
        try:
            await settle(one("SELECT * FROM matches WHERE id=?", self.mid))
        except ValueError as exc:
            sql("UPDATE matches SET state='cancelled' WHERE id=?", self.mid)
            return await i.followup.send(str(exc))
        except Exception:
            log.exception("settlement failed")
            sql("UPDATE matches SET state='open' WHERE id=?", self.mid)
            return await i.followup.send("Couldn't save the trade. Press Confirm again in a minute.")
        await i.followup.send("Trade Successful. Recorded after both confirmations.")


def trade_view(mid, swap=False):
    view = discord.ui.View(timeout=None)
    for act in ("ok", *(("swap",) if swap else ()), "no"):
        view.add_item(TradeButton(act, mid))
    return view


async def settle(m):
    a, b = require_verified(m["a"]), require_verified(m["b"])
    if m["image"] and one("SELECT 1 FROM matches WHERE image=? AND state='done'", m["image"]):
        raise ValueError("That screenshot has already been used for a recorded trade.")
    ha, hb = keyed(f"d:{m['a']}"), keyed(f"d:{m['b']}")
    used = set(json.loads(m["listings"]))
    trade = {"id": m["id"], "ts": now().isoformat(), "region": m["region"],
             "side_a": {"user": ha, "items": json.loads(m["a_gives"])},
             "side_b": {"user": hb, "items": json.loads(m["b_gives"])}, "confirmed_by": [ha, hb]}

    def mutate(feed):
        put_user(feed, ha, a)
        put_user(feed, hb, b)
        if all(t["id"] != trade["id"] for t in feed["trades"]):
            feed["trades"].append(trade)
        feed["listings"] = [x for x in feed["listings"] if x.get("id") not in used]

    await bot.store.update_feed(mutate, "bot: record settled trade")
    pair_recent = one("SELECT 1 FROM matches WHERE state='done' AND ts>? AND ((a=? AND b=?) OR (a=? AND b=?))",
                      (now() - timedelta(days=14)).isoformat(), m["a"], m["b"], m["b"], m["a"])
    sql("UPDATE matches SET state='done', ts=? WHERE id=?", trade["ts"], m["id"])
    for lid in used:
        sql("DELETE FROM listings WHERE id=?", lid)
    if not pair_recent and a["third_sea"] and b["third_sea"]:          # no XP farming between friends
        sql("UPDATE users SET xp=xp+10 WHERE uid IN (?,?)", m["a"], m["b"])


# ------------------------------------------------------------- bot
class Oracle(commands.Bot):
    async def setup_hook(self):
        self.store = Store()
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        self.scan_slots = asyncio.Semaphore(2)
        self.add_dynamic_items(TradeButton)
        await self.tree.sync()
        check_alerts.start()
        digest.start()


intents = discord.Intents.default()
intents.message_content = True
bot = Oracle(command_prefix="!", intents=intents, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))


@bot.tree.error
async def on_error(i, error):
    cause = getattr(error, "original", error)
    if isinstance(cause, ValueError):
        text = str(cause)
    elif isinstance(error, (app_commands.CommandOnCooldown, app_commands.MissingPermissions)):
        text = str(error)
    else:
        log.error("command failed", exc_info=cause)
        text = "Something went wrong. Try again shortly."
    send = i.followup.send if i.response.is_done() else i.response.send_message
    await send(text, ephemeral=True)


async def roblox(method, url, **kw):
    async with bot.http_session.request(method, url, **kw) as r:
        if r.status != 200:
            raise ValueError(f"Roblox returned {r.status}. Try again later.")
        return await r.json()


@bot.tree.command(description="Link your Roblox account (step 1)")
@app_commands.checks.cooldown(3, 60)
async def verify(i: discord.Interaction, username: str):
    await i.response.defer(ephemeral=True)
    found = (await roblox("POST", "https://users.roblox.com/v1/usernames/users",
                          json={"usernames": [username], "excludeBannedUsers": True}))["data"]
    if not found:
        raise ValueError("No Roblox user with that name.")
    code = "oracle " + " ".join(random.SystemRandom().sample(WORDS, 4))   # words dodge Roblox number filters
    sql("INSERT INTO users(uid,code,pending) VALUES(?,?,?) ON CONFLICT(uid) DO UPDATE SET code=?, pending=?",
        i.user.id, code, found[0]["id"], code, found[0]["id"])
    await i.followup.send(f"Put `{code}` in your Roblox profile's About box, then run /verify-check. "
                          "Never share your password or cookie with anyone, including this bot.", ephemeral=True)


@bot.tree.command(name="verify-check", description="Link your Roblox account (step 2)")
@app_commands.checks.cooldown(3, 60)
async def verify_check(i: discord.Interaction):
    await i.response.defer(ephemeral=True)
    row = one("SELECT * FROM users WHERE uid=?", i.user.id)
    if not row or not row["pending"]:
        raise ValueError("Run /verify first.")
    rid = row["pending"]
    profile = await roblox("GET", f"https://users.roblox.com/v1/users/{rid}")
    if row["code"] not in profile.get("description", ""):
        raise ValueError("Code not found in your About box yet.")
    if one("SELECT 1 FROM users WHERE rbx_id=? AND verified=1 AND uid!=?", rid, i.user.id):
        raise ValueError("That Roblox account is linked to someone else. Ask a moderator.")
    try:
        badges = await roblox("GET", f"https://badges.roblox.com/v1/users/{rid}/badges/awarded-dates",
                              params={"badgeIds": str(THIRD_SEA_BADGE)})
        third = bool(badges.get("data"))
    except ValueError:
        third = False
    sql("UPDATE users SET rbx_id=?, created=?, third_sea=?, verified=1, pending=NULL WHERE uid=?",
        rid, profile["created"], int(third), i.user.id)
    row = one("SELECT * FROM users WHERE uid=?", i.user.id)
    mine = keyed(f"d:{i.user.id}")

    await bot.store.update_feed(lambda f: put_user(f, mine, row), "bot: verify trader")
    await i.followup.send("Linked. " + ("Third Sea badge found." if third else
                          "I couldn't see a Third Sea badge, so your trades carry little weight. "
                          "A moderator can check it manually."), ephemeral=True)


@bot.tree.command(name="grant-third-sea", description="Mod: confirm a player's Third Sea badge by hand")
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def grant(i: discord.Interaction, member: discord.Member):
    await i.response.defer(ephemeral=True)
    require_verified(member.id)
    sql("UPDATE users SET third_sea=1 WHERE uid=?", member.id)
    row = require_verified(member.id)
    await bot.store.update_feed(lambda f: put_user(f, keyed(f"d:{member.id}"), row),
                                "bot: badge checked by moderator")
    await i.followup.send("Recorded.", ephemeral=True)


@bot.tree.command(name="post-trade", description="List a trade, e.g. have: 2x gravity, yeti")
@app_commands.checks.cooldown(3, 60)
async def post_trade(i: discord.Interaction, have: str, want: str, vng: bool = False):
    await i.response.defer(ephemeral=True)
    user = require_verified(i.user.id)
    have_b, want_b, region = parse_bundle(have), parse_bundle(want), "vng" if vng else "global"
    sql("DELETE FROM listings WHERE ts<?", (now() - timedelta(hours=72)).isoformat())
    if len(sql("SELECT 1 FROM listings WHERE uid=?", i.user.id)) >= MAX_LISTINGS:
        raise ValueError("You already have 3 listings. Use /cancel-posts.")
    lid, ts, mine = uuid.uuid4().hex[:12], now().isoformat(), keyed(f"d:{i.user.id}")
    listing = {"id": lid, "ts": ts, "user": mine, "region": region, "have": have_b, "want": want_b, "active": True}

    def mutate(feed):
        put_user(feed, mine, user)
        feed["listings"].append(listing)

    await bot.store.update_feed(mutate, "bot: new listing")
    sql("INSERT INTO listings VALUES(?,?,?,?,?,?)", lid, i.user.id, json.dumps(have_b), json.dumps(want_b), region, ts)

    covers = lambda owned, wanted: all(owned.get(k, 0) >= n for k, n in wanted.items())
    for other in sql("SELECT * FROM listings WHERE uid!=? AND region=? ORDER BY ts", i.user.id, region):
        o_have, o_want = json.loads(other["have"]), json.loads(other["want"])
        if not (covers(have_b, o_want) and covers(o_have, want_b)) \
                or solver.beli_check(o_want, want_b, ITEMS) == "blocked":
            continue
        channel = bot.get_channel(int(os.environ["TRADE_CHANNEL_ID"]))
        thread = await channel.create_thread(name=f"trade-{lid}", type=discord.ChannelType.private_thread,
                                             invitable=False, auto_archive_duration=1440)
        for uid in (i.user.id, other["uid"]):
            await thread.add_user(discord.Object(uid))
        mid = new_match(i.user.id, other["uid"], o_want, want_b, region, listing_ids=(lid, other["id"]))
        partner = one("SELECT created FROM users WHERE uid=?", other["uid"])
        young = [u for u, c in ((i.user.id, user["created"]), (other["uid"], partner["created"]))
                 if (now() - solver.parse_ts(c)).days < 90]
        warn = "".join(f"\n⚠️ <@{u}>'s Roblox account is under 90 days old." for u in young)
        await thread.send(
            f"<@{i.user.id}> gives {label(o_want)}\n<@{other['uid']}> gives {label(want_b)}\n"
            f"{grade_text(o_want, want_b, await market())}\n"
            "(Today/14-day lines are for the first trader.)" + warn +
            "\nTrade only through the in-game window. Never share passwords, pay outside the game, or give "
            "personal information. Press Confirm only after the trade has happened.", view=trade_view(mid))
        return await i.followup.send(f"Match found: {thread.mention}", ephemeral=True)
    await i.followup.send("Listed for 72 hours. I'll open a thread when someone matches.", ephemeral=True)


@bot.tree.command(name="cancel-posts", description="Remove all your listings")
async def cancel_posts(i: discord.Interaction):
    await i.response.defer(ephemeral=True)
    mine = keyed(f"d:{i.user.id}")
    await bot.store.update_feed(
        lambda f: f.update(listings=[x for x in f["listings"] if x["user"] != mine]), "bot: remove listings")
    sql("DELETE FROM listings WHERE uid=?", i.user.id)
    await i.followup.send("Your listings are removed.", ephemeral=True)


@bot.tree.command(name="server-link", description="Share a Roblox private server link for 10 minutes")
async def server_link(i: discord.Interaction, url: str):
    p = urlsplit(url)
    if not isinstance(i.channel, discord.Thread) or p.scheme != "https" or p.netloc != "www.roblox.com" \
            or not re.fullmatch(r"https://[A-Za-z0-9./?=&_%-]+", url):
        raise ValueError("Use this in a trade thread with a https://www.roblox.com/ link.")
    await i.response.send_message(f"{url}\n(Deletes itself in 10 minutes.)", delete_after=600)


async def read_screenshot(att):
    if att.size > ocr_scanner.MAX_BYTES:
        raise ValueError("Image is larger than 8 MB.")
    raw = await att.read()
    async with bot.scan_slots:
        return raw, await asyncio.to_thread(ocr_scanner.scan, raw, ITEMS)


def scan_text(result, data):
    return (f"Read in {result['seconds']}s. Check the items; sides are left → right.\n"
            + grade_text(result["left"], result["right"], data))[:2000]


@bot.tree.command(description="Grade a trade screenshot; add your partner to log it")
@app_commands.checks.cooldown(3, 60)
async def grade(i: discord.Interaction, screenshot: discord.Attachment,
                partner: discord.Member | None = None, vng: bool = False):
    await i.response.defer()
    raw, res = await read_screenshot(screenshot)
    text = scan_text(res, await market())
    if not partner:
        return await i.followup.send(text)
    if partner.id == i.user.id:
        raise ValueError("Your partner must be someone else.")
    require_verified(i.user.id), require_verified(partner.id)
    mid = new_match(i.user.id, partner.id, res["left"], res["right"], "vng" if vng else "global",
                    hashlib.sha256(raw).hexdigest())
    await i.followup.send(f"{text}\n<@{i.user.id}> = left, {partner.mention} = right. "
                          "Both confirm only if this trade happened."[:2000], view=trade_view(mid, swap=True))


@bot.tree.context_menu(name="Grade trade screenshot")
@app_commands.checks.cooldown(3, 60)
async def grade_menu(i: discord.Interaction, message: discord.Message):
    if not message.attachments:
        raise ValueError("That message has no image.")
    await i.response.defer(ephemeral=True)
    _, res = await read_screenshot(message.attachments[0])
    await i.followup.send(scan_text(res, await market()), ephemeral=True)


# ------------------------------------------------------------- link shield
ALLOWED = ("roblox.com", "rbxcdn.com", "discord.com", "discord.gg", "github.com", "youtube.com", "youtu.be",
           *filter(None, os.getenv("ALLOWED_DOMAINS", "").split(",")))
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "rb.gy", "shorturl.at", "grabify.link", "iplogger.org"}
URL = re.compile(r"https?://[^\s<>()\[\]|]+", re.I)


def host_of(url):
    try:
        return (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return "xn--invalid"


def allowed(host):
    return any(host == d or host.endswith("." + d) for d in ALLOWED)


def is_scam(text):
    for label_, url in re.findall(r"\[([^\]]*)\]\(<?(https?://[^\s)>]+)", text):
        if "roblox.com" in label_.lower() and not allowed(host_of(url)):
            return True
    for url in URL.findall(text):
        h = host_of(url)
        if allowed(h):
            continue
        folded = h.translate(str.maketrans("01", "ol")).replace("-", "").replace(".", "")
        if h in SHORTENERS or "xn--" in h or not h.isascii() or "@" in urlsplit(url).netloc \
                or re.search(r"rob[li]ox|rblx|rbxl|bloxfruit", folded):
            return True
    return False


async def shield(message):
    if message.author.bot or not message.guild or not is_scam(message.content):
        return False
    try:
        await message.delete()
        await message.channel.send(f"{message.author.mention}, I removed a link that looks unsafe. "
                                   "If you clicked it, change your Roblox password and log out of all sessions.")
    except discord.HTTPException:
        log.warning("could not remove suspicious link")
    return True


@bot.event
async def on_message(message):
    if await shield(message) or message.author.bot:
        return
    if str(message.channel.id) == os.getenv("GRADE_CHANNEL_ID") and message.attachments:
        try:
            _, res = await read_screenshot(message.attachments[0])
            await message.reply(scan_text(res, await market()))
        except ValueError as exc:
            await message.reply(str(exc))


@bot.event
async def on_message_edit(_, after):
    await shield(after)


# ------------------------------------------------------------- alerts, profile, digest
async def dm(uid, text):
    try:
        await (bot.get_user(uid) or await bot.fetch_user(uid)).send(text)
    except discord.HTTPException:
        log.info("DM not delivered")


@bot.tree.command(description="DM me on a price, a crash warning or dealer stock")
@app_commands.choices(kind=[app_commands.Choice(name=n, value=n) for n in ("above", "below", "crash", "stock")])
async def alert(i: discord.Interaction, item: str, kind: str, price: float | None = None):
    key = next(iter(parse_bundle(item)))
    if kind in ("above", "below") and not (price and price > 0):
        raise ValueError("Give a price in REU.")
    if len(sql("SELECT 1 FROM alerts WHERE uid=?", i.user.id)) >= 10:
        raise ValueError("Limit is 10 alerts. Use /alerts-clear.")
    sql("INSERT OR REPLACE INTO alerts(uid,item,kind,threshold) VALUES(?,?,?,?)", i.user.id, key, kind, price)
    await i.response.send_message(f"Alert set for {ITEMS[key]['name']}.", ephemeral=True)


@bot.tree.command(name="alerts-clear", description="Delete all your alerts")
async def alerts_clear(i: discord.Interaction):
    sql("DELETE FROM alerts WHERE uid=?", i.user.id)
    await i.response.send_message("Alerts cleared.", ephemeral=True)


@tasks.loop(minutes=10)
async def check_alerts():
    try:
        rows = (await market()).get("items", {})
        for a in sql("SELECT * FROM alerts WHERE kind!='stock'"):
            row = rows.get(a["item"], {})
            name, fair = ITEMS[a["item"]]["name"], row.get("fair")
            if a["kind"] == "crash":
                bad = sorted(f["text"] for f in row.get("flags", [])
                             if f["code"] in ("rerun_risk", "sell_wall", "supply_flood", "sell_the_news"))
                state = "; ".join(bad)
                if state != a["last"]:
                    sql("UPDATE alerts SET last=? WHERE uid=? AND item=? AND kind='crash'", state, a["uid"], a["item"])
                    if state:
                        await dm(a["uid"], f"{name}: {state}")
            elif fair is not None and (fair >= a["threshold"] if a["kind"] == "above" else fair <= a["threshold"]):
                sql("DELETE FROM alerts WHERE uid=? AND item=? AND kind=?", a["uid"], a["item"], a["kind"])
                await dm(a["uid"], f"{name} is now {fair:,.0f} REU ({a['kind']} {a['threshold']:,.0f}).")
    except Exception:
        log.exception("alert check failed")        # keep the loop alive


@bot.tree.command(description="Mod: report what the dealer is selling")
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def stock(i: discord.Interaction, fruits: str, mirage: bool = False):
    names = ocr_scanner.aliases(ITEMS)
    ids = [names.get(ocr_scanner.norm(f)) for f in fruits.split(",")]
    if None in ids:
        raise ValueError("Unknown fruit in that list.")
    await i.response.defer(ephemeral=True)
    for item in ids:
        for a in sql("SELECT uid FROM alerts WHERE item=? AND kind='stock'", item):
            await dm(a["uid"], f"{ITEMS[item]['name']} reported in {'Mirage' if mirage else 'Normal'} stock.")
    await i.followup.send("Subscribers notified.", ephemeral=True)


def market_iq(uid, rows):
    """Share of trades at least 14 days old where what this trader received is now worth more."""
    wins = scored = 0
    for m in sql("SELECT * FROM matches WHERE state='done' AND ts<? AND (a=? OR b=?)",
                 (now() - timedelta(days=14)).isoformat(), uid, uid):
        give, get = json.loads(m["a_gives"]), json.loads(m["b_gives"])
        if uid == m["b"]:
            give, get = get, give
        pct = predictor.evaluate_trade(give, get, rows)["today"]["pct"]
        if pct is not None:
            scored, wins = scored + 1, wins + (pct > 0)
    return f"{round(100 * wins / scored)}% of {scored}" if scored >= 3 else "not enough trades yet"


@bot.tree.command(description="Your reputation and Market IQ")
async def profile(i: discord.Interaction):
    await i.response.defer(ephemeral=True)
    u = require_verified(i.user.id)
    await i.followup.send(f"Reputation XP: {u['xp']}\nMarket IQ: {market_iq(i.user.id, (await market())['items'])}",
                          ephemeral=True)


@bot.tree.command(name="forget-me", description="Delete your link, listings and alerts from this bot")
async def forget(i: discord.Interaction):
    await cancel_posts.callback(i)
    for table in ("users", "alerts"):
        sql(f"DELETE FROM {table} WHERE uid=?", i.user.id)
    sql("DELETE FROM matches WHERE a=? OR b=?", i.user.id, i.user.id)
    await i.followup.send("Deleted. Recorded trades stay in the public data under anonymous codes.", ephemeral=True)


@tasks.loop(time=time(12, 0, tzinfo=timezone.utc))        # 20:00 Singapore
async def digest():
    channel = bot.get_channel(int(os.getenv("DIGEST_CHANNEL_ID", "0")))
    if now().weekday() != 6 or not channel:
        return
    try:
        rows = (await market())["items"]
        since = (now() - timedelta(days=7)).date().isoformat()
        first = {}
        for r in csv.DictReader(io.StringIO(await bot.store.read("data/history.csv"))):
            if r["date"] >= since:
                first.setdefault(r["item"], float(r["close"]))
        moves = sorted((100 * (rows[k]["fair"] / v - 1), k) for k, v in first.items()
                       if v and rows.get(k, {}).get("source") == "settled_trades")
        fmt = lambda xs: "\n".join(f"{ITEMS[k]['name']} {p:+.1f}%" for p, k in xs) or "No data"
        e = discord.Embed(title="Market Wrapped")
        e.add_field(name="Top gainers", value=fmt([m for m in reversed(moves) if m[0] > 0][:5]))
        e.add_field(name="Biggest drops", value=fmt([m for m in moves if m[0] < 0][:5]))
        risky = [r["name"] for r in rows.values() if any(f["code"] == "rerun_risk" for f in r.get("flags", []))]
        e.add_field(name="Rerun risk", value=", ".join(risky)[:1000] or "None flagged", inline=False)
        top = sql("SELECT uid,xp FROM users WHERE xp>0 ORDER BY xp DESC LIMIT 5")
        e.add_field(name="Top verified traders",
                    value="\n".join(f"<@{u['uid']}> {u['xp']} XP" for u in top) or "None yet", inline=False)
        await channel.send(embed=e)
    except Exception:
        log.exception("digest failed")


@check_alerts.before_loop
@digest.before_loop
async def wait_ready():
    await bot.wait_until_ready()


def main():
    logging.basicConfig(level=logging.INFO)
    missing = [k for k in ("DISCORD_TOKEN", "GITHUB_TOKEN", "GITHUB_REPO", "ID_SALT", "TRADE_CHANNEL_ID")
               if not os.getenv(k)]
    if missing or len(os.getenv("ID_SALT", "")) < 32:
        sys.exit(f"Set {', '.join(missing) or 'ID_SALT to at least 32 random characters'}.")
    bot.run(os.environ["DISCORD_TOKEN"], log_handler=None)


if __name__ == "__main__":
    main()
