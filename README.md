# Blox Fruits Oracle: beginner setup guide

Unofficial fan project. Not affiliated with Roblox or Gamer Robot.

## Start here

You are setting up three things that share one GitHub repository (an online project folder):

1. **Website**: shows prices. GitHub hosts it.
2. **Price engine**: calculates prices every 2 hours. GitHub runs it.
3. **Discord bot**: records trades. A small Linux server at Oracle runs it.

```
Discord users -> bot (Oracle) -> discord_trades.json (GitHub)
                                        |
                              engine (every 2 hours)
                                        |
                    market_data.json + history.csv -> website
```

Do the parts **in order**. Each step ends with **You should see**. If you don't, stop and fix it before going on.

### Words used here

| Word | Meaning |
|---|---|
| Terminal | A window where you type commands. On Windows use **PowerShell** |
| Run a command | Paste it into the terminal and press Enter. Run one line at a time |
| Repo | Your project folder on GitHub |
| VM | A rented computer in Oracle's data centre |
| Token | A password for a program. Never share it |

### Collect these as you go

Keep them in a password manager, not in the project folder.

| Value | From |
|---|---|
| GitHub username | Part 1 |
| GitHub token | Part 2 |
| Discord bot token | Part 3 |
| Trading channel ID | Part 3 |
| VM public IP and SSH key file | Part 4 |
| ID salt | Part 4 |

### Before you spend time

- Oracle asks for a payment card. Use only items labelled **Always Free-eligible**.
- Oracle's free Arm allowance is 2 OCPUs and 12 GB in total. This guide uses 1 and 6.
- Oracle may reclaim a free VM that sits idle for 7 days, and a quiet bot can look idle. Keep backups.
- A public repo is visible to everyone, including anonymised trade records.
- Website menus change. If a button name differs slightly, look for the closest one.

---

## Part 1. GitHub and the website

### 1.1 Make a GitHub account

Sign up at https://github.com, verify your email, and note your **username**.

### 1.2 Install Git and GitHub CLI

**Windows:** press the Windows key, type `PowerShell`, open it, then run:

```powershell
winget install --id Git.Git -e
winget install --id GitHub.cli -e
```

**macOS:** install [Homebrew](https://brew.sh), then run `brew install git gh`.

**Close the terminal and open a new one**, then check:

```bash
git --version
gh --version
```

**You should see** two version numbers. "Not recognized" means you need to reopen the terminal or reinstall.

### 1.3 Unzip the project

Download `blox-fruits-oracle-full.zip` into your **Downloads** folder.

**Windows:**

```powershell
cd $HOME\Downloads
Expand-Archive blox-fruits-oracle-full.zip -DestinationPath .
cd blox-fruits-oracle
dir
```

**macOS:**

```bash
cd ~/Downloads
unzip blox-fruits-oracle-full.zip
cd blox-fruits-oracle
ls -a
```

**You should see** `index.html`, `app.js`, `styles.css`, `README.md` and the folders `bot`, `data`, `engine`. Every later "on your computer" command is run **inside this folder**.

### 1.4 Protect private files

This stops passwords and the bot's database from being uploaded.

**Windows:**

```powershell
".env","*.db","__pycache__/",".venv/" | Set-Content -Encoding ascii .gitignore
```

**macOS:**

```bash
printf '.env\n*.db\n__pycache__/\n.venv/\n' > .gitignore
```

### 1.5 Log in from the terminal

```bash
gh auth login -s workflow
```

Choose **GitHub.com**, then **HTTPS**, then **Yes**, then **Login with a web browser**. Copy the code shown, press Enter, and paste it in the browser.

**You should see** `Logged in as YOUR_USERNAME`.

### 1.6 Upload the project

Replace `YOUR_USERNAME` in both places.

```bash
git config --global user.name "YOUR_USERNAME"
git config --global user.email "YOUR_USERNAME@users.noreply.github.com"
git init -b main
git add .
git commit -m "Initial upload"
gh repo create blox-fruits-oracle --public --source=. --push
```

**You should see** a link to your new repo. Open it. Check that `index.html` is at the top level and that `.github/workflows/update_market.yml` exists. Don't use drag-and-drop upload, which can miss the `.github` folder.

### 1.7 Let GitHub save results

1. In your repo, click **Settings** (the repo's tab, not your account's).
2. Left menu: **Actions → General**.
3. Scroll to **Workflow permissions**.
4. Select **Read and write permissions**, then **Save**.

### 1.8 Turn on the website

1. Still in **Settings**, click **Pages**.
2. **Source**: *Deploy from a branch*.
3. **Branch**: `main`, folder `/ (root)`, then **Save**.
4. Wait a few minutes and reload. GitHub shows your address.

**You should see** the site at `https://YOUR_USERNAME.github.io/blox-fruits-oracle/` with "Could not load market data". That is expected for now.

### 1.9 Run the price engine once

1. Click the **Actions** tab. If asked, enable workflows.
2. Click **Update market** on the left.
3. Click **Run workflow**, then the green **Run workflow** button.
4. Refresh until there is a green tick.

**You should see** `market_data.json` and `history.csv` in the `data` folder, and the website showing three priced permanent fruits. Other items show "–" until real trades exist.

If it is red, click the run, then the job, and read the first red line. A `403` means step 1.7 wasn't saved.

Then bring the new files to your computer:

```bash
git pull
```

---

## Part 2. Tokens

### 2.1 GitHub token for the bot (required)

1. Click your **profile picture** → **Settings**.
2. At the bottom left: **Developer settings**.
3. **Personal access tokens → Fine-grained tokens → Generate new token**.
4. **Name**: `oracle-bot`. **Expiration**: choose a date and add a calendar reminder.
5. **Repository access**: **Only select repositories** → `blox-fruits-oracle`.
6. **Permissions → Repository permissions → Contents**: **Read and write**. Add nothing else.
7. **Generate token** and copy it now. It is shown once.

### 2.2 YouTube key (optional, skip it)

Nothing in the current code uses YouTube. If you want one for later: at https://console.cloud.google.com create a project, then **APIs & Services → Library → YouTube Data API v3 → Enable**, then **Credentials → Create credentials → API key**, and restrict the key to that API.

### 2.3 GitHub Actions secrets (optional, skip it)

The engine needs no secrets, and the bot can't read them. To store a YouTube key for later: repo **Settings → Secrets and variables → Actions → New repository secret**, name it `YOUTUBE_API_KEY`, paste, **Add secret**.

---

## Part 3. Discord

### 3.1 Create the bot

1. Open https://discord.com/developers/applications and log in.
2. **New Application**, give it a name, accept the terms, **Create**.
3. Left menu: **Bot**.
4. Under **Privileged Gateway Intents**, turn on **Message Content Intent**, then **Save Changes**.
5. Leave **Server Members Intent** off. The bot doesn't use it.
6. Click **Reset Token**, then copy it. This is your **bot token**.

### 3.2 Add it to your server

1. Left menu: **OAuth2**, then find **URL Generator**.
2. Under **Scopes** tick `bot` and `applications.commands`.
3. Under **Bot Permissions** tick:
   - View Channels
   - Send Messages
   - Send Messages in Threads
   - Create Private Threads
   - Manage Messages
   - Embed Links
   - Attach Files
   - Read Message History
4. Copy the **Generated URL** at the bottom, open it, pick your server, **Authorise**.

**You should see** the bot in your member list, offline. It comes online in Part 4.

### 3.3 Set up channels

1. Create a text channel `trading`.
2. **Edit channel → Permissions**: members can view it and send messages in threads. Add the bot's role with the permissions from 3.2.
3. Give trusted moderators **Manage Threads** there, so they can see private trade threads.
4. In Discord: **User Settings → Advanced → Developer Mode** on.
5. Right-click `trading` → **Copy Channel ID**. Save it.
6. Optional: make `grade-my-trade` and `market-news` and copy their IDs too.
7. Pin a privacy notice:

> This bot stores your Discord ID, linked Roblox ID, listings and alerts on our server. Public data shows only anonymous codes. /forget-me deletes your link, listings and alerts. Recorded trades stay, anonymised.

---

## Part 4. Oracle server

### 4.1 Sign up

1. Go to https://www.oracle.com/cloud/free/ and start for free.
2. For **Home Region** choose **Singapore (ap-singapore-1)**, not Singapore West. Always Free computers are created in your home region.
3. Verify email, phone and card. Wait for the account to be ready.

### 4.2 Create the VM

1. In the console, open the menu (☰) → **Compute → Instances → Create instance**.
2. **Name**: `oracle-bot`.
3. **Image**: **Change image** → **Ubuntu** → **Canonical Ubuntu 24.04**.
4. **Shape**: **Change shape** → **Ampere** → **VM.Standard.A1.Flex** → **1** OCPU, **6** GB.
5. **Networking**: create a new virtual cloud network and public subnet, and **assign a public IPv4 address**.
6. **SSH keys**: **Generate a key pair** → **Save private key**. You can't download it later.
7. **Create**. Wait for **Running**, then copy the **Public IP address**.

**"Out of capacity"?** Try again later, or choose the AMD shape **VM.Standard.E2.1.Micro** and do the swap step in 4.4.

**Firewall:** change nothing. The bot only connects outward, and SSH (port 22) is already open.

### 4.3 Connect to the VM

Your key is in Downloads with a name like `ssh-key-2026-12-25.key`. Use the real name below.

**Windows:**

```powershell
cd $HOME\Downloads
icacls YOUR_KEY.key /inheritance:r /grant:r "$($env:USERNAME):(R)"
ssh -i YOUR_KEY.key ubuntu@YOUR_VM_IP
```

**macOS:**

```bash
cd ~/Downloads
chmod 400 YOUR_KEY.key
ssh -i YOUR_KEY.key ubuntu@YOUR_VM_IP
```

Type `yes` when asked about the fingerprint.

**You should see** a prompt like `ubuntu@oracle-bot:~$`. You are now typing **on the VM**. Type `exit` to leave.

- *Timed out*: check the IP and that the VM is Running.
- *Permission denied*: check the key file name and that the user is `ubuntu`.

### 4.4 Install the software (on the VM)

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git python3-venv python3-pip tesseract-ocr
```

If a coloured screen asks about restarting services, press Enter.

```bash
cd ~
git clone https://github.com/YOUR_USERNAME/blox-fruits-oracle.git
cd blox-fruits-oracle
python3 -m venv .venv
.venv/bin/pip install -r bot/requirements.txt
```

**You should see** `Successfully installed ...` near the end.

**Only for the 1 GB E2.1.Micro**, add extra memory:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 4.5 Give the bot its settings

Make a salt (a random secret that anonymises users):

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Copy the result and save it. **Never change it later**, or users lose their link to past trades.

```bash
nano .env
```

Paste this and replace the right-hand sides. No quotes, no spaces around `=`. In most Windows terminals, right-click pastes.

```ini
DISCORD_TOKEN=paste_bot_token
GITHUB_TOKEN=paste_github_token
GITHUB_REPO=YOUR_USERNAME/blox-fruits-oracle
GITHUB_BRANCH=main
ID_SALT=paste_salt
TRADE_CHANNEL_ID=paste_channel_id
# Optional. Remove the # to use.
#GRADE_CHANNEL_ID=
#DIGEST_CHANNEL_ID=
#ALLOWED_DOMAINS=
```

Save: **Ctrl+O**, **Enter**, then **Ctrl+X**. Then lock the file:

```bash
chmod 600 .env
```

### 4.6 Test the bot

```bash
set -a; source .env; set +a
.venv/bin/python bot/bot.py
```

**You should see** a line containing `connected to Gateway`, and the bot online in Discord. Press **Ctrl+C** to stop.

| Error | Fix |
|---|---|
| `Set ...` | That line in `.env` is missing or too short |
| `LoginFailure` | Wrong bot token. Reset it and paste again |
| `PrivilegedIntentsRequired` | Do step 3.1.4 |
| `401` or `404` from GitHub | Wrong token or `GITHUB_REPO` |

### 4.7 Keep it running all day

This makes a **service**: Linux starts the bot at boot and restarts it after a crash. Paste the whole block at once.

```bash
sudo tee /etc/systemd/system/oracle-bot.service > /dev/null <<'UNIT'
[Unit]
Description=Blox Fruits Oracle Discord bot
Wants=network-online.target
After=network-online.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/blox-fruits-oracle
EnvironmentFile=/home/ubuntu/blox-fruits-oracle/.env
ExecStart=/home/ubuntu/blox-fruits-oracle/.venv/bin/python bot/bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now oracle-bot
systemctl status oracle-bot --no-pager
```

**You should see** `active (running)`.

Now test a restart: run `sudo reboot`, wait two minutes, reconnect (4.3), and run the `status` line again.

To watch the logs (Ctrl+C to leave):

```bash
journalctl -u oracle-bot -f
```

---

## Part 5. Check everything together

You need **two real people**, each with their own Discord and Roblox account.

1. Both type `/verify` with their Roblox username. The bot replies with a few words.
2. Both paste those words into their Roblox profile's **About** box and save.
3. Both type `/verify-check`. **You should see** `Linked.`
4. If a player has reached the Third Sea but it isn't detected, a moderator checks and runs `/grant-third-sea`.
5. Person A: `/post-trade` with have `kitsune`, want `perm dragon`.
6. On GitHub, open `data/discord_trades.json`. **You should see** the listing.
7. Person B: `/post-trade` with have `perm dragon`, want `kitsune`. **You should see** a private thread.
8. Press **Cancel**. Never confirm a pretend trade, because it becomes price data.
9. Run **Update market** again (1.9). Open `data/market_data.json` and search for `"kitsune"`. If Person A is Third Sea verified with a Roblox account over 90 days old, its `ask` is `5000.0`.
10. Both run `/cancel-posts`, then run **Update market** once more.

The website can lag a few minutes because GitHub caches files.

---

## Part 6. Looking after it

**Back up the private database.** On the VM:

```bash
cd ~/blox-fruits-oracle
python3 -c "import sqlite3; sqlite3.connect('bot/oracle.db').backup(sqlite3.connect('/home/ubuntu/oracle-backup.db'))"
```

Then on your computer, from the Downloads folder:

```bash
scp -i YOUR_KEY.key ubuntu@YOUR_VM_IP:oracle-backup.db .
```

**Update the bot** after changing code. First, on your computer: `git pull`, `git add .`, `git commit -m "Change"`, `git push`. Then on the VM:

```bash
cd ~/blox-fruits-oracle && git pull
.venv/bin/pip install -r bot/requirements.txt
sudo systemctl restart oracle-bot
```

| Problem | Fix |
|---|---|
| Push mentions `workflow` scope | `gh auth refresh -s workflow`, then push |
| Push rejected as behind | `git pull --rebase`, then push |
| Slash commands missing | Wait, restart Discord, redo 3.2 with `applications.commands` |
| "Something went wrong" in Discord | On the VM: `journalctl -u oracle-bot -n 50` |
| No alert messages | The user must allow direct messages from the server |
| Schedule stopped | GitHub can pause inactive repos. Re-enable in **Actions** |
| Bot stopped saving after months | The GitHub token expired. Make a new one and edit `.env` |

## Not included yet

Nightly backup workflow, automatic dealer stock, YouTube or Reddit collectors, and value-site scraping. Forecasts are untested rules, so don't present them as accurate.
