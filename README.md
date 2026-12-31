# DOOM CTF

A deliberately vulnerable shop with a sign-in/sign-up gate and an mission dashboard holding 15 flags. **Run it only on your own machine or an isolated VM. Never host it online or remove the localhost check.**

## Setup (Ubuntu, Debian, Kali)

```bash
sudo apt update && sudo apt install -y docker.io python3-venv
sudo docker run -d --name vulnmongo -p 127.0.0.1:27017:27017 mongo:8.0
python3 -m venv venv && source venv/bin/activate
pip install flask pymongo
python3 doom.py
```

If the container already exists, use `sudo docker start vulnmongo`.

Open http://localhost:5000. Sign up for your own account, or sign in as `alice` / `alice123`.

The dashboard header shows **v2.0**. If you do not see that, an older copy is still running.

## How to play

1. Sign up, then sign in to reach **Mission Control**: 15 missions.
2. Use "open target" and the card's description to find the weakness. A successful exploit shows a `FLAG{...}`.
3. Submit the flag on its card, or in the dashboard console (type `help`). A right flag takes you to "BOOM! Cracked it. Take a bow, hacker.", a wrong one to a "Hack it till you crack it!!!!!" page with a consolation game.

Easy, Medium and Hard missions are worth 100, 200 and 300 points. A paid hint costs 50. Progress and the leaderboard are per account.

The app only accepts connections from this machine, so "multiplayer" means several accounts on one computer. The command injection, SSRF and file upload missions are simulated: nothing is executed, fetched or saved.

Keep the `static` folder next to `doom.py`.

Useful tools: browser developer tools, Burp Suite or another HTTP proxy, `flask-unsign`.

Players should not read `doom.py` or `ANSWERS.md` before attempting the missions.

## Reset progress

```bash
sudo docker exec vulnmongo mongosh --eval 'db.getSiblingDB("doom_ctf").dropDatabase()'
```

Then restart the app and clear your browser cookies.
