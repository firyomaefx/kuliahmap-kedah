import os

OBSIDIAN_VAULT = os.environ.get(
    "OBSIDIAN_VAULT",
    r"C:\Users\Pedot\OneDrive\Obsidian\TTRG"
)

KULIAH_DIR = "10-Projects/KuliahMap"
KULIAH_SUBDIR = "Kuliah"
MASJID_SUBDIR = "Masjid"
TEMPLATES_SUBDIR = "templates"
DAILY_DIR = "90-Daily"
DASHBOARD_FILE = "dashboard.md"

DB_PATH = os.environ.get(
    "KULIAHMAP_DB",
    os.path.join(os.path.dirname(__file__), "..", "backend", "data", "kuliahmap.db")
)

OBSIDIAN_URI = "obsidian://open?vault=TTRG"

DAY_LABELS = {
    "monday": "Isnin", "tuesday": "Selasa", "wednesday": "Rabu",
    "thursday": "Khamis", "friday": "Jumaat", "saturday": "Sabtu", "sunday": "Ahad"
}

TYPE_LABELS = {
    "kuliah_maghrib": "Kuliah Maghrib", "kuliah_subuh": "Kuliah Subuh",
    "ceramah_khas": "Ceramah Khas", "tazkirah": "Tazkirah",
    "kuliah_muslimat": "Kuliah Muslimat", "kuliah_jumaat": "Kuliah Jumaat"
}

KEDAH_DISTRICTS = [
    "Kota Setar", "Kuala Muda", "Kubang Pasu", "Kulim", "Langkawi",
    "Padang Terap", "Pendang", "Pokok Sena", "Sik", "Baling",
    "Bandar Baharu", "Yan"
]
