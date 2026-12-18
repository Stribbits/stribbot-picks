import argparse
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://guest.api.arcadia.pinnacle.com/0.1/leagues/1456/matchups"
SITE = "https://www.pinnacle.com/en/hockey/nhl/"
LEAGUE_URL = SITE + "matchups/"

TEAMS = {
    "ANA": "Anaheim Ducks", "BOS": "Boston Bruins", "BUF": "Buffalo Sabres", "CAR": "Carolina Hurricanes",
    "CBJ": "Columbus Blue Jackets", "CGY": "Calgary Flames", "CHI": "Chicago Blackhawks", "COL": "Colorado Avalanche",
    "DAL": "Dallas Stars", "DET": "Detroit Red Wings", "EDM": "Edmonton Oilers", "FLA": "Florida Panthers",
    "LAK": "Los Angeles Kings", "LA": "Los Angeles Kings", "MIN": "Minnesota Wild", "MTL": "Montreal Canadiens",
    "NJD": "New Jersey Devils", "NJ": "New Jersey Devils", "NSH": "Nashville Predators", "NYI": "New York Islanders",
    "NYR": "New York Rangers", "OTT": "Ottawa Senators", "PHI": "Philadelphia Flyers", "PIT": "Pittsburgh Penguins",
    "SEA": "Seattle Kraken", "SJS": "San Jose Sharks", "SJ": "San Jose Sharks", "STL": "St. Louis Blues",
    "TBL": "Tampa Bay Lightning", "TB": "Tampa Bay Lightning", "TOR": "Toronto Maple Leafs", "UTA": "Utah Mammoth",
    "VAN": "Vancouver Canucks", "VGK": "Vegas Golden Knights", "WPG": "Winnipeg Jets", "WSH": "Washington Capitals",
}


def norm(name):
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def fetch_matchups():
    req = urllib.request.Request(API, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def games_from(data):
    games = []
    for m in data:
        if m.get("type") != "matchup" or m.get("parent") or m.get("units") not in (None, "Regular"):
            continue
        names = [p.get("name", "") for p in m.get("participants", [])]
        if len(names) != 2:
            continue
        games.append({"id": m["id"], "start": m.get("startTime"), "names": names,
                      "keys": {norm(n) for n in names}})
    return games


def parse_time(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def teams_of(item):
    track = item.get("track") or {}
    away, home = track.get("away"), track.get("home")
    if not (away and home):
        m = re.match(r"\s*([A-Z]{2,3})\s*@\s*([A-Z]{2,3})\s*$", str(item.get("game", "")))
        if not m:
            return None
        away, home = m.group(1), m.group(2)
    if away not in TEAMS or home not in TEAMS:
        return None
    return TEAMS[away], TEAMS[home]


def anchor_of(item):
    track = item.get("track") or {}
    kind = str(item.get("bet_type", ""))
    if track.get("type") == "player" or re.match(r"(points|assists|goals|shots|saves)_", kind):
        return "#player-props"
    return "#period:0"


def find_game(games, item, fallback_start=None):
    pair = teams_of(item)
    if not pair:
        return None
    want = {norm(pair[0]), norm(pair[1])}
    start = parse_time(item.get("start_utc") or fallback_start)
    best = None
    for g in games:
        if g["keys"] != want:
            continue
        gap = abs((parse_time(g["start"]) - start).total_seconds()) if start and parse_time(g["start"]) else 0
        if gap > 18 * 3600:
            continue
        if best is None or gap < best[0]:
            best = (gap, g)
    return best[1] if best else None


def url_for(game, item):
    return f"{SITE}{slug(game['names'][0])}-vs-{slug(game['names'][1])}/{game['id']}/{anchor_of(item)}"


def link(item, games, force, fallback_start=None):
    if item.get("pinnacle_url") and not force:
        return "kept"
    game = find_game(games, item, fallback_start)
    item["pinnacle_url"] = url_for(game, item) if game else LEAGUE_URL
    return "game" if game else "league"


def main():
    ap = argparse.ArgumentParser(description="Add read-only Pinnacle event links (pinnacle_url) to card.json bets")
    ap.add_argument("card", nargs="?", default=str(Path(__file__).resolve().parent.parent / "data" / "card.json"))
    ap.add_argument("--force", action="store_true", help="replace links that are already there")
    ap.add_argument("--matchups", help="read Pinnacle matchups from this JSON file instead of the web")
    args = ap.parse_args()
    path = Path(args.card)
    raw = path.read_bytes()
    card = json.loads(raw.decode("utf-8-sig"))
    try:
        data = json.loads(Path(args.matchups).read_text(encoding="utf-8")) if args.matchups else fetch_matchups()
        games = games_from(data)
    except Exception as exc:
        print(f"Could not read Pinnacle matchups ({exc}); using the NHL page for missing links", file=sys.stderr)
        games = []
    starts = {b.get("game"): b.get("start_utc") for b in card.get("bets") or [] if b.get("start_utc")}
    counts = {"game": 0, "league": 0, "kept": 0}
    for bet in card.get("bets") or []:
        counts[link(bet, games, args.force)] += 1
    for parlay in card.get("parlays") or []:
        for leg in parlay.get("legs") or []:
            counts[link(leg, games, args.force, starts.get(leg.get("game")))] += 1
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = json.dumps(card, indent=1, ensure_ascii=False).replace("\n", newline) + newline
    path.write_bytes(text.encode("utf-8"))
    print(f"Pinnacle links: {counts['game']} exact game, {counts['league']} NHL page fallback, {counts['kept']} kept")


if __name__ == "__main__":
    main()
