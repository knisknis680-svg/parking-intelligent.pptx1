"""
Prototype de gestion de parking
- Enregistre entrée / sortie des voitures (par plaque)
- Attribue une place
- Calcule la durée et le prix
- Lecture de plaque depuis une vidéo/image (optionnel : easyocr + opencv)

Utilisation :
    python parking.py demo
    python parking.py video chemin.mp4 in
    python parking.py video chemin.mp4 out
    python parking.py status
    python parking.py migrate
    python parking.py dashboard
"""

import math
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SQLITE_PATH = Path(__file__).resolve().with_name("parking.db")
MYSQL_HOST = os.getenv("PARKING_DB_HOST", "127.0.0.1")
MYSQL_PORT = int(os.getenv("PARKING_DB_PORT", "3306"))
MYSQL_USER = os.getenv("PARKING_DB_USER", "root")
MYSQL_PASSWORD = os.getenv("PARKING_DB_PASSWORD", "")
MYSQL_DATABASE = os.getenv("PARKING_DB_NAME", "parking_db")
NB_PLACES = 20

if not re.fullmatch(r"[A-Za-z0-9_]+", MYSQL_DATABASE):
    raise ValueError("PARKING_DB_NAME ne peut contenir que lettres, chiffres et underscores.")


class _CommandResult:
    def __init__(self, rowcount: int):
        self.rowcount = rowcount


class _QueryResult:
    def __init__(self, cursor):
        self._cursor = cursor

    def fetchone(self):
        try:
            return self._cursor.fetchone()
        finally:
            self._cursor.close()

    def fetchall(self):
        try:
            return self._cursor.fetchall()
        finally:
            self._cursor.close()


class _MySQLConnection:
    def __init__(self, connection):
        self._connection = connection

    @staticmethod
    def _mysql_query(query: str) -> str:
        return query.replace("?", "%s")

    def execute(self, query: str, params=()):
        cursor = self._connection.cursor(dictionary=True)
        cursor.execute(self._mysql_query(query), params)
        if not cursor.with_rows:
            rowcount = cursor.rowcount
            cursor.close()
            return _CommandResult(rowcount)
        return _QueryResult(cursor)

    def executemany(self, query: str, params):
        cursor = self._connection.cursor()
        try:
            cursor.executemany(self._mysql_query(query), params)
            return _CommandResult(cursor.rowcount)
        finally:
            cursor.close()

    def commit(self):
        self._connection.commit()

    def close(self):
        self._connection.close()


_mysql_initialized = False


def _mysql_connect(database: str | None = None):
    import mysql.connector

    config = {
        "host": MYSQL_HOST,
        "port": MYSQL_PORT,
        "user": MYSQL_USER,
        "password": MYSQL_PASSWORD,
        "charset": "utf8mb4",
    }
    if database:
        config["database"] = database
    return mysql.connector.connect(**config)


def _initialize_mysql():
    global _mysql_initialized
    if _mysql_initialized:
        return

    server = _mysql_connect()
    try:
        cursor = server.cursor()
        try:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            server.commit()
        finally:
            cursor.close()
    finally:
        server.close()

    connection = _mysql_connect(MYSQL_DATABASE)
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS places (
                    numero INT PRIMARY KEY,
                    occupee TINYINT NOT NULL DEFAULT 0
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    plaque VARCHAR(100) NOT NULL,
                    heure_entree VARCHAR(32) NOT NULL,
                    heure_sortie VARCHAR(32) NULL,
                    place INT NULL,
                    montant DECIMAL(10, 3) NULL,
                    paye TINYINT NOT NULL DEFAULT 0,
                    INDEX sessions_plaque_active (plaque, heure_sortie)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS vehicules (
                    plaque VARCHAR(100) PRIMARY KEY,
                    derniere_entree VARCHAR(32) NULL,
                    derniere_sortie VARCHAR(32) NULL
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(100) PRIMARY KEY,
                    applique_le TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            cursor.executemany(
                "INSERT IGNORE INTO places(numero) VALUES (%s)",
                [(i,) for i in range(1, NB_PLACES + 1)],
            )
            connection.commit()
        finally:
            cursor.close()
    finally:
        connection.close()

    _mysql_initialized = True


# ---------- Tarif (à adapter) ----------
FREE_MINUTES = 10        # minutes gratuites au début
FIRST_HOUR_PRICE = 2.0   # DT pour la 1ère heure
NEXT_HOUR_PRICE = 1.0    # DT par heure supplémentaire
DAY_MAX = 12.0           # plafond par jour (DT)


def compute_price(entry: datetime, exit_: datetime) -> float:
    minutes = (exit_ - entry).total_seconds() / 60
    if minutes <= FREE_MINUTES:
        return 0.0
    hours = math.ceil(minutes / 60)
    full_days, rest_hours = divmod(hours, 24)
    rest_price = FIRST_HOUR_PRICE + max(0, rest_hours - 1) * NEXT_HOUR_PRICE if rest_hours else 0
    rest_price = min(rest_price, DAY_MAX)
    return round(full_days * DAY_MAX + rest_price, 3)


def format_duration(entry: datetime, exit_: datetime) -> str:
    total = int((exit_ - entry).total_seconds())
    h, rem = divmod(total, 3600)
    m, _ = divmod(rem, 60)
    return f"{h}h{m:02d}min"


# ---------- Base de données MariaDB / XAMPP ----------
def db():
    _initialize_mysql()
    return _MySQLConnection(_mysql_connect(MYSQL_DATABASE))


def migrate_sqlite_to_mysql():
    if not SQLITE_PATH.exists():
        raise FileNotFoundError(f"Base SQLite introuvable : {SQLITE_PATH}")

    with closing(sqlite3.connect(str(SQLITE_PATH))) as source:
        source.row_factory = sqlite3.Row
        places = source.execute(
            "SELECT numero, occupee FROM places ORDER BY numero"
        ).fetchall()
        sessions = source.execute(
            "SELECT id, plaque, heure_entree, heure_sortie, place, montant, paye "
            "FROM sessions ORDER BY id"
        ).fetchall()
        vehicles = source.execute(
            "SELECT plaque, derniere_entree, derniere_sortie FROM vehicules"
        ).fetchall()

    with closing(db()) as target:
        if target.execute(
            "SELECT version FROM schema_migrations WHERE version=?",
            ("sqlite_import_v1",),
        ).fetchone():
            return {"already_migrated": True, "places": len(places), "sessions": len(sessions)}
        existing_sessions = target.execute(
            "SELECT COUNT(*) AS total FROM sessions"
        ).fetchone()["total"]
        if existing_sessions:
            raise RuntimeError(
                "La base XAMPP contient déjà des sessions; import annulé pour éviter un doublon."
            )

        target.executemany(
            "INSERT INTO places(numero, occupee) VALUES (?, ?) "
            "ON DUPLICATE KEY UPDATE occupee=VALUES(occupee)",
            [(row["numero"], row["occupee"]) for row in places],
        )
        target.executemany(
            "INSERT INTO sessions(id, plaque, heure_entree, heure_sortie, place, montant, paye) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row["id"], row["plaque"], row["heure_entree"], row["heure_sortie"],
                    row["place"], row["montant"], row["paye"],
                )
                for row in sessions
            ],
        )
        target.executemany(
            "INSERT INTO vehicules(plaque, derniere_entree, derniere_sortie) "
            "VALUES (?, ?, ?) ON DUPLICATE KEY UPDATE "
            "derniere_entree=VALUES(derniere_entree), derniere_sortie=VALUES(derniere_sortie)",
            [
                (row["plaque"], row["derniere_entree"], row["derniere_sortie"])
                for row in vehicles
            ],
        )
        target.execute(
            "INSERT INTO schema_migrations(version) VALUES (?)",
            ("sqlite_import_v1",),
        )
        target.commit()

    return {
        "already_migrated": False,
        "places": len(places),
        "sessions": len(sessions),
        "vehicules": len(vehicles),
    }


def normalize_plate(text: str) -> str:
    """Nettoie le texte OCR en gardant les groupes de caractères."""
    text = re.sub(r"[-./]", " ", text)
    text = re.sub(r"[^0-9A-Za-z\u0600-\u06FF ]", "", text).strip()
    return re.sub(r"\s+", " ", text)


def parse_plate_text(text: str, aspect_ratio: float = 0.0) -> str | None:
    plate = normalize_plate(text)
    compact = plate.replace(" ", "")
    digit_count = sum(character.isdigit() for character in compact)
    letter_count = sum(character.isalpha() for character in compact)
    if not 4 <= len(compact) <= 12 or digit_count < 2:
        return None
    if letter_count == 0 and not (4 <= digit_count <= 9 and aspect_ratio >= 2.5):
        return None
    return plate


def plate_candidates(results) -> list[str]:
    lines = []
    for box, text, confidence in results:
        if confidence < 0.5:
            continue
        try:
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
        except (TypeError, ValueError, IndexError):
            continue
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
        if height <= 0:
            continue
        center_y = (min(ys) + max(ys)) / 2
        line = next(
            (
                item for item in lines
                if abs(item["center_y"] - center_y) <= max(item["height"], height) * 0.7
            ),
            None,
        )
        item = {
            "center_y": center_y,
            "height": height,
            "left": min(xs),
            "right": max(xs),
            "texts": [(min(xs), normalize_plate(text))],
        }
        if line is None:
            lines.append(item)
        else:
            line["texts"].extend(item["texts"])
            line["left"] = min(line["left"], item["left"])
            line["right"] = max(line["right"], item["right"])
            line["height"] = max(line["height"], height)
            line["center_y"] = (line["center_y"] + center_y) / 2

    candidates = []
    for line in lines:
        text = " ".join(value for _, value in sorted(line["texts"]))
        ratio = (line["right"] - line["left"]) / line["height"]
        candidate = parse_plate_text(text, ratio)
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    return candidates


_ocr_reader = None


def get_ocr_reader():
    global _ocr_reader
    import easyocr
    import easyocr.easyocr as easyocr_module

    if not hasattr(easyocr_module, "corrupt_msg"):
        easyocr_module.corrupt_msg = "MD5 hash mismatch, possible file corruption"
    if _ocr_reader is None:
        _ocr_reader = easyocr.Reader(["ar", "en"], gpu=False)
    return _ocr_reader


def detect_cameras(limit: int = 6) -> list[dict[str, int | str]]:
    import cv2

    cameras = []
    for index in range(limit):
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        try:
            if cap.isOpened():
                ok, frame = cap.read()
                if ok:
                    height, width = frame.shape[:2]
                    cameras.append({"index": index, "resolution": f"{width}x{height}"})
        finally:
            cap.release()
    return cameras


def recognize_plate(source: str | int, max_frames: int = 90) -> str | None:
    import cv2

    reader = get_ocr_reader()
    source_value = int(source) if str(source).isdigit() else source
    if isinstance(source_value, int):
        cap = cv2.VideoCapture(source_value, cv2.CAP_DSHOW)
    else:
        cap = cv2.VideoCapture(source_value)
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"Impossible d'ouvrir la caméra ou la vidéo : {source}")

    candidates: dict[str, int] = {}
    try:
        for frame_index in range(max_frames):
            ok, frame = cap.read()
            if not ok:
                break
            if frame_index % 5:
                continue
            for plate in plate_candidates(reader.readtext(frame)):
                candidates[plate] = candidates.get(plate, 0) + 1
                if candidates[plate] >= 3:
                    return plate
    finally:
        cap.release()
    return None


def vehicle_enter(plate: str, when: datetime | None = None, place: int | None = None):
    plate = normalize_plate(plate)
    when = when or datetime.now()
    with closing(db()) as conn:
        if conn.execute(
            "SELECT 1 FROM sessions WHERE plaque=? AND heure_sortie IS NULL", (plate,)
        ).fetchone():
            print(f"[!] {plate} est déjà dans le parking.")
            return None
        if place is None:
            row = conn.execute(
                "SELECT numero FROM places WHERE occupee=0 ORDER BY numero LIMIT 1"
            ).fetchone()
            if row is None:
                print("[!] Parking complet.")
                return None
            place = row["numero"]
        conn.execute("UPDATE places SET occupee=1 WHERE numero=?", (place,))
        conn.execute(
            "INSERT INTO sessions(plaque, heure_entree, place) VALUES (?,?,?)",
            (plate, when.isoformat(timespec="seconds"), place),
        )
        conn.execute(
            "INSERT INTO vehicules(plaque, derniere_entree) VALUES (?, ?) "
            "ON DUPLICATE KEY UPDATE derniere_entree=VALUES(derniere_entree)",
            (plate, when.isoformat(timespec="seconds")),
        )
        conn.commit()
        print(f"[ENTRÉE] {plate} | {when:%H:%M:%S} | place n°{place}")
        return place


def vehicle_exit(plate: str, when: datetime | None = None):
    plate = normalize_plate(plate)
    when = when or datetime.now()
    with closing(db()) as conn:
        s = conn.execute(
            "SELECT * FROM sessions WHERE plaque=? AND heure_sortie IS NULL", (plate,)
        ).fetchone()
        if s is None:
            print(f"[!] {plate} n'a pas de session ouverte.")
            return None
        entry = datetime.fromisoformat(s["heure_entree"])
        price = compute_price(entry, when)
        conn.execute(
            "UPDATE sessions SET heure_sortie=?, montant=? WHERE id=?",
            (when.isoformat(timespec="seconds"), price, s["id"]),
        )
        conn.execute("UPDATE places SET occupee=0 WHERE numero=?", (s["place"],))
        conn.execute(
            "UPDATE vehicules SET derniere_sortie=? WHERE plaque=?",
            (when.isoformat(timespec="seconds"), plate),
        )
        conn.commit()
        print(
            f"[SORTIE] {plate} | entrée {entry:%H:%M} -> sortie {when:%H:%M} | "
            f"durée {format_duration(entry, when)} | place n°{s['place']} | À PAYER : {price:.3f} DT"
        )
        return price


def pay(plate: str):
    plate = normalize_plate(plate)
    with closing(db()) as conn:
        conn.execute(
            "UPDATE sessions SET paye=1 WHERE plaque=? AND heure_sortie IS NOT NULL AND paye=0",
            (plate,),
        )
        conn.commit()
        print(f"[PAIEMENT] {plate} : payé.")


def pay_session(session_id: int) -> bool:
    with closing(db()) as conn:
        cursor = conn.execute(
            "UPDATE sessions SET paye=1 "
            "WHERE id=? AND heure_sortie IS NOT NULL AND paye=0",
            (session_id,),
        )
        conn.commit()
        return cursor.rowcount > 0


def status():
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT plaque, heure_entree, place FROM sessions WHERE heure_sortie IS NULL ORDER BY place"
        ).fetchall()
        free = conn.execute(
            "SELECT COUNT(*) AS total FROM places WHERE occupee=0"
        ).fetchone()["total"]
        print(f"Places libres : {free}/{NB_PLACES}")
        now = datetime.now()
        for r in rows:
            e = datetime.fromisoformat(r["heure_entree"])
            print(
                f"  place {r['place']:>2} | {r['plaque']:<16} | depuis {format_duration(e, now)} "
                f"| montant actuel {compute_price(e, now):.3f} DT"
            )


# ---------- Lecture de plaque (optionnel) ----------
def read_plates_from_video(path: str, direction: str):
    """
    Lit une vidéo, détecte du texte ressemblant à une plaque (OCR) et enregistre
    l'entrée ou la sortie. Nécessite : pip install opencv-python easyocr
    Pour de meilleurs résultats, ajoute un détecteur de plaque YOLO avant l'OCR.
    """
    if direction not in ("in", "out"):
        print("[!] Direction invalide : utilisez 'in' ou 'out'.")
        return None

    try:
        import cv2
    except ImportError as exc:
        print(
            "[!] Module optionnel manquant : installez OpenCV et EasyOCR "
            "(`pip install opencv-python easyocr`)."
        )
        return None

    try:
        reader = get_ocr_reader()
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            print(f"[!] Impossible d'ouvrir la vidéo : {path}")
            return None

        seen: dict[str, int] = {}
        frame_i = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame_i += 1
            if frame_i % 15:  # 1 image sur 15
                continue
            for plate in plate_candidates(reader.readtext(frame)):
                seen[plate] = seen.get(plate, 0) + 1
                if seen[plate] == 3:  # confirmée sur 3 lectures -> on enregistre
                    (vehicle_enter if direction == "in" else vehicle_exit)(plate)
    except Exception as exc:
        print(f"[!] Erreur pendant la lecture vidéo : {exc}")
        return None
    finally:
        if "cap" in locals():
            cap.release()


# ---------- Démo ----------
def demo():
    t0 = datetime(2026, 11, 21, 8, 0, 0)
    vehicle_enter("123 تونس 4567", t0)
    vehicle_enter("205 تونس 8890", t0 + timedelta(minutes=12))
    vehicle_enter("77 تونس 1021", t0 + timedelta(minutes=30))
    print()
    vehicle_exit("77 تونس 1021", t0 + timedelta(minutes=37))       # gratuit
    vehicle_exit("123 تونس 4567", t0 + timedelta(hours=1, minutes=40))  # 2h -> 3 DT
    vehicle_exit("205 تونس 8890", t0 + timedelta(hours=6, minutes=5))   # 6h -> 7 DT
    pay("123 تونس 4567")


def run_dashboard():
    try:
        import tkinter
    except ImportError:
        print("[!] Tkinter n'est pas disponible dans cette installation Python.")
        return

    from parking_gui import run

    run()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if cmd == "demo":
        demo()
    elif cmd == "status":
        status()
    elif cmd == "video" and len(sys.argv) >= 4:
        read_plates_from_video(sys.argv[2], sys.argv[3])
    elif cmd == "migrate":
        result = migrate_sqlite_to_mysql()
        if result["already_migrated"]:
            print("[OK] Les données SQLite ont déjà été importées.")
        else:
            print(
                f"[OK] Import terminé : {result['places']} places, "
                f"{result['sessions']} sessions, {result['vehicules']} véhicules."
            )
    elif cmd == "dashboard":
        run_dashboard()
    else:
        print(__doc__)