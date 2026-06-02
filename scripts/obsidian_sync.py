"""
KuliahMap Kedah --- Obsidian Bidirectional Sync.

Usage:
  python scripts/obsidian_sync.py              # full sync (export + import + daily)
  python scripts/obsidian_sync.py --export     # DB to Obsidian only
  python scripts/obsidian_sync.py --import     # Obsidian to DB only
  python scripts/obsidian_sync.py --daily      # update daily notes only
  python scripts/obsidian_sync.py --watch      # poll every 60s
"""

import os
import re
import sys
import json
import time
import shutil
import sqlite3
from datetime import datetime, timedelta

from obsidian_config import (
    OBSIDIAN_VAULT, KULIAH_DIR, KULIAH_SUBDIR, MASJID_SUBDIR,
    TEMPLATES_SUBDIR, DAILY_DIR, DASHBOARD_FILE, DB_PATH,
    DAY_LABELS, TYPE_LABELS, KEDAH_DISTRICTS, OBSIDIAN_URI,
)


def get_db():
    db_path = os.path.abspath(DB_PATH)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def makedirs(path):
    os.makedirs(path, exist_ok=True)


def safe_filename(name):
    return re.sub(r'[\\/*?:"<>|]', '-', name)


def _vault_path(*parts):
    return os.path.join(OBSIDIAN_VAULT, *parts)


def vault_kuliah_dir():
    return _vault_path(KULIAH_DIR, KULIAH_SUBDIR)


def vault_masjid_dir():
    return _vault_path(KULIAH_DIR, MASJID_SUBDIR)


def vault_templates_dir():
    return _vault_path(KULIAH_DIR, TEMPLATES_SUBDIR)


def vault_daily_dir():
    return _vault_path(DAILY_DIR)


def vault_dashboard():
    return _vault_path(KULIAH_DIR, DASHBOARD_FILE)


# ---------------------------------------------------------------------------
# YAML frontmatter helpers
# ---------------------------------------------------------------------------

def parse_frontmatter(content):
    """Extract YAML frontmatter and body from .md content."""
    match = re.match(r'^---\s*\n(.*?)\n---\s*\n?(.*)', content, re.DOTALL)
    if not match:
        return {}, content
    yaml_str = match.group(1)
    body = match.group(2)
    meta = {}
    for line in yaml_str.split('\n'):
        line = line.strip()
        if ':' in line:
            key, _, val = line.partition(':')
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            meta[key] = val
    return meta, body


def to_frontmatter(meta, body=""):
    """Generate .md content with YAML frontmatter."""
    lines = ["---"]
    for k, v in meta.items():
        if v is None:
            v = ""
        lines.append(f"{k}: \"{v}\"")
    lines.append("---")
    if body:
        lines.append("")
        lines.append(body)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_time(t):
    if not t:
        return ""
    h, m = t.split(":")
    hour = int(h)
    suffix = "AM" if hour < 12 else "PM"
    display_hour = hour if hour <= 12 else hour - 12
    if hour == 0:
        display_hour = 12
    return f"{display_hour}:{m} {suffix}"


def _val(row, key, default=None):
    if hasattr(row, "keys") and callable(row.keys):
        return row[key] if key in row.keys() else default
    return row.get(key, default)


def format_schedule(k):
    rec = _val(k, "recurrence", "one_time")
    if rec == "weekly" and _val(k, "recurrence_day"):
        day = DAY_LABELS.get(_val(k, "recurrence_day"), _val(k, "recurrence_day"))
        return f"Setiap {day}"
    if rec == "monthly":
        return "Setiap bulan"
    if _val(k, "date"):
        try:
            dt = datetime.strptime(_val(k, "date"), "%Y-%m-%d")
            return dt.strftime("%A, %d %B %Y")
        except ValueError:
            return _val(k, "date")
    return ""


# ---------------------------------------------------------------------------
# EXPORT: DB ---> Obsidian
# ---------------------------------------------------------------------------

def export_kuliah_to_obsidian(conn):
    """Write one .md per approved kuliah to Obsidian vault."""
    rows = conn.execute("""
        SELECT k.*, m.name AS masjid_name, m.address, m.district,
               m.latitude, m.longitude, m.phone AS masjid_phone
        FROM kuliah k
        JOIN masjid m ON k.masjid_id = m.id
        WHERE k.status = 'approved'
        ORDER BY k.created_at DESC
    """).fetchall()

    kuliah_dir = vault_kuliah_dir()
    makedirs(kuliah_dir)

    # Remove stale files (DB is source of truth)
    existing_ids = {str(r["id"]) for r in rows}
    for fname in os.listdir(kuliah_dir):
        if fname.endswith(".md"):
            fid = fname[:-3]
            if fid not in existing_ids:
                os.remove(os.path.join(kuliah_dir, fname))

    written = 0
    for r in rows:
        meta = {
            "id": str(r["id"]),
            "masjid": r["masjid_name"],
            "title": r["title"],
            "ustaz": r["ustaz_name"],
            "type": r["kuliah_type"],
            "recurrence": r["recurrence"],
            "recurrence_day": r["recurrence_day"] or "",
            "date": r["date"] or "",
            "time_start": r["time_start"],
            "time_end": r["time_end"] or "",
            "district": r["district"],
            "address": r["address"] or "",
            "status": r["status"],
            "synced_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }

        schedule = format_schedule(r)
        body_lines = [
            f"# {r['title']}",
            f"**Masjid**: {r['masjid_name']}",
            f"**Lokasi**: {r['address'] or r['district']}, Kedah",
            f"**Ustaz**: {r['ustaz_name']}",
            f"**Masa**: {schedule}, {format_time(r['time_start'])} - {format_time(_val(r, 'time_end')) or 'Selesai'}",
            f"**Jenis**: {TYPE_LABELS.get(r['kuliah_type'], r['kuliah_type'])}",
        ]
        if _val(r, "description"):
            body_lines.append(f"\n{r['description']}")

        fname = f"{r['id']}.md"
        content = to_frontmatter(meta, "\n".join(body_lines))
        filepath = os.path.join(kuliah_dir, fname)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        written += 1

    return written


def export_masjid_to_obsidian(conn):
    """Write one .md per masjid to Obsidian vault."""
    rows = conn.execute("""
        SELECT m.*, COUNT(k.id) AS kuliah_count
        FROM masjid m
        LEFT JOIN kuliah k ON k.masjid_id = m.id AND k.status = 'approved'
        GROUP BY m.id
        ORDER BY m.name
    """).fetchall()

    masjid_dir = vault_masjid_dir()
    makedirs(masjid_dir)

    written = 0
    for r in rows:
        meta = {
            "id": str(r["id"]),
            "name": r["name"],
            "district": r["district"],
            "latitude": str(r["latitude"]),
            "longitude": str(r["longitude"]),
            "type": r["type"],
            "kuliah_count": str(r["kuliah_count"]),
            "synced_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }

        body_lines = [
            f"# {r['name']}",
            f"**Alamat**: {r['address']}",
            f"**Daerah**: {r['district']}",
            f"**Jenis**: Masjid" if r["type"] == "masjid" else "**Jenis**: Surau",
            f"**Jumlah Kuliah**: {r['kuliah_count']}",
            "",
            f"## Lokasi",
            f"- Latitude: {r['latitude']}",
            f"- Longitude: {r['longitude']}",
            f"- [Waze](https://waze.com/ul?ll={r['latitude']},{r['longitude']}&navigate=yes)",
            f"- [Google Maps](https://www.google.com/maps/dir/?api=1&destination={r['latitude']},{r['longitude']})",
        ]

        fname = f"{safe_filename(r['name'])}.md"
        content = to_frontmatter(meta, "\n".join(body_lines))
        filepath = os.path.join(masjid_dir, fname)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        written += 1

    return written


def update_daily_notes(conn):
    """Append or update 'Kuliah Hari Ini' section in 90-Daily/YYYY-MM-DD.md."""
    today = datetime.now()
    today_str = today.strftime("%Y-%m-%d")
    day_name = DAY_LABELS.get(today.strftime("%A").lower(), today.strftime("%A"))
    daily_path = _vault_path(DAILY_DIR, f"{today_str}.md")

    # Get today's events (recurrent + date-matched)
    rows = conn.execute("""
        SELECT k.*, m.name AS masjid_name, m.district
        FROM kuliah k
        JOIN masjid m ON k.masjid_id = m.id
        WHERE k.status = 'approved'
        AND (
            k.date = ?
            OR (k.recurrence = 'weekly' AND k.recurrence_day = ?)
        )
        ORDER BY k.time_start
    """, (today_str, today.strftime("%A").lower())).fetchall()

    makedirs(vault_daily_dir())

    kuliah_section = _generate_kuliah_section(rows, day_name, today_str)

    # Read existing daily note
    existing = ""
    if os.path.exists(daily_path):
        with open(daily_path, "r", encoding="utf-8") as f:
            existing = f.read()

    # Replace or append kuliah section
    marker = "## Kuliah Hari Ini"
    if marker in existing:
        parts = existing.split(marker, 1)
        rest = parts[1] if len(parts) > 1 else ""
        # Find next heading
        next_match = re.search(r'\n## ', rest)
        if next_match:
            existing = parts[0] + kuliah_section + "\n" + rest[next_match.start():]
        else:
            existing = parts[0] + kuliah_section
    else:
        existing = existing.rstrip() + "\n\n" + kuliah_section

    with open(daily_path, "w", encoding="utf-8") as f:
        f.write(existing)

    return len(rows)


def _generate_kuliah_section(rows, day_name, today_str):
    """Generate the Kuliah Hari Ini markdown section."""
    if not rows:
        return (
            f"## Kuliah Hari Ini\n"
            f"**{day_name}**, {today_str}\n\n"
            f"Tiada kuliah dijadualkan hari ini.\n"
        )

    lines = [
        f"## Kuliah Hari Ini",
        f"**{day_name}**, {today_str}",
        "",
    ]

    for r in rows:
        type_label = TYPE_LABELS.get(r["kuliah_type"], r["kuliah_type"])
        if r["recurrence"] == "weekly" and r["recurrence_day"]:
            schedule = f"Setiap {DAY_LABELS.get(r['recurrence_day'], r['recurrence_day'])}"
        elif r["date"]:
            schedule = r["date"]
        else:
            schedule = ""

        lines.append(
            f"- **{format_time(r['time_start'])}** "
            f"{r['title']} oleh *{r['ustaz_name']}* "
            f"@ [{r['masjid_name']}]({KULIAH_DIR}/{MASJID_SUBDIR}/{safe_filename(r['masjid_name'])}.md)"
            f" ({type_label})"
        )

    lines.append("")
    return "\n".join(lines) + "\n"


def create_dashboard(conn):
    """Create/update the KuliahMap dashboard in Obsidian."""
    dashboard_path = vault_dashboard()
    makedirs(os.path.dirname(dashboard_path))

    total_kuliah = conn.execute(
        "SELECT COUNT(*) FROM kuliah WHERE status = 'approved'"
    ).fetchone()[0]
    total_masjid = conn.execute("SELECT COUNT(*) FROM masjid").fetchone()[0]
    today_rows = conn.execute("""
        SELECT COUNT(*) FROM kuliah k
        WHERE k.status = 'approved'
        AND (k.date = ? OR (k.recurrence = 'weekly' AND k.recurrence_day = ?))
    """, (datetime.now().strftime("%Y-%m-%d"),
          datetime.now().strftime("%A").lower())).fetchone()[0]

    # Top districts by kuliah count
    districts = conn.execute("""
        SELECT m.district, COUNT(*) AS cnt
        FROM kuliah k JOIN masjid m ON k.masjid_id = m.id
        WHERE k.status = 'approved'
        GROUP BY m.district ORDER BY cnt DESC
    """).fetchall()

    district_lines = ""
    for d in districts[:8]:
        district_lines += f"- **{d['district']}**: {d['cnt']} kuliah\n"

    # Latest kuliah
    latest = conn.execute("""
        SELECT k.*, m.name AS masjid_name
        FROM kuliah k JOIN masjid m ON k.masjid_id = m.id
        WHERE k.status = 'approved'
        ORDER BY k.created_at DESC LIMIT 5
    """).fetchall()

    latest_lines = ""
    for r in latest:
        latest_lines += f"- {r['title']} @ {r['masjid_name']}\n"

    content = f"""# KuliahMap Kedah

*Dipautkan dari KuliahMap Kedah | [Buka App](https://kuliahmap-kedah.streamlit.app/)*

## Ringkasan

| Metrik | Nilai |
|--------|-------|
| Jumlah Kuliah | {total_kuliah} |
| Jumlah Masjid/Surau | {total_masjid} |
| Kuliah Hari Ini | {today_rows} |

## Daerah Teratas

{district_lines}

## Direktori

- [[{KULIAH_SUBDIR}|Semua Kuliah]]
- [[{MASJID_SUBDIR}|Semua Masjid & Surau]]
- [[{DAILY_DIR}|Nota Harian]]

## Kuliah Terkini

{latest_lines}

---
*Diselaraskan pada {datetime.now().strftime('%Y-%m-%d %H:%M')} | [@PedotTTRG](https://t.me/PedotTTRG)*
"""

    with open(dashboard_path, "w", encoding="utf-8") as f:
        f.write(content)

    return dashboard_path


# ---------------------------------------------------------------------------
# IMPORT: Obsidian ---> DB
# ---------------------------------------------------------------------------

def import_from_obsidian(conn, check_modified=False):
    """Scan Obsidian kuliah files and upsert into DB."""
    kuliah_dir = vault_kuliah_dir()
    if not os.path.isdir(kuliah_dir):
        return 0, 0

    now = time.time()
    new_count = 0
    updated_count = 0

    for fname in os.listdir(kuliah_dir):
        if not fname.endswith(".md"):
            continue

        filepath = os.path.join(kuliah_dir, fname)

        # Skip files recently exported (< 2 min ago) to avoid re-importing our own export
        if check_modified:
            file_mtime = os.path.getmtime(filepath)
            if now - file_mtime < 120:
                continue

        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        meta, _body = parse_frontmatter(content)
        if not meta.get("id"):
            continue

        kuliah_id = int(meta["id"])
        exists = conn.execute(
            "SELECT id FROM kuliah WHERE id = ?", (kuliah_id,)
        ).fetchone()

        # Only process files with a synced_at marker (manually edited in Obsidian)
        last_synced = meta.get("synced_at", "")
        if exists and not last_synced:
            continue

        # Find or create masjid
        masjid_name = meta.get("masjid", "")
        masjid_row = conn.execute(
            "SELECT id FROM masjid WHERE name = ?", (masjid_name,)
        ).fetchone()
        if masjid_row:
            masjid_id = masjid_row["id"]
        else:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO masjid (name, address, district, latitude, longitude, type) "
                "VALUES (?, ?, ?, 5.5, 100.5, 'masjid')",
                (masjid_name, meta.get("address", ""), meta.get("district", "Kulim"))
            )
            masjid_id = cursor.lastrowid
            conn.commit()

        if exists:
            conn.execute("""
                UPDATE kuliah SET
                    masjid_id = ?, title = ?, ustaz_name = ?,
                    kuliah_type = ?, date = ?, time_start = ?, time_end = ?,
                    recurrence = ?, recurrence_day = ?, status = 'approved'
                WHERE id = ?
            """, (
                masjid_id,
                meta.get("title", exists["title"] if "title" in exists.keys() else ""),
                meta.get("ustaz", ""),
                meta.get("type", "kuliah_maghrib"),
                meta.get("date") or None,
                meta.get("time_start", "19:15"),
                meta.get("time_end") or None,
                meta.get("recurrence", "weekly"),
                meta.get("recurrence_day") or None,
                kuliah_id,
            ))
            updated_count += 1
        else:
            conn.execute("""
                INSERT INTO kuliah (id, masjid_id, title, ustaz_name,
                    kuliah_type, date, time_start, time_end, recurrence,
                    recurrence_day, contact_phone, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved')
            """, (
                kuliah_id,
                masjid_id,
                meta.get("title", "Kuliah"),
                meta.get("ustaz", "-"),
                meta.get("type", "kuliah_maghrib"),
                meta.get("date") or None,
                meta.get("time_start", "19:15"),
                meta.get("time_end") or None,
                meta.get("recurrence", "weekly"),
                meta.get("recurrence_day") or None,
                meta.get("contact_phone"),
            ))
            new_count += 1

    conn.commit()
    return new_count, updated_count


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def full_sync():
    conn = get_db()
    try:
        print(f"Vault: {OBSIDIAN_VAULT}")

        # 1. Export DB -> Obsidian
        n_kuliah = export_kuliah_to_obsidian(conn)
        n_masjid = export_masjid_to_obsidian(conn)
        print(f"Export: {n_kuliah} kuliah, {n_masjid} masjid ditulis ke Obsidian")

        # 2. Import Obsidian -> DB (skip if no files edited in Obsidian)
        new, updated = import_from_obsidian(conn, check_modified=True)
        if new or updated:
            print(f"Import: {new} baru, {updated} dikemaskini dalam DB")

        # 3. Update daily notes
        n_daily = update_daily_notes(conn)
        print(f"Daily: {n_daily} kuliah hari ini ditulis ke {DAILY_DIR}/")

        # 4. Update dashboard
        dash = create_dashboard(conn)
        print(f"Dashboard: {dash}")

        print("Sync selesai.")
    finally:
        conn.close()


def watch_mode(interval=60):
    print(f"Watch mode: polling setiap {interval}s...")
    try:
        while True:
            full_sync()
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Menunggu {interval}s...")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nDihentikan.")


if __name__ == "__main__":
    if "--watch" in sys.argv:
        watch_mode()
    elif "--export" in sys.argv:
        conn = get_db()
        try:
            n_kuliah = export_kuliah_to_obsidian(conn)
            n_masjid = export_masjid_to_obsidian(conn)
            print(f"Export: {n_kuliah} kuliah, {n_masjid} masjid")
            create_dashboard(conn)
        finally:
            conn.close()
    elif "--import" in sys.argv:
        conn = get_db()
        try:
            new, updated = import_from_obsidian(conn)
            print(f"Import: {new} baru, {updated} dikemaskini")
        finally:
            conn.close()
    elif "--daily" in sys.argv:
        conn = get_db()
        try:
            n = update_daily_notes(conn)
            print(f"Daily: {n} kuliah ditulis")
        finally:
            conn.close()
    else:
        full_sync()
