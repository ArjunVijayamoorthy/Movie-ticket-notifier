# /// script
# dependencies = [
#     "playwright",
#     "requests",
# ]
# ///

import json
import os
import re
import time
from datetime import datetime
import requests
from playwright.sync_api import sync_playwright

# ==========================================
# 0. WATCH CONFIGURATION
# ==========================================

DEFAULT_WATCHES = [
    {
        "name": "Dune: Part Three (IMAX 2D - Chennai, Dec 21 onward)",
        "url": "https://in.bookmyshow.com/movies/chennai/dune-part-three-imax-2d/buytickets/ET00526290/20261216",
        "min_date": "20261221",
        "theatre_filter": "",
        "time_filter": "",
    },
    {
        "name": "Dune: Part Three (Cinepolis BSR Mall)",
        "url": "https://in.bookmyshow.com/movies/chennai/dune-part-three/buytickets/ET00491771/20261216",
        "min_date": "",
        "theatre_filter": "BSR Mall",
        "time_filter": "",
    },
]

# ==========================================
# 1. HELPER FUNCTIONS FOR NOTIFICATIONS
# ==========================================

def send_telegram_notification(text: str):
    """Sends HTML formatted notifications to your Telegram chat."""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        print("⚠️ Telegram secrets missing. Skipping Telegram notification.")
        return

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }

    try:
        response = requests.post(
            url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10
        )
        if response.status_code == 200:
            print("⚡ Telegram alert sent successfully!")
        else:
            print(f"❌ Telegram API Error: {response.status_code} {response.text}")
    except Exception as e:
        print(f"❌ Failed to send Telegram notification: {e}")


# ==========================================
# 2. BOOKMYSHOW DATA SCRAPING & PARSING
# ==========================================

def parse_bms_url(url: str):
    """Extracts Event Code and Region Code from the BMS URL."""
    match_event = re.search(r'(ET\d+)', url)
    event_code = match_event.group(1) if match_event else None

    region_code = "CHEN"  # Default to Chennai
    parts = url.lower().split('/')
    if "movies" in parts:
        idx = parts.index("movies")
        if idx + 1 < len(parts):
            extracted = parts[idx + 1].upper()
            city_map = {
                "CHENNAI": "CHEN",
                "BANGALORE": "BANG",
                "BENGALURU": "BANG",
                "MUMBAI": "MUMB",
                "DELHI-NCR": "NCR",
                "HYDERABAD": "HYD"
            }
            region_code = city_map.get(extracted, extracted[:4])

    return event_code, region_code


def fetch_all_watches_playwright(watches: list, all_dates: list):
    """Uses a single Headless Chromium session to check all configured watches."""
    all_shows = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-infobars"
            ]
        )

        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 720},
            locale="en-US"
        )

        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        init_url = watches[0]["url"]
        print(f"🌐 Opening BookMyShow page to establish session tokens: {init_url}")
        try:
            page.goto(init_url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(3)
            print("✅ Browser session initialized.")
        except Exception as e:
            print(f"⚠️ Page navigation warning: {e}")

        for watch in watches:
            bms_url = watch["url"]
            min_date = watch.get("min_date", "").strip()
            theatre_filter = watch.get("theatre_filter", "").strip()
            time_filter = watch.get("time_filter", "").strip()
            event_code, region_code = parse_bms_url(bms_url)

            dates = [d for d in all_dates if not min_date or d >= min_date]
            print(f"\n🎬 Checking: {watch['name']}")
            print(f"   Event: {event_code} | Region: {region_code} | Dates ({len(dates)}): {dates[0] if dates else 'none'}..{dates[-1] if dates else 'none'} | Theatre: '{theatre_filter}'")

            for idx, date_str in enumerate(dates):
                if idx > 0:
                    time.sleep(1.0)

                api_url = f"https://in.bookmyshow.com/serv/getData?cmd=GETSHOWTIMESBYEVENTANDDATE&f=json&dc={date_str}&vc={region_code}&eid={event_code}"

                try:
                    response = context.request.get(
                        api_url,
                        headers={
                            "Accept": "application/json, text/plain, */*",
                            "Referer": bms_url,
                            "X-Requested-With": "XMLHttpRequest",
                            "Sec-Fetch-Dest": "empty",
                            "Sec-Fetch-Mode": "cors",
                            "Sec-Fetch-Site": "same-origin"
                        }
                    )

                    status = response.status
                    raw_response = response.text().strip()

                    if status != 200:
                        print(f"   ❌ [{date_str}]: HTTP {status}")
                        continue

                    if not (raw_response.startswith("{") or raw_response.startswith("[")):
                        preview = raw_response[:120].replace('\n', ' ')
                        print(f"   ⚠️ [{date_str}]: Non-JSON (Status {status}): {preview}")
                        continue

                    data = json.loads(raw_response)

                    venues = []
                    if isinstance(data, dict):
                        if "BookMyShow" in data and "arrVenue" in data["BookMyShow"]:
                            venues = data["BookMyShow"]["arrVenue"]
                        elif "arrVenue" in data:
                            venues = data["arrVenue"]

                    print(f"   DEBUG [{date_str}]: Retrieved {len(venues)} venues.")

                    for venue in venues:
                        venue_name = venue.get("VenueName", "")

                        if theatre_filter and not any(t.strip().lower() in venue_name.lower() for t in theatre_filter.split(',')):
                            continue

                        for show in venue.get("ShowTimes", []):
                            show_time = show.get("ShowTime", "")

                            if time_filter:
                                hour = int(show.get("ShowTimeCode", "0")[:2]) if show.get("ShowTimeCode") else 12
                                match_time = False
                                for t_cond in time_filter.split(','):
                                    t_cond = t_cond.strip().lower()
                                    if t_cond == "morning" and 6 <= hour < 12: match_time = True
                                    elif t_cond == "afternoon" and 12 <= hour < 16: match_time = True
                                    elif t_cond == "evening" and 16 <= hour < 19: match_time = True
                                    elif t_cond == "night" and (19 <= hour <= 24 or hour < 6): match_time = True
                                if not match_time:
                                    continue

                            categories = [cat.get("Price", "") for cat in show.get("Categories", [])]
                            price_info = f"₹{categories[0]}" if categories else ""

                            all_shows.append({
                                "id": f"{event_code}_{venue_name}_{date_str}_{show_time}",
                                "watch_name": watch["name"],
                                "url": bms_url,
                                "event_code": event_code,
                                "venue": venue_name,
                                "date": date_str,
                                "time": show_time,
                                "price": price_info,
                                "status": show.get("ShowBookingOptions", "Available")
                            })

                except Exception as e:
                    print(f"   ❌ Exception on date {date_str}: {e}")

        browser.close()

    return all_shows


# ==========================================
# 3. STATE MANAGEMENT & MAIN LOGIC
# ==========================================

def load_state(filename="bms_state.json"):
    if os.path.exists(filename):
        try:
            with open(filename, "r") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_state(state, filename="bms_state.json"):
    with open(filename, "w") as f:
        json.dump(state, f, indent=2)


def main():
    dates_var = os.getenv("BMS_DATES", "")
    all_dates = [d.strip() for d in dates_var.split(",") if d.strip()]
    if not all_dates:
        print("❌ BMS_DATES variable missing. Exiting.")
        return

    watches = DEFAULT_WATCHES
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] BMS Ticket Checker ({len(watches)} watches)")

    current_shows = fetch_all_watches_playwright(watches, all_dates)
    previous_state = load_state()

    current_state = {show["id"]: show for show in current_shows}

    new_shows = []
    for show_id, show in current_state.items():
        if show_id not in previous_state or previous_state[show_id].get("status") != show["status"]:
            new_shows.append(show)

    save_state(current_state)

    if new_shows:
        grouped = {}
        for show in new_shows:
            key = (show["watch_name"], show["url"])
            grouped.setdefault(key, {}).setdefault(show["venue"], []).append(f"{show['time']} ({show['date']})")

        sections = []
        for (watch_name, url), venues in grouped.items():
            venue_lines = [f"🏛️ <b>{v}</b>\n    🕒 {', '.join(times)}" for v, times in venues.items()]
            sections.append(
                f"🎬 <b>{watch_name}</b>\n"
                + "\n".join(venue_lines)
                + f"\n🔗 <a href='{url}'>Book on BookMyShow</a>"
            )

        message = "<b>🚨 BOOKMYSHOW ALERT: NEW SHOWS DETECTED!</b>\n\n" + "\n\n".join(sections)
        send_telegram_notification(message)
    elif current_shows:
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {len(current_shows)} shows active, no new changes. Skipping Telegram alert.")
    else:
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] No showtimes available for monitored dates. Telegram alert skipped.")


if __name__ == "__main__":
    main()
