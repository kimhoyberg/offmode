"""Henter aktiekurser og bygger aktier/index.html.

En kurs gemmes kun sammen med det tidspunkt, børsen selv har sat den.
Fejler en hentning, beholdes den forrige kurs og dens tid, så siden
aldrig viser en gammel kurs som ny.
"""
import csv
import io
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "aktier" / "aktier.json"
DATA = ROOT / "aktier" / "kurser.json"
TEMPLATE = ROOT / "aktier" / "_skabelon.html"
PAGE = ROOT / "aktier" / "index.html"

CPH = ZoneInfo("Europe/Copenhagen")
MONTHS = ["januar", "februar", "marts", "april", "maj", "juni", "juli",
          "august", "september", "oktober", "november", "december"]
STALE_ROW = timedelta(days=3)   # en række markeres, hvis den er så meget ældre end den nyeste
STALE_PAGE = timedelta(days=4)  # hele siden markeres, hvis den nyeste kurs er så gammel
UA = {"User-Agent": "Mozilla/5.0 (kimhoyberg.com aktier)"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8")


def from_yahoo(symbol):
    d = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1d&interval=1d"))
    m = d["chart"]["result"][0]["meta"]
    return float(m["regularMarketPrice"]), m["currency"], datetime.fromtimestamp(m["regularMarketTime"], timezone.utc)


def from_stooq(symbol):
    rows = list(csv.DictReader(io.StringIO(get(f"https://stooq.com/q/l/?s={symbol}&f=sd2t2c&h&e=csv"))))
    r = rows[0]
    if r.get("Close") in (None, "", "N/D"):
        raise ValueError("ingen kurs")
    # Stooq angiver tid i Warszawa-tid
    t = datetime.strptime(f'{r["Date"]} {r["Time"]}', "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Europe/Warsaw"))
    return float(r["Close"]), None, t.astimezone(timezone.utc)


def fetch(stock):
    for source, symbol in (("yahoo", stock["yahoo"]), ("stooq", stock["stooq"])):
        try:
            price, currency, t = (from_yahoo if source == "yahoo" else from_stooq)(symbol)
            if currency and currency != stock["currency"]:
                raise ValueError(f"forkert valuta: {currency}")
            return {"price": price, "currency": stock["currency"], "time": t.isoformat(), "source": source}
        except Exception as e:  # noqa: BLE001 - én kilde må fejle, så prøves den næste
            print(f"{stock['ticker']}: {source} fejlede ({e})")
    return None


def num(x):
    s = f"{x:,.2f}" if x != int(x) else f"{int(x):,}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")


def when(t, short=False):
    t = t.astimezone(CPH)
    if short:
        return f"{t.day}. {MONTHS[t.month - 1][:3]}."
    return f"{t.day}. {MONTHS[t.month - 1]} {t.year}, {t:%H.%M}"


def render(stocks, data, now):
    times = {s["ticker"]: datetime.fromisoformat(data[s["ticker"]]["time"]) for s in stocks if s["ticker"] in data}
    newest = max(times.values(), default=None)
    rows, below = [], False
    for s in sorted(stocks, key=lambda s: s["ticker"]):
        d = data.get(s["ticker"])
        target = f'{num(s["target"])} {s["currency"]}'
        ticker = s["ticker"]
        if not d:
            price = "–"
        else:
            price = f'{num(d["price"])} {d["currency"]}'
            if newest - times[s["ticker"]] > STALE_ROW:
                price += f' ({when(times[s["ticker"]], short=True)})'
            if d["price"] <= s["target"]:
                ticker += " •"
                below = True
        rows.append(f'      <span>{ticker}</span><span>{price}</span><span>{target}</span>')

    if newest is None:
        status = "Kurserne er ikke hentet endnu."
    elif now - newest > STALE_PAGE:
        status = f"Kurserne er ikke opdateret siden {when(newest)}."
    else:
        fresh = [t for t in times.values() if newest - t <= STALE_ROW]
        status = f"{when(min(fresh))}."

    html = TEMPLATE.read_text(encoding="utf-8")
    if below:
        status += "<br>• Kursen er under target."
    html = html.replace("{{rows}}", "\n".join(rows)).replace("{{status}}", status)
    PAGE.write_text(html, encoding="utf-8")


def main():
    stocks = json.loads(CONFIG.read_text(encoding="utf-8"))
    data = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
    fetched = 0
    for s in stocks:
        new = fetch(s)
        fetched += new is not None
        old = data.get(s["ticker"])
        if new and (not old or new["time"] >= old["time"]):
            data[s["ticker"]] = new
    data = {s["ticker"]: data[s["ticker"]] for s in stocks if s["ticker"] in data}
    DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    render(stocks, data, datetime.now(timezone.utc))
    print(f"Hentet {fetched} af {len(stocks)} kurser.")
    if fetched == 0:
        raise SystemExit("Ingen kurser kunne hentes.")


if __name__ == "__main__":
    main()
