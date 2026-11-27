import logging
import threading
import tkinter as tk
from contextlib import closing
from datetime import datetime
from tkinter import messagebox, ttk

import parking


class ParkingDashboard:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.preview_window = None
        self.preview_capture = None
        self.preview_cv2 = None
        root.title("ParkFlow - Gestion de parking")
        root.geometry("1180x800")
        root.minsize(980, 680)
        root.configure(background="#f3f6fb")
        root.protocol("WM_DELETE_WINDOW", self.close_window)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f6fb")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("TLabel", background="#f3f6fb", foreground="#1d2939", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"), foreground="#17243e")
        style.configure("Muted.TLabel", foreground="#7a8699")
        style.configure("CardTitle.TLabel", background="#ffffff", foreground="#7a8699")
        style.configure("CardValue.TLabel", background="#ffffff", font=("Segoe UI", 20, "bold"))
        style.configure("Panel.TLabelframe", background="#ffffff", padding=12)
        style.configure("Panel.TLabelframe.Label", background="#ffffff", font=("Segoe UI", 12, "bold"))
        style.configure("Treeview", rowheight=27, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
        style.configure("Accent.TButton", background="#3d78d8", foreground="#ffffff", padding=(12, 8))
        style.map("Accent.TButton", background=[("active", "#2f65bb")])

        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)
        self._build_header()
        self._build_stats()
        self._build_controls()
        self._build_tables()
        self.refresh()
        root.after(15000, self._refresh_periodically)

    def _build_header(self):
        header = ttk.Frame(self.root, padding=(22, 18, 22, 10))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="ParkFlow", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text="Gestion du parking", style="Muted.TLabel").grid(row=1, column=0, sticky="w")
        self.clock_label = ttk.Label(header, text="")
        self.clock_label.grid(row=0, column=1, rowspan=2, sticky="e")
        self._update_clock()

    def _update_clock(self):
        self.clock_label.configure(text=datetime.now().strftime("%d/%m/%Y  %H:%M:%S"))
        self.root.after(1000, self._update_clock)

    def _build_stats(self):
        self.stats_frame = ttk.Frame(self.root, padding=(22, 4, 22, 12))
        self.stats_frame.grid(row=1, column=0, sticky="ew")
        for column in range(4):
            self.stats_frame.columnconfigure(column, weight=1, uniform="stats")

        self.stat_values = {}
        cards = (
            ("Places occupées", "occupied", "#3d78d8"),
            ("Places libres", "free", "#34a982"),
            ("Véhicules actifs", "active", "#e7a536"),
            ("Revenu cumulé", "revenue", "#17243e"),
        )
        for column, (title, key, color) in enumerate(cards):
            card = ttk.Frame(self.stats_frame, style="Card.TFrame", padding=(16, 12))
            card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0))
            ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
            value = ttk.Label(card, text="—", style="CardValue.TLabel", foreground=color)
            value.pack(anchor="w", pady=(6, 0))
            self.stat_values[key] = value

    def _build_controls(self):
        controls = ttk.LabelFrame(self.root, text="Actions", style="Panel.TLabelframe")
        controls.grid(row=2, column=0, sticky="ew", padx=22, pady=(0, 12))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(5, weight=1)

        ttk.Label(controls, text="Plaque").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.plate_var = tk.StringVar()
        plate_entry = ttk.Entry(controls, textvariable=self.plate_var, width=22)
        plate_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        plate_entry.bind("<Return>", lambda _event: self.enter_vehicle())
        ttk.Button(controls, text="Entrée", style="Accent.TButton", command=self.enter_vehicle).grid(
            row=0, column=2, padx=(0, 6)
        )
        ttk.Button(controls, text="Sortie plaque saisie", command=self.exit_typed_vehicle).grid(
            row=0, column=3, padx=(0, 16)
        )

        ttk.Label(controls, text="Caméras").grid(row=0, column=4, sticky="e", padx=(0, 8))
        self.entry_camera_var = tk.StringVar(value="0")
        self.exit_camera_var = tk.StringVar(value="1")
        ttk.Entry(controls, textvariable=self.entry_camera_var, width=4).grid(row=0, column=5, sticky="w")
        ttk.Label(controls, text="entrée").grid(row=0, column=6, padx=(4, 8))
        ttk.Entry(controls, textvariable=self.exit_camera_var, width=4).grid(row=0, column=7)
        ttk.Label(controls, text="sortie").grid(row=0, column=8, padx=(4, 8))

        self.direction_var = tk.StringVar(value="Entrée")
        ttk.Combobox(
            controls,
            textvariable=self.direction_var,
            values=("Entrée", "Sortie"),
            state="readonly",
            width=9,
        ).grid(row=0, column=9, padx=(0, 8))
        self.detect_button = ttk.Button(controls, text="Détecter USB", command=self.detect_cameras)
        self.detect_button.grid(row=0, column=10, padx=(0, 6))
        self.scan_button = ttk.Button(controls, text="Scanner", style="Accent.TButton", command=self.scan_camera)
        self.scan_button.grid(row=0, column=11)
        ttk.Button(controls, text="Aperçu caméra", command=self.show_camera_preview).grid(
            row=0, column=12, padx=(6, 0)
        )

        self.status_var = tk.StringVar(value="Prêt")
        ttk.Label(controls, textvariable=self.status_var, style="Muted.TLabel").grid(
            row=1, column=0, columnspan=13, sticky="w", pady=(10, 0)
        )

    def _build_tables(self):
        content = ttk.Frame(self.root, padding=(22, 0, 22, 18))
        content.grid(row=3, column=0, sticky="nsew")
        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)

        active_panel = ttk.LabelFrame(content, text="Sessions actives", style="Panel.TLabelframe")
        active_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        active_panel.rowconfigure(0, weight=1)
        active_panel.columnconfigure(0, weight=1)
        self.active_tree = self._make_tree(
            active_panel,
            ("plate", "place", "entry", "duration", "amount"),
            ("Plaque", "Place", "Entrée", "Durée", "Montant actuel"),
            (150, 55, 125, 85, 100),
            height=8,
        )
        self.active_tree.grid(row=0, column=0, sticky="nsew")
        ttk.Button(active_panel, text="Sortie du véhicule sélectionné", command=self.exit_selected).grid(
            row=1, column=0, sticky="e", pady=(8, 0)
        )

        place_panel = ttk.LabelFrame(content, text="Plan des places", style="Panel.TLabelframe")
        place_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.places_frame = ttk.Frame(place_panel, style="Card.TFrame", padding=4)
        self.places_frame.pack(fill="both", expand=True)

        history_panel = ttk.LabelFrame(self.root, text="Activité récente", style="Panel.TLabelframe")
        history_panel.grid(row=4, column=0, sticky="ew", padx=22, pady=(0, 18))
        history_panel.columnconfigure(0, weight=1)
        self.history_tree = self._make_tree(
            history_panel,
            ("plate", "place", "entry", "exit", "amount", "payment"),
            ("Plaque", "Place", "Entrée", "Sortie", "Montant", "Paiement"),
            (150, 55, 145, 145, 90, 85),
            height=5,
        )
        self.history_tree.grid(row=0, column=0, sticky="ew")
        ttk.Button(history_panel, text="Marquer payé", command=self.pay_selected).grid(
            row=1, column=0, sticky="e", pady=(8, 0)
        )

    @staticmethod
    def _make_tree(parent, columns, headings, widths, height):
        tree = ttk.Treeview(parent, columns=columns, show="headings", height=height)
        for column, heading, width in zip(columns, headings, widths):
            tree.heading(column, text=heading)
            tree.column(column, width=width, minwidth=45, anchor="w")
        return tree

    def refresh(self):
        with closing(parking.db()) as conn:
            active = conn.execute(
                "SELECT id, plaque, heure_entree, place FROM sessions "
                "WHERE heure_sortie IS NULL ORDER BY place"
            ).fetchall()
            recent = conn.execute(
                "SELECT id, plaque, heure_entree, heure_sortie, place, montant, paye "
                "FROM sessions WHERE heure_sortie IS NOT NULL ORDER BY id DESC LIMIT 12"
            ).fetchall()
            places = conn.execute(
                "SELECT numero, occupee FROM places ORDER BY numero"
            ).fetchall()
            occupied = conn.execute(
                "SELECT COUNT(*) AS total FROM places WHERE occupee=1"
            ).fetchone()["total"]
            revenue = conn.execute(
                "SELECT COALESCE(SUM(montant), 0) AS total "
                "FROM sessions WHERE heure_sortie IS NOT NULL"
            ).fetchone()["total"]

        now = datetime.now()
        self.stat_values["occupied"].configure(text=f"{occupied}/{parking.NB_PLACES}")
        self.stat_values["free"].configure(text=str(parking.NB_PLACES - occupied))
        self.stat_values["active"].configure(text=str(len(active)))
        self.stat_values["revenue"].configure(text=f"{revenue:.3f} DT")

        self.active_tree.delete(*self.active_tree.get_children())
        for session in active:
            entry = datetime.fromisoformat(session["heure_entree"])
            self.active_tree.insert(
                "",
                "end",
                iid=str(session["id"]),
                values=(
                    session["plaque"],
                    session["place"],
                    entry.strftime("%d/%m %H:%M"),
                    parking.format_duration(entry, now),
                    f"{parking.compute_price(entry, now):.3f} DT",
                ),
            )

        self.history_tree.delete(*self.history_tree.get_children())
        for session in recent:
            entry = datetime.fromisoformat(session["heure_entree"])
            exit_time = datetime.fromisoformat(session["heure_sortie"])
            self.history_tree.insert(
                "",
                "end",
                iid=str(session["id"]),
                values=(
                    session["plaque"],
                    session["place"],
                    entry.strftime("%d/%m %H:%M"),
                    exit_time.strftime("%d/%m %H:%M"),
                    f"{(session['montant'] or 0):.3f} DT",
                    "Payé" if session["paye"] else "À payer",
                ),
            )

        for child in self.places_frame.winfo_children():
            child.destroy()
        for index, place in enumerate(places):
            occupied = bool(place["occupee"])
            spot = tk.Label(
                self.places_frame,
                text=f"P{place['numero']}\n{'Occupée' if occupied else 'Libre'}",
                bg="#ffe8e8" if occupied else "#eaf8f3",
                fg="#b64c4c" if occupied else "#22836a",
                font=("Segoe UI", 9, "bold"),
                width=9,
                height=3,
            )
            spot.grid(row=index // 4, column=index % 4, padx=4, pady=4, sticky="nsew")
        for column in range(4):
            self.places_frame.columnconfigure(column, weight=1)

    def _refresh_periodically(self):
        if self.root.winfo_exists():
            self.refresh()
            self.root.after(15000, self._refresh_periodically)

    def enter_vehicle(self):
        plate = self.plate_var.get().strip()
        if not plate:
            messagebox.showwarning("Plaque manquante", "Saisissez une plaque.")
            return
        place = parking.vehicle_enter(plate)
        if place is None:
            messagebox.showwarning("Entrée refusée", "Plaque déjà présente ou parking complet.")
            return
        self.plate_var.set("")
        self.status_var.set(f"Entrée enregistrée : {plate}, place {place}")
        self.refresh()

    def exit_typed_vehicle(self):
        plate = self.plate_var.get().strip()
        if not plate:
            messagebox.showwarning("Plaque manquante", "Saisissez une plaque ou sélectionnez une session.")
            return
        self._exit_vehicle(plate)

    def exit_selected(self):
        selection = self.active_tree.selection()
        if not selection:
            messagebox.showwarning("Aucune sélection", "Sélectionnez une session active.")
            return
        values = self.active_tree.item(selection[0], "values")
        self._exit_vehicle(values[0])

    def _exit_vehicle(self, plate):
        price = parking.vehicle_exit(plate)
        if price is None:
            messagebox.showwarning("Sortie impossible", "Aucune session active pour cette plaque.")
            return
        self.status_var.set(f"Sortie enregistrée : {plate} — {price:.3f} DT")
        self.refresh()

    def pay_selected(self):
        selection = self.history_tree.selection()
        if not selection:
            messagebox.showwarning("Aucune sélection", "Sélectionnez une session terminée.")
            return
        if not parking.pay_session(int(selection[0])):
            messagebox.showinfo("Paiement", "Cette session est déjà payée.")
        else:
            self.status_var.set("Paiement enregistré.")
        self.refresh()

    def detect_cameras(self):
        self.close_camera_preview()
        self.detect_button.configure(state="disabled")
        self.status_var.set("Recherche des caméras USB...")

        def worker():
            try:
                cameras = parking.detect_cameras()
                error = None
            except Exception as exc:
                logging.exception("Échec de la détection des caméras")
                cameras, error = [], str(exc)
            self._schedule(self._cameras_detected, cameras, error)

        threading.Thread(target=worker, daemon=True).start()

    def _cameras_detected(self, cameras, error):
        self.detect_button.configure(state="normal")
        if error:
            self.status_var.set(f"Erreur caméra : {error}")
        elif not cameras:
            self.status_var.set("Aucune caméra détectée. Vérifiez la connexion USB.")
        else:
            self.entry_camera_var.set(str(cameras[0]["index"]))
            self.exit_camera_var.set(str(cameras[1]["index"] if len(cameras) > 1 else cameras[0]["index"]))
            found = ", ".join(
                f"{camera['index']} ({camera['resolution']})" for camera in cameras
            )
            self.status_var.set(f"Caméras détectées : {found}")

    def scan_camera(self):
        self.close_camera_preview()
        direction = self.direction_var.get()
        source = self._camera_source(direction)
        self.scan_button.configure(state="disabled")
        self.status_var.set(f"Scan caméra {source} en cours...")

        def worker():
            try:
                plate = parking.recognize_plate(source)
                error = None
            except Exception as exc:
                logging.exception("Échec du scan OCR")
                plate, error = None, str(exc)
            self._schedule(self._scan_finished, direction, plate, error)

        threading.Thread(target=worker, daemon=True).start()

    def _camera_source(self, direction):
        return self.entry_camera_var.get() if direction == "Entrée" else self.exit_camera_var.get()

    def show_camera_preview(self):
        if self.preview_window and self.preview_window.winfo_exists():
            self.preview_window.lift()
            return
        try:
            import cv2
            from PIL import Image, ImageTk
        except ImportError as exc:
            messagebox.showerror("Aperçu indisponible", f"Module caméra ou image manquant : {exc}")
            return

        source = self._camera_source(self.direction_var.get())
        source_value = int(source) if source.isdigit() else source
        if isinstance(source_value, int):
            capture = cv2.VideoCapture(source_value, cv2.CAP_DSHOW)
        else:
            capture = cv2.VideoCapture(source_value)
        if not capture.isOpened():
            capture.release()
            messagebox.showerror("Caméra indisponible", f"Impossible d'ouvrir la source {source}.")
            return

        self.preview_cv2 = cv2
        self.preview_capture = capture
        self.preview_window = tk.Toplevel(self.root)
        self.preview_window.title(f"Aperçu caméra {source}")
        self.preview_window.configure(background="#17243e")
        self.preview_window.protocol("WM_DELETE_WINDOW", self.close_camera_preview)
        self.preview_image_label = ttk.Label(self.preview_window, text="Ouverture de la caméra...")
        self.preview_image_label.pack(padx=12, pady=12)
        ttk.Label(
            self.preview_window,
            text="Cadrez la plaque entière, nette et bien éclairée, puis fermez l'aperçu avant de scanner.",
            wraplength=620,
        ).pack(padx=12, pady=(0, 12))
        self._update_camera_preview(Image, ImageTk)

    def _update_camera_preview(self, image_class, image_tk_class):
        if not self.preview_window or not self.preview_capture:
            return
        ok, frame = self.preview_capture.read()
        if ok:
            rgb_frame = self.preview_cv2.cvtColor(frame, self.preview_cv2.COLOR_BGR2RGB)
            photo = image_tk_class.PhotoImage(image=image_class.fromarray(rgb_frame))
            self.preview_image_label.configure(image=photo, text="")
            self.preview_image_label.image = photo
        self.preview_window.after(
            30, self._update_camera_preview, image_class, image_tk_class
        )

    def close_camera_preview(self):
        if self.preview_capture:
            self.preview_capture.release()
            self.preview_capture = None
        window = self.preview_window
        self.preview_window = None
        self.preview_cv2 = None
        if window and window.winfo_exists():
            window.destroy()

    def close_window(self):
        self.close_camera_preview()
        self.root.destroy()

    def _scan_finished(self, direction, plate, error):
        self.scan_button.configure(state="normal")
        if error:
            self.status_var.set(f"Erreur OCR : {error}")
            messagebox.showerror("Erreur OCR", error)
            return
        if not plate:
            self.status_var.set("Aucune plaque confirmée.")
            messagebox.showinfo("Scan terminé", "Aucune plaque confirmée dans les images.")
            return
        self.plate_var.set(plate)
        if not messagebox.askyesno(
            "Confirmer la plaque",
            f"Plaque reconnue :\n{plate}\n\nConfirmer l'enregistrement ?",
        ):
            self.status_var.set("Enregistrement annulé.")
            return
        if direction == "Entrée":
            place = parking.vehicle_enter(plate)
            if place is None:
                messagebox.showwarning("Entrée refusée", "Plaque déjà présente ou parking complet.")
            else:
                self.status_var.set(f"Entrée reconnue : {plate}, place {place}")
        else:
            price = parking.vehicle_exit(plate)
            if price is None:
                messagebox.showwarning("Sortie impossible", "Aucune session active pour cette plaque.")
            else:
                self.status_var.set(f"Sortie reconnue : {plate}, {price:.3f} DT")
        self.refresh()

    def _schedule(self, callback, *args):
        try:
            self.root.after(0, callback, *args)
        except tk.TclError:
            pass


def run():
    root = tk.Tk()
    ParkingDashboard(root)
    root.mainloop()