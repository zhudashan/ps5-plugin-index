#!/usr/bin/env python3
"""Build the self-hosted PS5 plugin upstream index on GitHub Actions.

Runs inside a checkout of zhudashan/ps5-plugin-index:
  * merges the official ps5-payloads-mirror index (entries copied as-is, url
    rewritten to the plugin's own GitHub release asset)
  * queries every plugin's GitHub release feed (owner/repo), either pinned in
    scripts/catalog.json or derived from the official entry's GitHub link
  * writes payloads.json and pushes it back to main when something changed

GitHub Pages publishes the pushed payloads.json automatically.
"""
import datetime
import json
import logging
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
CATALOG = SCRIPTS / 'catalog.json'
INDEX_FILE = ROOT / 'payloads.json'

TOKEN = os.environ.get('GITHUB_TOKEN', '').strip()
FORCE_WRITE = os.environ.get('FORCE_WRITE', '').strip().lower() in ('1', 'true', 'yes')

OFFICIAL_URLS = (
    'https://itsplk.github.io/ps5-payloads-mirror/payloads_v2.json',
    'https://raw.githubusercontent.com/itsPLK/ps5-payloads-mirror/main/payloads_v2.json',
    'https://api.github.com/repos/itsPLK/ps5-payloads-mirror/contents/payloads_v2.json',
)
GITHUB_API = 'https://api.github.com/repos/{slug}/releases/latest'
GITHUB_FALLBACK = 'https://api.github.com/repos/{slug}/releases?per_page=5'
GITHUB_PAGE = 'https://github.com/{slug}/releases'
GITHUB_FEED = 'github'
UA = {'User-Agent': 'ps5-index-sync/2.0 (+https://github.com/zhudashan/ps5-plugin-index)'}
TZ = datetime.timezone(datetime.timedelta(hours=8))
MIRROR_MARK = '/itsPLK/ps5-payloads-mirror/'
# Official mirror still points at a renamed repo; redirect to its new home.
REPO_RENAMES = {
    'itsPLK/ps5-payload-manager': 'itsPLK/pldmgr',
}

_DIGEST = re.compile(r'[0-9a-f]{64}\Z')
_FILENAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(?:elf|bin)\Z', re.IGNORECASE)
_SLUG = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,62}/[A-Za-z0-9][A-Za-z0-9._-]{0,62}\Z')
_SAFE = re.compile(r'[^A-Za-z0-9._-]+')


def _headers(url):
    headers = dict(UA)
    if url.startswith('https://api.github.com/'):
        headers['Accept'] = 'application/vnd.github+json'
        if TOKEN:
            headers['Authorization'] = f'Bearer {TOKEN}'
    return headers


def fetch(url, timeout=25):
    request = urllib.request.Request(url, headers=_headers(url))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def slugify(value):
    """``owner/repo`` of a GitHub release feed, or '' when the pin is not one."""
    text = str(value or '').strip()
    return text if _SLUG.match(text) else ''


def version_numbers(text):
    """Integers of a version string, e.g. 'v1.13-rc2' -> (1, 13, 2)."""
    return tuple(int(part) for part in re.findall(r'\d+', str(text or '')))


def github_asset(name, assets, pattern='', preferred=''):
    """The plugin build inside a release, not its desktop app or engine.

    When a release carries several builds (PS4 .bin vs PS5 .elf, fast vs
    normal, zhttp vs plain), follow the official mirror's asset pattern or
    file name first, then prefer `.elf`, so feeds never downgrade a PS5 entry
    to a different variant with the same version.
    """
    candidates = []
    for asset in assets if isinstance(assets, list) else []:
        if not isinstance(asset, dict):
            continue
        filename = str(asset.get('name') or '')
        url = str(asset.get('browser_download_url') or '')
        if _FILENAME.match(filename) and url.startswith('https://'):
            candidates.append(asset)
    if not candidates:
        return None
    exact = str(preferred or '').strip().lower()
    if exact:
        for asset in candidates:
            if str(asset['name']).lower() == exact:
                return asset
    hint = str(pattern or '').strip().lower()
    if hint:
        hits = [asset for asset in candidates if hint in str(asset['name']).lower()]
        if hits:
            candidates = hits
    key = str(name or '').strip().lower()
    if key:
        hits = [asset for asset in candidates if str(asset['name']).lower().startswith(key)]
        if hits:
            candidates = hits
    elves = [asset for asset in candidates if str(asset['name']).lower().endswith('.elf')]
    return elves[0] if elves else candidates[0]


def github_entry(item, releases):
    """Newest usable build of one release feed, shaped like a mirror entry."""
    published = []
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get('draft'):
            continue
        tag = str(release.get('tag_name') or '').strip()
        asset = github_asset(item.get('name'), release.get('assets'),
                             item.get('asset_pattern'), item.get('asset_name'))
        if not tag or asset is None:
            continue
        published.append((version_numbers(tag), bool(release.get('prerelease')), tag, release, asset))
    if not published:
        return None
    stable = [row for row in published if not row[1]] or published
    stable.sort(key=lambda row: row[0])
    _, _, tag, release, asset = stable[-1]
    digest = str(asset.get('digest') or '').strip().lower()
    if digest.startswith('sha256:'):
        digest = digest.split(':', 1)[1].strip()
    checksum = digest if _DIGEST.match(digest) else ''
    stem = _SAFE.sub('-', str(item.get('name') or 'plugin')).strip('-.').lower() or 'plugin'
    suffix = str(asset['name']).rsplit('.', 1)[-1].lower()
    version = _SAFE.sub('-', tag).strip('-.') or 'latest'
    filename = f'{stem}_{version}.{suffix}'
    if len(filename) > 120 or not _FILENAME.match(filename):
        filename = f'{stem}.{suffix}'
    if not _FILENAME.match(filename):
        return None
    url = str(asset['browser_download_url'])
    published_at = str(release.get('published_at') or release.get('created_at') or '')
    return {'name': str(item.get('name') or stem).strip()[:120], 'filename': filename, 'url': url,
            'checksum': checksum, 'source_direct': url, 'feed': GITHUB_FEED,
            'version': tag[:32], 'last_update': published_at.replace('T', ' ')[:16],
            'source': GITHUB_PAGE.format(slug=slugify(item.get('github'))),
            'description': ''}


def fetch_official():
    errors = []
    for url in OFFICIAL_URLS:
        try:
            document = json.loads(fetch(url))
            payloads = document.get('payloads') if isinstance(document, dict) else document
            if isinstance(payloads, list) and payloads:
                logging.info('official index: %d entries (%s)', len(payloads), url)
                return payloads
            errors.append(f'{url}: empty')
        except Exception as exc:
            errors.append(f'{url}: {exc}')
            logging.warning('official index failed via %s: %s', url, exc)
    raise RuntimeError('official index unavailable: ' + '; '.join(errors)[:300])


def fetch_releases(slug):
    """(releases, used_latest_endpoint)."""
    try:
        document = json.loads(fetch(GITHUB_API.format(slug=slug)))
        return ([document] if isinstance(document, dict) else document), True
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
    document = json.loads(fetch(GITHUB_FALLBACK.format(slug=slug)))
    return ([document] if isinstance(document, dict) else document), False


def load_old():
    try:
        document = json.loads(INDEX_FILE.read_text(encoding='utf-8'))
        return document if isinstance(document, dict) else {}
    except (OSError, ValueError):
        return {}


def _old_feeds(document):
    feeds = document.get('github')
    return feeds if isinstance(feeds, dict) else {}


def fingerprint(payloads, feeds):
    brief = {}
    for slug, record in feeds.items():
        entry = record.get('entry') if isinstance(record, dict) and isinstance(record.get('entry'), dict) else {}
        brief[slug] = {'version': entry.get('version', ''), 'filename': entry.get('filename', ''),
                       'error': record.get('error', '') if isinstance(record, dict) else ''}
    return json.dumps({'payloads': payloads, 'feeds': brief}, sort_keys=True, ensure_ascii=False)


def own_address(entry):
    """Point a mirrored entry at the project's own GitHub release asset."""
    # Apply repo renames to every GitHub URL so download/source links agree
    # with the feed slug (e.g. ps5-payload-manager -> pldmgr).
    for key in ('url', 'source_direct', 'source'):
        value = str(entry.get(key) or '')
        for old, new in REPO_RENAMES.items():
            value = value.replace('github.com/' + old, 'github.com/' + new)
        if value:
            entry[key] = value
    direct = str(entry.get('source_direct') or '')
    parts = urllib.parse.urlsplit(direct)
    if parts.scheme == 'https' and parts.netloc == 'github.com' and MIRROR_MARK not in direct:
        if entry.get('url') != direct:
            entry['url'] = direct
    return entry


def slug_from_entry(entry):
    """GitHub owner/repo of an official entry, from its author link."""
    for key in ('source_direct', 'source', 'url'):
        parts = urllib.parse.urlsplit(str(entry.get(key) or ''))
        if parts.netloc.lower() != 'github.com':
            continue
        segments = [part for part in parts.path.split('/') if part]
        if len(segments) < 2 or segments[1].lower() == 'ps5-payloads-mirror':
            continue
        return f'{segments[0]}/{segments[1]}'
    return ''


def find_slot(payloads, item):
    pid = str(item.get('id') or '')
    name = str(item.get('name') or '').lower()
    # Match by GitHub repo too: official slug entries and catalog friendly
    # entries share owner/repo but differ in id/name; without this they are
    # appended as a second, duplicate payload for the same repository.
    item_slug = slugify(item.get('github')) or slug_from_entry(item)
    for i, entry in enumerate(payloads):
        if not isinstance(entry, dict):
            continue
        if pid and str(entry.get('id') or '') == pid:
            return i
        if name and str(entry.get('name') or '').lower() == name:
            return i
        if item_slug:
            entry_slug = slugify(entry.get('github')) or slug_from_entry(entry)
            if entry_slug and entry_slug.lower() == item_slug.lower():
                return i
    return None


def merge(payloads, item, entry):
    slot = find_slot(payloads, item)
    if slot is None:
        merged = dict(entry)
        for key in ('id', 'category', 'description', 'icon_key'):
            if item.get(key) and not merged.get(key):
                merged[key] = item[key]
        payloads.append(merged)
        return f'added {entry["filename"]}'
    current = payloads[slot]
    if version_numbers(entry.get('version')) > version_numbers(current.get('version')):
        merged = dict(current)
        merged.update(entry)
        for key in ('id', 'category', 'description', 'icon_key'):
            if current.get(key):
                merged.setdefault(key, current[key])
        if not merged.get('description'):
            merged['description'] = current.get('description', '')
        payloads[slot] = merged
        return f'updated {current.get("filename")} -> {entry["filename"]}'
    return f'kept {current.get("filename")} (feed {entry.get("version")})'


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True)


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    now = datetime.datetime.now(TZ).isoformat(timespec='seconds')
    old = load_old()
    old_feeds = _old_feeds(old)

    try:
        official = fetch_official()
    except Exception as exc:
        logging.warning('official index failed (%s); keeping previous payloads', exc)
        official = old.get('payloads') if isinstance(old.get('payloads'), list) else None
        if not official:
            logging.error('no official index and no previous copy; aborting')
            return 1

    payloads = [own_address(dict(entry)) for entry in official if isinstance(entry, dict)]
    own_count = sum(1 for entry in payloads if MIRROR_MARK not in str(entry.get('url') or ''))
    logging.info('own GitHub address: %d/%d official entries', own_count, len(payloads))

    catalog_document = json.loads(CATALOG.read_text(encoding='utf-8'))
    catalog = catalog_document.get('payloads') or []
    pinned = {slugify(item.get('github')) for item in catalog if isinstance(item, dict)}
    pinned.discard('')
    derived = 0
    for payload in payloads:
        slug = slug_from_entry(payload)
        if not slug or slug in pinned:
            continue
        slot = find_slot(catalog, payload)
        if slot is not None:
            item = catalog[slot]
            if not slugify(item.get('github')):
                item['github'] = slug
                pinned.add(slug)
                derived += 1
        else:
            catalog.append({'id': payload.get('id'), 'name': payload.get('name'),
                            'category': payload.get('category'),
                            'description': payload.get('description'),
                            'icon_key': payload.get('icon_key'), 'github': slug})
            pinned.add(slug)
            derived += 1
    logging.info('author repos derived from official entries: %d (catalog now %d)',
                 derived, len(catalog))

    for item in catalog:
        if isinstance(item, dict):
            slot = find_slot(payloads, item)
            if slot is not None:
                official = payloads[slot]
                if not item.get('asset_pattern') and official.get('asset_pattern'):
                    item['asset_pattern'] = official['asset_pattern']
                if not item.get('asset_name'):
                    direct = str(official.get('source_direct') or official.get('url') or '')
                    base = urllib.parse.urlsplit(direct).path.rsplit('/', 1)[-1]
                    if base:
                        item['asset_name'] = base
    feeds = {}
    problems = 0
    for item in catalog:
        if not isinstance(item, dict):
            continue
        slug = slugify(item.get('github'))
        if not slug:
            continue
        previous = old_feeds.get(slug) if isinstance(old_feeds.get(slug), dict) else {}
        prev_entry = previous.get('entry') if isinstance(previous.get('entry'), dict) else None
        try:
            releases, used_latest = fetch_releases(slug)
            entry = github_entry(item, releases)
            if entry is None and used_latest:
                # /releases/latest 只有单个（可能没有可用资产），退回最近几个发布再挑。
                document = json.loads(fetch(GITHUB_FALLBACK.format(slug=slug)))
                more = [document] if isinstance(document, dict) else document
                if isinstance(more, list):
                    entry = github_entry(item, more)
            if entry is None:
                raise RuntimeError('GitHub 上没有可用的 .elf / .bin 发布')
        except Exception as exc:
            problems += 1
            message = f'{type(exc).__name__}: {exc}'.replace('\n', ' ')[:200]
            logging.warning('feed %s failed: %s', slug, message)
            feeds[slug] = {'checked_at': now, 'error': message}
            if prev_entry:
                feeds[slug]['entry'] = prev_entry
                merge(payloads, item, prev_entry)
                logging.info('feed %s kept previous %s (%s)', slug,
                             prev_entry.get('filename'), prev_entry.get('version'))
            continue
        feeds[slug] = {'checked_at': now, 'error': '', 'entry': entry}
        logging.info('feed %s: %s (%s)', slug, entry.get('filename'), merge(payloads, item, entry))

    document = {
        'name': 'PS5 Payloads Index (zhudashan)',
        'icons_url': 'icons.json',
        'updated_at': now,
        'payloads': payloads,
        'github': feeds,
    }
    changed = fingerprint(payloads, feeds) != fingerprint(old.get('payloads') or [], old_feeds)
    logging.info('merged index: %d payloads, %d feeds, %d feed problems, changed=%s, force=%s',
                 len(payloads), len(feeds), problems, changed, FORCE_WRITE)

    if not changed and not FORCE_WRITE:
        logging.info('no changes; nothing to push')
        return 0
    INDEX_FILE.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    git('add', 'payloads.json')
    staged = subprocess.run(['git', 'diff', '--cached', '--quiet'])
    if staged.returncode == 0:
        logging.info('payloads.json identical to HEAD; nothing to commit')
        return 0
    git('commit', '-m', f'sync {now}: {len(payloads)} payloads, {len(feeds)} feeds')
    logging.info('committed payloads.json')
    git('push', 'origin', 'HEAD:main')
    logging.info('pushed to origin main')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
