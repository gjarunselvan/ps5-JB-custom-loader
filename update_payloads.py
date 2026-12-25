import hashlib
import json
import os
import re
import shutil
import urllib.error
import urllib.request
import zipfile
from urllib.parse import quote

REPO_NAME = "PS5 JB Custom Loader"
PAGES_BASE_URL = "https://gjarunselvan.github.io/ps5-JB-custom-loader/payloads"
PAYLOADS_DIR = "payloads"
PAYLOADS_JSON = "payloads.json"
TRACKED_REPOS_FILE = "tracked_repos.txt"


def slugify_id(text):
    slug = re.sub(r"[^a-z0-9._-]+", "-", text.strip().lower()).strip("-._")
    return slug or "payload"


def get_sha256(filepath):
    sha256_hash = hashlib.sha256()
    with open(filepath, "rb") as f:
        for byte_block in iter(lambda: f.read(65536), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest().lower()


def build_headers(url):
    headers = {"User-Agent": "ps5-JB-custom-loader-updater/1.0"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/vnd.github+json"
    return headers


def fetch_json(url):
    req = urllib.request.Request(url, headers=build_headers(url))
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def download_file(url, dest_path):
    req = urllib.request.Request(url, headers=build_headers(url))
    with urllib.request.urlopen(req, timeout=60) as response, open(dest_path, "wb") as out:
        shutil.copyfileobj(response, out)


def score_candidate(name):
    lower = name.lower()
    base = lower.rsplit("/", 1)[-1]

    if not (base.endswith(".elf") or base.endswith(".bin") or base.endswith(".zip")):
        return None

    has_ps5 = "ps5" in base
    has_ps4 = "ps4" in base
    # Skip PS4-only builds
    if has_ps4 and not has_ps5:
        return None

    score = 0
    if has_ps5:
        score += 100
    if base.endswith(".elf"):
        score += 30
    elif base.endswith(".bin"):
        score += 20
    elif base.endswith(".zip"):
        score += 10
    return score


def pick_best_asset(assets):
    ranked = []
    for asset in assets:
        name = asset.get("name", "")
        s = score_candidate(name)
        if s is not None:
            ranked.append((s, name.lower(), asset))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return ranked[0][2]


def pick_best_zip_member(names):
    ranked = []
    for member in names:
        if member.endswith("/"):
            continue
        base = member.rsplit("/", 1)[-1].lower()
        if not (base.endswith(".elf") or base.endswith(".bin")):
            continue
        has_ps5 = "ps5" in base
        has_ps4 = "ps4" in base
        if has_ps4 and not has_ps5:
            continue
        score = (100 if has_ps5 else 0) + (30 if base.endswith(".elf") else 20)
        ranked.append((score, base, member))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return ranked[0][2]


def parse_tracked_url(raw_url):
    cleaned = raw_url.strip().rstrip("/")
    parts = cleaned.split("/")
    if len(parts) < 5:
        return None

    host = parts[2].lower()
    owner = parts[3]
    repo = parts[4].removesuffix(".git")

    if "github.com" in host:
        return {
            "owner": owner,
            "repo": repo,
            "api_url": f"https://api.github.com/repos/{owner}/{repo}/releases/latest",
            "source_link": f"https://github.com/{owner}/{repo}/releases",
        }
    if "git.etawen.dev" in host:
        return {
            "owner": owner,
            "repo": repo,
            "api_url": f"https://git.etawen.dev/api/v1/repos/{owner}/{repo}/releases/latest",
            "source_link": f"https://git.etawen.dev/{owner}/{repo}/releases",
        }
    return None


def load_existing_payloads():
    if not os.path.exists(PAYLOADS_JSON):
        return []
    with open(PAYLOADS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        return data.get("payloads", [])
    if isinstance(data, list):
        return data
    return []


def clean_description(body, repo):
    if not body:
        return f"{repo} payload"
    text = re.sub(r"\s+", " ", body).strip()
    if len(text) > 180:
        return text[:177].rstrip() + "..."
    return text or f"{repo} payload"


def main():
    os.makedirs(PAYLOADS_DIR, exist_ok=True)

    existing_payloads = load_existing_payloads()
    existing_by_id = {}
    for p in existing_payloads:
        key = p.get("id") or slugify_id(p.get("name", ""))
        existing_by_id[key] = p

    if not os.path.exists(TRACKED_REPOS_FILE):
        print(f"{TRACKED_REPOS_FILE} not found. Nothing to do.")
        return

    with open(TRACKED_REPOS_FILE, "r", encoding="utf-8") as f:
        urls = [
            line.strip()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]

    new_payloads_list = []

    for source_url in urls:
        print(f"Checking tracked URL: {source_url}")
        info = parse_tracked_url(source_url)
        if not info:
            print(f"Unknown source format: {source_url}")
            continue

        owner = info["owner"]
        repo = info["repo"]
        payload_id = slugify_id(repo)
        api_url = info["api_url"]
        source_link = info["source_link"]

        try:
            release_data = fetch_json(api_url)
        except Exception as e:
            print(f"[{repo}] Failed to fetch {api_url}: {e}")
            if payload_id in existing_by_id:
                new_payloads_list.append(existing_by_id[payload_id])
            continue

        latest_version = (release_data.get("tag_name") or release_data.get("name") or "").strip()
        existing = existing_by_id.get(payload_id)

        if existing and existing.get("version") == latest_version:
            existing_file = os.path.join(PAYLOADS_DIR, existing.get("filename", ""))
            if os.path.isfile(existing_file) and existing.get("checksum"):
                print(f"[{repo}] Already up to date ({latest_version}).")
                new_payloads_list.append(existing)
                continue

        print(f"[{repo}] New version found or missing file: {latest_version}")
        target_asset = pick_best_asset(release_data.get("assets", []))
        if not target_asset:
            print(f"[{repo}] No suitable PS5 .elf/.bin/.zip asset found.")
            if existing:
                new_payloads_list.append(existing)
            continue

        download_url = target_asset["browser_download_url"]
        asset_name = target_asset["name"]
        temp_path = os.path.join(PAYLOADS_DIR, asset_name)

        try:
            print(f"[{repo}] Downloading {asset_name}...")
            download_file(download_url, temp_path)
        except Exception as e:
            print(f"[{repo}] Download failed: {e}")
            if os.path.exists(temp_path):
                os.remove(temp_path)
            if existing:
                new_payloads_list.append(existing)
            continue

        final_filename = ""
        checksum = ""

        if asset_name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(temp_path, "r") as zip_ref:
                    member = pick_best_zip_member(zip_ref.namelist())
                    if member:
                        final_filename = member.rsplit("/", 1)[-1]
                        out_path = os.path.join(PAYLOADS_DIR, final_filename)
                        with zip_ref.open(member) as src, open(out_path, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        checksum = get_sha256(out_path)
            except Exception as e:
                print(f"[{repo}] Failed to extract {asset_name}: {e}")
            finally:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
        else:
            final_filename = asset_name
            checksum = get_sha256(temp_path)

        if not checksum or not final_filename:
            print(f"[{repo}] Failed to prepare payload binary.")
            if existing:
                new_payloads_list.append(existing)
            continue

        published_at = release_data.get("published_at") or ""
        last_update = published_at.split("T")[0] if published_at else ""

        entry = {
            "id": payload_id,
            "name": repo,
            "filename": final_filename,
            "url": f"{PAGES_BASE_URL}/{quote(final_filename)}",
            "source": source_link,
            "description": clean_description(release_data.get("body", ""), repo),
            "version": latest_version,
            "checksum": checksum,
            "author": owner,
        }
        if last_update:
            entry["last_update"] = last_update

        new_payloads_list.append(entry)

    output = {
        "name": REPO_NAME,
        "payloads": new_payloads_list,
    }

    with open(PAYLOADS_JSON, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
        f.write("\n")

    print(f"Wrote {len(new_payloads_list)} payload(s) to {PAYLOADS_JSON}.")


if __name__ == "__main__":
    main()
