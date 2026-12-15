import json, os, sys, time
import requests

# Gives every song uploaded by upload_audio.py permission in BOTH games.
# Runs after each upload and again every hour, because Roblox can take a while to review a song.
# Results are kept in permissions.json, so finished songs are not sent again.
# This permission is permanent (Roblox has no way to take it back).

GAMES = {
    "1441101830": "City Thailand 2 (main)",
    "10788153769": "City Thailand 2 (backup)",
}
LOG_FILES = ["asset_ids.json", "ignored_asset_ids.json"]
STATE_FILE = "permissions.json"
BATCH = 25
PERMISSIONS_URL = "https://apis.roblox.com/asset-permissions-api/v1/assets/permissions"
ASSET_URL = "https://apis.roblox.com/assets/v1/assets/{}"

API_KEY = os.getenv("ROBLOX_API_KEY")


def load(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def call(method, url, **kwargs):
    """Returns (status, json). Waits and tries again when Roblox is busy."""
    for attempt in range(5):
        try:
            res = requests.request(method, url, headers={"x-api-key": API_KEY}, timeout=40, **kwargs)
        except requests.RequestException as e:
            print(f"Connection problem: {type(e).__name__}")
            time.sleep(5 * (attempt + 1))
            continue
        if res.status_code == 429 or res.status_code >= 500:
            time.sleep(10 * (attempt + 1))
            continue
        try:
            return res.status_code, res.json()
        except ValueError:
            return res.status_code, {}
    return 0, {}


def grant(ids, universe):
    """Returns { id: "ok" or the error code }, and a message if Roblox refused the whole request."""
    status, data = call("PATCH", PERMISSIONS_URL, json={
        "subjectType": "Universe",
        "subjectId": universe,
        "action": "Use",
        "requests": [{"assetId": int(i)} for i in ids],
    })
    if status != 200:
        return {}, f"HTTP {status} {json.dumps(data)[:300]}"
    result = {str(i): "ok" for i in data.get("successAssetIds") or []}
    for err in data.get("errors") or []:
        result.setdefault(str(err.get("assetId")), err.get("code", "UnknownError"))
    return result, None


def is_rejected(asset_id):
    status, data = call("GET", ASSET_URL.format(asset_id))
    return status == 200 and (data.get("moderationResult") or {}).get("moderationState") == "Rejected"


def main():
    if not API_KEY:
        print("Error: ROBLOX_API_KEY environment variable is missing.")
        return 1

    ids = []
    for log_file in LOG_FILES:
        for asset_id in load(log_file).values():
            if str(asset_id).isdigit() and str(asset_id) not in ids:
                ids.append(str(asset_id))

    state = load(STATE_FILE)  # { universe: { id: "ok" / "rejected" / error } }
    rejected = {}
    problem = False
    for universe, name in GAMES.items():
        done = state.setdefault(universe, {})
        todo = [i for i in ids if done.get(i) not in ("ok", "rejected")]
        for n in range(0, len(todo), BATCH):
            batch = todo[n:n + BATCH]
            result, refused = grant(batch, universe)
            if refused:
                print(f"::error::{name}: Roblox refused: {refused}")
                problem = True
                break
            for asset_id in batch:
                answer = result.get(asset_id, "NoAnswer")
                if answer != "ok":
                    if asset_id not in rejected:
                        rejected[asset_id] = is_rejected(asset_id)
                    if rejected[asset_id]:
                        answer = "rejected"
                done[asset_id] = answer
            time.sleep(1)
        values = [done.get(i) for i in ids]
        waiting = {i: done.get(i) for i in ids if done.get(i) not in ("ok", "rejected")}
        print(f"{name}: {values.count('ok')} ok, {values.count('rejected')} rejected by Roblox, {len(waiting)} waiting")
        for asset_id, why in list(waiting.items())[:10]:
            print(f"  waiting {asset_id}: {why}")

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
