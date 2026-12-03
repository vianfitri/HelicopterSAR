import sys
import math
import time
import threading
import numpy as np
import pygame

from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSlider, QGroupBox, QGridLayout
)

# Inisialisasi Audio Mixer Stereo 44.1 kHz
SAMPLE_RATE = 44100
pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=1024)


class EngineSoundGenerator:
    """Sintesis suara diesel 6-silinder berbasis sudut engkol 720° + efek fuel rack zero delivery + buzzer alarm."""
    def __init__(self, cylinder_phase_deg):
        self.running = True
        self.rpm = 0.0
        self.load_factor = 0.0
        self.intake_clog = 0.0
        self.fuel_rack_pos = 0.0  # 0.0 = Zero delivery (solenoid aktif), >0 = injeksi aktif
        self.state = "STOPPED"
        self.alarm_active = False

        self.num_cylinders = len(cylinder_phase_deg)
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        self.cyl_phase_rad = [math.radians(deg) for deg in cylinder_phase_deg]

        self.crank_phase = 0.0
        self.alarm_phase = 0.0
        self.thread = threading.Thread(target=self._audio_loop, daemon=True)
        self.thread.start()

    def _generate_chunk(self, num_samples=2205):
        t = np.arange(num_samples) / SAMPLE_RATE
        signal = np.zeros(num_samples, dtype=np.float64)

        if self.rpm >= 15:
            cycle_freq = (self.rpm / 60.0) * 0.5
            omega_cycle = 2 * np.pi * cycle_freq
            cycle_angles = (self.crank_phase + omega_cycle * t) % (4 * np.pi)
            self.crank_phase = (self.crank_phase + omega_cycle * (num_samples / SAMPLE_RATE)) % (4 * np.pi)

            if self.state == "CRANKING":
                crank_freq = self.rpm / 60.0
                starter_whir = 0.25 * np.sin(2 * np.pi * (crank_freq * 14) * t)
                compression_pulse = 0.30 * (np.sin(3.0 * cycle_angles) ** 3)
                signal += starter_whir + compression_pulse
            else:
                load_boost = 1.0 + 0.45 * self.load_factor
                sharpness = max(0.25, 1.0 - self.intake_clog * 0.85)
                rack_gain = min(1.0, self.fuel_rack_pos / 15.0)
                combustion_wave = np.zeros(num_samples, dtype=np.float64)

                for i in range(self.num_cylinders):
                    local_angle = (cycle_angles + self.cyl_phase_rad[i]) % (4 * np.pi)
                    pumping_thump = (0.06 + 0.06 * self.intake_clog) * np.cos(local_angle)

                    if self.cyl_fuel_enabled[i] and rack_gain > 0.02:
                        fire_env = np.exp(-local_angle * 3.5) * (local_angle < 2.2)
                        pulse = fire_env * (
                            0.62 * np.sin(local_angle * 5.0)
                            + (0.34 * sharpness) * np.sin(local_angle * 10.0)
                            + 0.18 * np.random.normal(0, 0.35, num_samples)
                        )
                        combustion_wave += (load_boost * rack_gain * pulse) + pumping_thump
                    else:
                        combustion_wave += pumping_thump

                vol_scale = min(0.88, max(0.35, self.rpm / 950.0))
                signal += vol_scale * combustion_wave

        if self.alarm_active:
            beep_gate = (np.sin(2 * np.pi * 3.0 * t + self.alarm_phase) > 0).astype(np.float64)
            self.alarm_phase = (self.alarm_phase + 2 * np.pi * 3.0 * (num_samples / SAMPLE_RATE)) % (2 * np.pi)
            buzzer = 0.20 * beep_gate * np.sin(2 * np.pi * 880.0 * t)
            signal += buzzer

        signal = np.clip(signal, -1.0, 1.0)
        pcm_mono = (signal * 32767).astype(np.int16)

        mixer_info = pygame.mixer.get_init()
        channels = mixer_info[2] if mixer_info else 2
        if channels > 1:
            return np.column_stack([pcm_mono] * channels)
        return pcm_mono

    def _audio_loop(self):
        channel = pygame.mixer.Channel(0)
        while self.running:
            if not channel.get_queue():
                chunk = self._generate_chunk(2205)
                sound = pygame.sndarray.make_sound(chunk)
                channel.queue(sound)
            time.sleep(0.015)

    def stop(self):
        self.running = False


class EngineCanvasWidget(QWidget):
    """Canvas kustom QPainter untuk menggambar Air Intake, Stop Solenoid & Fuel Rack, 6 Silinder, Clutch, dan Propeller."""
    def __init__(self, sim_ref, parent=None):
        super().__init__(parent)
        self.sim = sim_ref
        self.setMinimumHeight(335)
        self.setMinimumWidth(980)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()

        painter.fillRect(0, 0, w, h, QColor("#0f1419"))
        painter.setPen(QPen(QColor("#34495e"), 2))
        painter.drawRect(1, 1, w - 2, h - 2)

        font_bold = QFont("Consolas", 9, QFont.Bold)
        font_small = QFont("Consolas", 8, QFont.Bold)
        painter.setFont(font_bold)

        scale_x = w / 1040.0
        crank_cy = int(h * 0.75)

        start_x = 185 * scale_x
        spacing = 115 * scale_x
        crank_r = 25
        rod_len = 66
        piston_h = 28
        cyl_w = int(54 * scale_x)
        top_wall = crank_cy - 135
        liner_h = 100

        # 0. Saluran Air Intake Header & Filter (Bagian Atas)
        clog = self.sim.intake_clog_pct
        header_y = int(top_wall - 68)
        header_h = 18
        manifold_start_x = int(95 * scale_x)
        manifold_end_x = int(start_x + (self.sim.num_cylinders - 1) * spacing + cyl_w / 2)

        filter_w = int(68 * scale_x)
        filter_x = manifold_start_x - filter_w
        if clog >= 60:
            filter_col = QColor("#c0392b")
        elif clog >= 25:
            filter_col = QColor("#d35400")
        else:
            filter_col = QColor("#1f618d")

        painter.setBrush(QBrush(filter_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 1))
        painter.drawRect(filter_x, header_y - 4, filter_w, header_h + 8)
        painter.setFont(font_small)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(filter_x, header_y - 4, filter_w, header_h + 8, Qt.AlignCenter, f"AIR IN\n-{int(clog)}%")

        air_col = QColor("#5dade2") if clog < 30 else (QColor("#e67e22") if clog < 60 else QColor("#922b21"))
        painter.setBrush(QBrush(air_col))
        painter.setPen(QPen(QColor("#7f8c8d"), 1))
        painter.drawRect(manifold_start_x, header_y, manifold_end_x - manifold_start_x, header_h)

        if clog > 5:
            painter.setBrush(QBrush(QColor("#111111")))
            painter.setPen(Qt.NoPen)
            block_w = int((filter_w - 6) * (clog / 100.0))
            painter.drawRect(filter_x + 3, header_y - 1, block_w, header_h + 2)

        # 0B. Shutdown Solenoid Actuator (DC 24V Energize-to-Stop) & Fuel Rack Bar
        sol_x = int(22 * scale_x)
        sol_y = int(top_wall - 28)
        sol_w = int(68 * scale_x)
        sol_h = 38
        sol_active = self.sim.stop_solenoid_energized
        sol_col = QColor("#e74c3c") if sol_active else QColor("#2c3e50")

        painter.setBrush(QBrush(sol_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(sol_x, sol_y, sol_w, sol_h)
        painter.setFont(font_small)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(sol_x, sol_y, sol_w, sol_h, Qt.AlignCenter, "STOP SOL\n24V ON" if sol_active else "STOP SOL\nIDLE")

        # Plunger Solenoid & Batang Fuel Rack (Bergeser ke kanan saat solenoid energized)
        plunger_ext = int(14 * scale_x) if sol_active else int(4 * scale_x)
        rack_y = sol_y + sol_h // 2
        painter.setPen(QPen(QColor("#f1c40f") if sol_active else QColor("#95a5a6"), 4))
        painter.drawLine(QPointF(sol_x + sol_w, rack_y), QPointF(sol_x + sol_w + plunger_ext, rack_y))

        # Tuas Pivot Fuel Rack
        pivot_x = sol_x + sol_w + plunger_ext
        painter.setBrush(QBrush(QColor("#e74c3c") if sol_active else QColor("#2ecc71")))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(pivot_x, rack_y), 5, 5)
        painter.setPen(QColor("#ff7675") if sol_active else QColor("#2ecc71"))
        painter.drawText(int(pivot_x + 8), int(rack_y - 8), 85, 16, Qt.AlignLeft, f"RACK:{int(self.sim.fuel_rack_pos)}%")

        # 1. Electric Motor Starter (Kiri Bawah)
        st_x = int(22 * scale_x)
        st_w = int(68 * scale_x)
        starter_col = QColor("#f39c12") if self.sim.state == "CRANKING" else QColor("#34495e")
        painter.setBrush(QBrush(starter_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(st_x, crank_cy - 24, st_w, 48)

        painter.setFont(font_small)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(st_x, crank_cy - 24, st_w, 48, Qt.AlignCenter, "ELECTRIC\nSTARTER")

        pinion_w = int((15 if self.sim.state == "CRANKING" else 6) * scale_x)
        painter.setBrush(QBrush(QColor("#bdc3c7")))
        painter.setPen(Qt.NoPen)
        painter.drawRect(st_x + st_w, crank_cy - 9, pinion_w, 18)

        # 2. Flywheel
        fw_x = int(105 * scale_x)
        fw_w = int(14 * scale_x)
        painter.setBrush(QBrush(QColor("#7f8c8d")))
        painter.setPen(QPen(QColor("#ecf0f1"), 1))
        painter.drawRect(fw_x, crank_cy - 54, fw_w, 108)
        painter.setPen(QColor("#95a5a6"))
        painter.drawText(fw_x - 18, crank_cy + 58, 52, 18, Qt.AlignCenter, "FLYWHEEL")

        # 3. 6 Silinder In-Line
        for i in range(self.sim.num_cylinders):
            cx = start_x + i * spacing
            deg = (self.sim.crank_angle + self.sim.cylinder_phase_deg[i]) % 720.0
            rad = math.radians(deg)
            fuel_ok = self.sim.cyl_fuel_enabled[i] and (self.sim.fuel_rack_pos > 1.0)

            painter.setPen(QPen(air_col, 4))
            painter.drawLine(QPointF(cx - 10, header_y + header_h), QPointF(cx - 10, top_wall))

            pin_x = cx + crank_r * math.sin(rad)
            pin_y = crank_cy - crank_r * math.cos(rad)
            piston_y = pin_y - math.sqrt(rod_len**2 - (pin_x - cx)**2)

            if 0 <= deg < 180:
                if sol_active:
                    stroke = "SOL STOP"
                else:
                    stroke = "POWER" if fuel_ok else "NO FUEL"
                if self.sim.state == "RUNNING" and deg < 65 and fuel_ok:
                    c_col = QColor("#b71c1c") if clog > 45 else QColor("#ff5722")
                else:
                    c_col = QColor("#212121") if (fuel_ok and clog > 45) else (QColor("#3e2723") if fuel_ok else QColor("#16202a"))
            elif 180 <= deg < 360:
                stroke = "EXH SMOKE" if (fuel_ok and clog > 45 and self.sim.state == "RUNNING") else "EXHAUST"
                c_col = QColor("#141414") if (fuel_ok and clog > 45 and self.sim.state == "RUNNING") else QColor("#3b3b3b")
            elif 360 <= deg < 540:
                stroke = "INTAKE"
                c_col = QColor("#4a235a") if clog > 50 else QColor("#1b4f72")
            else:
                stroke = "COMP"
                c_col = QColor("#5d4037") if self.sim.rpm > 20 else QColor("#1c2833")

            if piston_y > top_wall:
                painter.setBrush(QBrush(c_col))
                painter.setPen(Qt.NoPen)
                painter.drawRect(int(cx - cyl_w / 2), int(top_wall), cyl_w, int(piston_y - top_wall))

            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#7f8c8d"), 2))
            painter.drawRect(int(cx - cyl_w / 2), int(top_wall), cyl_w, liner_h)

            painter.setPen(QPen(QColor("#bdc3c7"), 4))
            painter.drawLine(QPointF(cx, piston_y + piston_h / 2), QPointF(pin_x, pin_y))

            painter.setPen(QPen(QColor("#95a5a6"), 5))
            painter.drawLine(QPointF(cx, crank_cy), QPointF(pin_x, pin_y))

            painter.setBrush(QBrush(QColor("#ecf0f1")))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(cx, crank_cy), 4, 4)

            painter.setBrush(QBrush(QColor("#e74c3c")))
            painter.drawEllipse(QPointF(pin_x, pin_y), 4, 4)

            painter.setBrush(QBrush(QColor("#d0d3d4")))
            painter.setPen(QPen(QColor("#2c3e50"), 2))
            painter.drawRect(int(cx - cyl_w / 2 + 3), int(piston_y), cyl_w - 6, piston_h)

            painter.setFont(font_bold)
            painter.setPen(QColor("#00e5ff") if fuel_ok else QColor("#e74c3c"))
            painter.drawText(int(cx - 35), int(top_wall - 36), 70, 16, Qt.AlignCenter, f"CYL #{i+1}")

            painter.setFont(font_small)
            stroke_col = QColor("#ff7675") if ("SMOKE" in stroke or "SOL" in stroke) else (QColor("#ecf0f1") if fuel_ok else QColor("#e74c3c"))
            painter.setPen(stroke_col)
            painter.drawText(int(cx - 38), int(top_wall - 20), 76, 16, Qt.AlignCenter, stroke)

            egt_val = self.sim.cyl_egt[i]
            egt_col = QColor("#ff2e2e") if egt_val > 580 else (QColor("#f39c12") if egt_val > 150 else QColor("#7f8c8d"))
            painter.setPen(egt_col)
            painter.drawText(int(cx - 38), crank_cy + 58, 76, 18, Qt.AlignCenter, f"EGT:{int(egt_val)}°C")

        # 4. Poros Engkol -> Clutch -> Propeller (Kanan)
        last_cx = start_x + (self.sim.num_cylinders - 1) * spacing
        clutch_x = last_cx + 58 * scale_x
        clutch_w = 42 * scale_x
        prop_x = 975 * scale_x

        painter.setPen(QPen(QColor("#95a5a6"), 6))
        painter.drawLine(QPointF(last_cx, crank_cy), QPointF(clutch_x, crank_cy))

        clutch_col = QColor("#27ae60") if self.sim.clutch_engaged else QColor("#7f8c8d")
        painter.setBrush(QBrush(clutch_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(int(clutch_x), crank_cy - 24, int(clutch_w), 48)

        painter.setPen(clutch_col)
        painter.drawText(int(clutch_x - 10), crank_cy - 42, int(clutch_w + 20), 16, Qt.AlignCenter, "CLUTCH")

        gap = 0 if self.sim.clutch_engaged else 8 * scale_x
        painter.setPen(QPen(QColor("#bdc3c7"), 6))
        painter.drawLine(QPointF(clutch_x + clutch_w + gap, crank_cy), QPointF(prop_x, crank_cy))

        painter.setPen(QPen(QColor("#f39c12"), 8, Qt.SolidLine, Qt.RoundCap))
        for b in range(4):
            brad = math.radians(self.sim.prop_angle + b * 90)
            bx = prop_x + 18 * math.cos(brad)
            by = crank_cy + 46 * math.sin(brad)
            painter.drawLine(QPointF(prop_x, crank_cy), QPointF(bx, by))

        painter.setBrush(QBrush(QColor("#ecf0f1")))
        painter.setPen(QPen(QColor("#2c3e50"), 2))
        painter.drawEllipse(QPointF(prop_x, crank_cy), 8, 8)

        painter.setPen(QColor("#f39c12"))
        painter.drawText(int(prop_x - 36), crank_cy + 58, 72, 18, Qt.AlignCenter, "PROPELLER")


class MarineEngineMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Marine Diesel Engine 6-Cylinder Simulator — PySide6 Edition")
        self.resize(1160, 790)
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #1b2631; color: #ecf0f1; font-family: Consolas; }
            QGroupBox {
                border: 1px solid #34495e; border-radius: 6px; margin-top: 10px;
                font-weight: bold; font-size: 11px; color: #00e5ff;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
            QPushButton {
                border: 1px solid #bdc3c7; border-radius: 5px; padding: 6px;
                font-weight: bold; font-size: 11px; color: white;
            }
            QPushButton:hover { border: 2px solid #ffffff; }
        """)

        # Parameter Fisika & Konfigurasi Mesin (6-Silinder In-Line)
        self.num_cylinders = 6
        self.idle_rpm = 600.0
        self.max_rpm = 1220.0
        self.overspeed_trip_rpm = 1150.0
        self.high_egt_alarm_c = 560.0
        self.high_egt_trip_c = 640.0
        self.crank_target_rpm = 180.0
        self.ignition_threshold_rpm = 150.0

        # Firing order standar 6-silinder 4-tak: 1-5-3-6-2-4 (interval 120°)
        self.firing_order = [1, 5, 3, 6, 2, 4]
        self.cylinder_phase_deg = [0.0] * self.num_cylinders
        for step, cyl_num in enumerate(self.firing_order):
            self.cylinder_phase_deg[cyl_num - 1] = (step * (720.0 / self.num_cylinders)) % 720.0

        # State Mesin & Aktuator
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        self.cyl_egt = [32.0] * self.num_cylinders
        self.state = "STOPPED"
        self.stop_reason = "NONE"
        self.stall_guard_armed = False

        # Shutdown Solenoid (Energize-to-Stop DC 24V -> Zero Delivery Fuel Rack)
        self.stop_solenoid_cmd = False        # Perintah solenoid (manual atau auto normal shutdown)
        self.stop_solenoid_energized = False  # Status aktual koil 24V
        self.normal_shutdown_seq = False      # Flag siklus normal shutdown: tahan solenoid s/d RPM == 0
        self.solenoid_energize_timer = 0.0    # Penghitung waktu aktif (batas maksimal 30 detik)
        self.solenoid_max_duty_sec = 30.0     # Proteksi termal koil solenoid
        self.solenoid_thermal_lockout = False
        self.fuel_rack_pos = 0.0              # 0% = Zero Delivery, 100% = Full Fuel

        self.rpm = 0.0
        self.crank_angle = 0.0
        self.prop_angle = 0.0
        self.throttle = 0.0
        self.prop_pitch = 100.0
        self.clutch_engaged = False

        # Fault & Telemetry Parameters
        self.intake_clog_pct = 0.0
        self.boost_pressure = 0.0
        self.oil_pressure = 0.0
        self.oil_fault_active = False
        self.coolant_temp = 32.0
        self.engine_load_pct = 0.0
        self.prop_power_kw = 0.0
        self.crank_timer = 0.0
        self.low_oil_timer = 0.0

        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.alarm_high_egt = False

        self.sound_gen = EngineSoundGenerator(self.cylinder_phase_deg)
        self._build_ui()

        self.last_time = time.time()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_loop)
        self.timer.start(20)  # ~50 FPS

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 10, 14, 10)
        main_layout.setSpacing(8)

        header_lbl = QLabel("MARINE MAIN PROPULSION ENGINE — 6-CYLINDER DIESEL (PySide6)")
        header_lbl.setAlignment(Qt.AlignCenter)
        header_lbl.setStyleSheet("background-color: #111820; color: #00e5ff; font-size: 14px; font-weight: bold; padding: 8px; border-radius: 4px;")
        main_layout.addWidget(header_lbl)

        self.canvas = EngineCanvasWidget(self)
        main_layout.addWidget(self.canvas)

        # Baris Tombol Injeksi Bahan Bakar Per Silinder (#1 - #6)
        cyl_bar_group = QGroupBox(" INDIVIDUAL CYLINDER FUEL INJECTION CONTROL (Click to Cut-Off / Restore) ")
        cyl_bar_layout = QHBoxLayout(cyl_bar_group)
        cyl_bar_layout.setContentsMargins(10, 12, 10, 8)
        self.cyl_buttons = []

        for i in range(self.num_cylinders):
            btn = QPushButton(f"CYL #{i+1}: FUEL ON")
            btn.setMinimumHeight(30)
            btn.clicked.connect(lambda checked=False, idx=i: self.toggle_single_cylinder(idx))
            cyl_bar_layout.addWidget(btn)
            self.cyl_buttons.append(btn)

        main_layout.addWidget(cyl_bar_group)

        # Panel Kontrol Bawah (4 Kolom)
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(10)

        # Kolom 1: Engine Control, Shutdown Solenoid & Preset Cut-Off
        ctrl_group = QGroupBox(" ENGINE & SHUTDOWN SOLENOID ")
        ctrl_layout = QVBoxLayout(ctrl_group)
        ctrl_layout.setSpacing(5)

        self.btn_start = QPushButton("START ENGINE (Electric Starter)")
        self.btn_start.setStyleSheet("background-color: #27ae60; font-size: 11px;")
        self.btn_start.setMinimumHeight(34)
        self.btn_start.clicked.connect(self.start_engine)
        ctrl_layout.addWidget(self.btn_start)

        # Tombol Shutdown Solenoid (Manual Override / Modbus Target)
        self.btn_stop_solenoid = QPushButton("STOP SOLENOID (24V): OFF\n[Spring Return - Rack Open]")
        self.btn_stop_solenoid.setStyleSheet("background-color: #34495e; font-size: 11px;")
        self.btn_stop_solenoid.setMinimumHeight(42)
        self.btn_stop_solenoid.clicked.connect(self.toggle_stop_solenoid)
        ctrl_layout.addWidget(self.btn_stop_solenoid)

        # Tombol Normal Shutdown (Auto-trigger Stop Solenoid hingga RPM == 0)
        self.btn_shutdown = QPushButton("NORMAL SHUTDOWN\n(Auto Stop Solenoid -> 0 RPM)")
        self.btn_shutdown.setStyleSheet("background-color: #922b21; font-size: 11px;")
        self.btn_shutdown.setMinimumHeight(38)
        self.btn_shutdown.clicked.connect(self.shutdown_engine)
        ctrl_layout.addWidget(self.btn_shutdown)

        self.btn_reset = QPushButton("RESET ALARM / TRIP / SOLENOID")
        self.btn_reset.setStyleSheet("background-color: #2980b9;")
        self.btn_reset.setMinimumHeight(30)
        self.btn_reset.clicked.connect(self.reset_alarms)
        ctrl_layout.addWidget(self.btn_reset)

        preset_row = QHBoxLayout()
        self.btn_all_on = QPushButton("ALL 6 ON")
        self.btn_cut2 = QPushButton("CUT 2 CYL")
        self.btn_cut3 = QPushButton("CUT 3 CYL")
        for b in (self.btn_all_on, self.btn_cut2, self.btn_cut3):
            b.setMinimumHeight(30)
            preset_row.addWidget(b)

        self.btn_all_on.clicked.connect(self.set_all_cylinders_on)
        self.btn_cut2.clicked.connect(lambda: self.cut_cylinders(2))
        self.btn_cut3.clicked.connect(lambda: self.cut_cylinders(3))
        ctrl_layout.addLayout(preset_row)

        bottom_layout.addWidget(ctrl_group, 2)

        # Kolom 2: Throttle & Propeller Pitch / Clutch
        prop_group = QGroupBox(" THROTTLE & PROPELLER ")
        prop_layout = QVBoxLayout(prop_group)
        sliders_hbox = QHBoxLayout()

        thr_vbox = QVBoxLayout()
        self.lbl_thr_val = QLabel("THR: 0%")
        self.lbl_thr_val.setAlignment(Qt.AlignCenter)
        self.lbl_thr_val.setStyleSheet("color: #00e5ff; font-weight: bold;")
        self.slider_throttle = QSlider(Qt.Vertical)
        self.slider_throttle.setRange(0, 100)
        self.slider_throttle.setValue(0)
        self.slider_throttle.valueChanged.connect(self._on_throttle_changed)
        thr_vbox.addWidget(self.lbl_thr_val)
        thr_vbox.addWidget(self.slider_throttle, alignment=Qt.AlignCenter)

        pitch_vbox = QVBoxLayout()
        self.lbl_pitch_val = QLabel("PITCH: 100%")
        self.lbl_pitch_val.setAlignment(Qt.AlignCenter)
        self.lbl_pitch_val.setStyleSheet("color: #f39c12; font-weight: bold;")
        self.slider_pitch = QSlider(Qt.Vertical)
        self.slider_pitch.setRange(50, 130)
        self.slider_pitch.setValue(100)
        self.slider_pitch.valueChanged.connect(self._on_pitch_changed)
        pitch_vbox.addWidget(self.lbl_pitch_val)
        pitch_vbox.addWidget(self.slider_pitch, alignment=Qt.AlignCenter)

        sliders_hbox.addLayout(thr_vbox)
        sliders_hbox.addLayout(pitch_vbox)
        prop_layout.addLayout(sliders_hbox)

        self.btn_clutch = QPushButton("CLUTCH: DISENGAGED")
        self.btn_clutch.setMinimumHeight(34)
        self.btn_clutch.clicked.connect(self.toggle_clutch)
        prop_layout.addWidget(self.btn_clutch)

        bottom_layout.addWidget(prop_group, 2)

        # Kolom 3: Engine & Propulsion Telemetry
        tele_group = QGroupBox(" ENGINE & SOLENOID TELEMETRY ")
        tele_layout = QGridLayout(tele_group)
        tele_layout.setVerticalSpacing(5)

        self.lbl_status = QLabel("STOPPED")
        self.lbl_rpm = QLabel("0.0 RPM  (Idle: 600)")
        self.lbl_solenoid_state = QLabel("DE-ENERGIZED (Rack Open)")
        self.lbl_active_cyl = QLabel("6 / 6 (NORMAL)")
        self.lbl_prop_load = QLabel("0.0 %  (0 kW)")
        self.lbl_boost = QLabel("0.00 Bar (CLEAN)")
        self.lbl_oil = QLabel("0.0 Bar")
        self.lbl_temp = QLabel("32.0 °C")
        self.lbl_stop_cause = QLabel("NONE")

        rows = [
            ("ENGINE STATUS :", self.lbl_status),
            ("ENGINE RPM    :", self.lbl_rpm),
            ("STOP SOLENOID :", self.lbl_solenoid_state),
            ("ACTIVE CYL    :", self.lbl_active_cyl),
            ("PROP LOAD     :", self.lbl_prop_load),
            ("CHARGE AIR    :", self.lbl_boost),
            ("LUBE OIL      :", self.lbl_oil),
            ("COOLANT TEMP  :", self.lbl_temp),
            ("LAST EVENT    :", self.lbl_stop_cause),
        ]
        for row_idx, (title_txt, val_lbl) in enumerate(rows):
            t_lbl = QLabel(title_txt)
            t_lbl.setStyleSheet("color: #bdc3c7; font-size: 11px;")
            val_lbl.setStyleSheet("font-size: 11px; font-weight: bold;")
            tele_layout.addWidget(t_lbl, row_idx, 0)
            tele_layout.addWidget(val_lbl, row_idx, 1)

        bottom_layout.addWidget(tele_group, 3)

        # Kolom 4: Safety Alarm & Fault Injection
        alarm_group = QGroupBox(" SAFETY PROTECTION & FAULT TEST ")
        alarm_layout = QVBoxLayout(alarm_group)
        alarm_layout.setSpacing(6)

        self.ind_overspeed = QLabel("OVERSPEED (>1150 RPM)\nNORMAL")
        self.ind_overspeed.setAlignment(Qt.AlignCenter)
        self.ind_overspeed.setMinimumHeight(36)
        alarm_layout.addWidget(self.ind_overspeed)

        self.ind_low_oil = QLabel("LOW LUBE OIL (<1.8 Bar)\nNORMAL")
        self.ind_low_oil.setAlignment(Qt.AlignCenter)
        self.ind_low_oil.setMinimumHeight(36)
        alarm_layout.addWidget(self.ind_low_oil)

        self.ind_high_egt = QLabel("HIGH EXH TEMP (>560°C)\nNORMAL")
        self.ind_high_egt.setAlignment(Qt.AlignCenter)
        self.ind_high_egt.setMinimumHeight(36)
        alarm_layout.addWidget(self.ind_high_egt)

        intake_box = QVBoxLayout()
        self.lbl_intake_clog = QLabel("AIR INTAKE CLOG: 0% (CLEAN)")
        self.lbl_intake_clog.setStyleSheet("color: #5dade2; font-weight: bold; font-size: 11px;")
        self.slider_intake = QSlider(Qt.Horizontal)
        self.slider_intake.setRange(0, 85)
        self.slider_intake.setValue(0)
        self.slider_intake.valueChanged.connect(self._on_intake_clog_changed)
        intake_box.addWidget(self.lbl_intake_clog)
        intake_box.addWidget(self.slider_intake)
        alarm_layout.addLayout(intake_box)

        self.btn_oil_fault = QPushButton("TEST: SIMULATE OIL LEAK")
        self.btn_oil_fault.setMinimumHeight(34)
        self.btn_oil_fault.clicked.connect(self.toggle_oil_fault)
        alarm_layout.addWidget(self.btn_oil_fault)

        bottom_layout.addWidget(alarm_group, 2)
        main_layout.addLayout(bottom_layout)

        self._refresh_button_styles()

    # --- Handler Kontrol Manual & API Solenoid ---
    def set_stop_solenoid(self, energized: bool, auto_sequence: bool = False):
        """Mengatur status perintah Shutdown Solenoid (bisa dipanggil UI, auto-shutdown, maupun Modbus nanti)."""
        if not auto_sequence:
            # Jika dikontrol manual dari tombol solenoid / Modbus, batalkan flag auto-release
            self.normal_shutdown_seq = False

        if self.stop_solenoid_cmd != energized:
            self.stop_solenoid_cmd = energized
            if energized:
                self.solenoid_energize_timer = 0.0
            else:
                self.solenoid_thermal_lockout = False
            self._refresh_button_styles()

    def toggle_stop_solenoid(self):
        self.set_stop_solenoid(not self.stop_solenoid_cmd, auto_sequence=False)

    def _on_throttle_changed(self, val):
        self.throttle = float(val)
        self.lbl_thr_val.setText(f"THR: {val}%")

    def _on_pitch_changed(self, val):
        self.prop_pitch = float(val)
        self.lbl_pitch_val.setText(f"PITCH: {val}%")

    def _on_intake_clog_changed(self, val):
        self.intake_clog_pct = float(val)
        if val == 0:
            self.lbl_intake_clog.setText("AIR INTAKE CLOG: 0% (CLEAN)")
            self.lbl_intake_clog.setStyleSheet("color: #5dade2; font-weight: bold; font-size: 11px;")
        elif val < 45:
            self.lbl_intake_clog.setText(f"AIR INTAKE CLOG: {val}% (DIRTY)")
            self.lbl_intake_clog.setStyleSheet("color: #f39c12; font-weight: bold; font-size: 11px;")
        else:
            self.lbl_intake_clog.setText(f"AIR INTAKE CLOG: {val}% (CHOKED!)")
            self.lbl_intake_clog.setStyleSheet("color: #ff2e2e; font-weight: bold; font-size: 11px;")

    def start_engine(self):
        if self.state == "TRIPPED":
            return
        if self.state in ("STOPPED", "SHUTDOWN") and self.rpm < 200:
            self.normal_shutdown_seq = False
            self.cyl_fuel_enabled = [True] * self.num_cylinders
            self.state = "CRANKING"
            self.stop_reason = "STARTING (SOLENOID LOCKED!)" if self.stop_solenoid_energized else "STARTING (ELECTRIC STARTER)"
            self.stall_guard_armed = False
            self.crank_timer = 0.0
            self.low_oil_timer = 0.0
            self._refresh_button_styles()

    def shutdown_engine(self):
        """
        Normal Shutdown:
        1. Turunkan throttle ke 0% & lepas clutch
        2. Aktifkan Stop Solenoid (24V) secara otomatis untuk memutus fuel rack ke 0%
        3. Tahan Stop Solenoid sampai RPM benar-benar turun ke 0, lalu lepas solenoid kembali
        """
        if self.state in ("CRANKING", "RUNNING") or self.rpm > 0.0:
            self.normal_shutdown_seq = True
            self.slider_throttle.setValue(0)
            self.clutch_engaged = False
            self.set_stop_solenoid(True, auto_sequence=True)
            self.state = "SHUTDOWN"
            self.stop_reason = "NORMAL SHUTDOWN (SOLENOID ACTIVE)"
            self._refresh_button_styles()

    def reset_alarms(self):
        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.alarm_high_egt = False
        self.low_oil_timer = 0.0
        self.normal_shutdown_seq = False
        self.solenoid_thermal_lockout = False
        self.solenoid_energize_timer = 0.0
        if self.state == "TRIPPED":
            self.state = "STOPPED" if self.rpm < 5 else "SHUTDOWN"
            self.stop_reason = "ALARM RESET"
        else:
            self.stop_reason = "NONE"
        self._refresh_button_styles()

    def toggle_clutch(self):
        if self.state == "RUNNING":
            self.clutch_engaged = not self.clutch_engaged
        else:
            self.clutch_engaged = False
        self._refresh_button_styles()

    def toggle_oil_fault(self):
        self.oil_fault_active = not self.oil_fault_active
        self._refresh_button_styles()

    def toggle_single_cylinder(self, idx):
        self.cyl_fuel_enabled[idx] = not self.cyl_fuel_enabled[idx]
        self._refresh_button_styles()

    def set_all_cylinders_on(self):
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        self._refresh_button_styles()

    def cut_cylinders(self, num_cut):
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        cut_indices = [1, 4] if num_cut == 2 else [1, 3, 5]
        for idx in cut_indices:
            self.cyl_fuel_enabled[idx] = False
        self._refresh_button_styles()

    def _trigger_auto_shutdown(self, reason):
        if self.state != "TRIPPED":
            self.normal_shutdown_seq = False
            self.state = "TRIPPED"
            self.stop_reason = reason
            self.slider_throttle.setValue(0)
            self.clutch_engaged = False
            self._refresh_button_styles()

    def _refresh_button_styles(self):
        for i, btn in enumerate(self.cyl_buttons):
            if self.cyl_fuel_enabled[i]:
                btn.setText(f"CYL #{i+1}: FUEL ON")
                btn.setStyleSheet("background-color: #27ae60; color: white;")
            else:
                btn.setText(f"CYL #{i+1}: CUT OFF")
                btn.setStyleSheet("background-color: #c0392b; color: white;")

        # Update tombol Shutdown Solenoid
        if self.solenoid_thermal_lockout:
            self.btn_stop_solenoid.setText("STOP SOLENOID: COIL TIMEOUT\n[Auto-Released >30s Protection]")
            self.btn_stop_solenoid.setStyleSheet("background-color: #d35400; color: white;")
        elif self.stop_solenoid_energized:
            rem = max(0.0, self.solenoid_max_duty_sec - self.solenoid_energize_timer)
            mode_lbl = "AUTO SHUTDOWN" if self.normal_shutdown_seq else "MANUAL HOLD"
            self.btn_stop_solenoid.setText(f"STOP SOLENOID (24V): {mode_lbl}\n[Fuel Rack 0% | Auto-Off: {rem:4.1f}s]")
            self.btn_stop_solenoid.setStyleSheet("background-color: #e74c3c; color: white; border: 2px solid #f1c40f;")
        else:
            self.btn_stop_solenoid.setText("STOP SOLENOID (24V): OFF\n[Spring Return - Rack Open]")
            self.btn_stop_solenoid.setStyleSheet("background-color: #34495e; color: white;")

        # Highlight tombol Normal Shutdown selama siklus menunggu RPM == 0 berlangsung
        if self.normal_shutdown_seq:
            self.btn_shutdown.setText("NORMAL SHUTDOWN ACTIVE\n(Holding Solenoid -> 0 RPM...)")
            self.btn_shutdown.setStyleSheet("background-color: #e67e22; color: white; border: 2px solid #f1c40f; font-size: 11px;")
        else:
            self.btn_shutdown.setText("NORMAL SHUTDOWN\n(Auto Stop Solenoid -> 0 RPM)")
            self.btn_shutdown.setStyleSheet("background-color: #922b21; color: white; font-size: 11px;")

        off_count = self.cyl_fuel_enabled.count(False)
        self.btn_all_on.setStyleSheet(f"background-color: {'#27ae60' if off_count == 0 else '#34495e'};")
        self.btn_cut2.setStyleSheet(f"background-color: {'#d35400' if off_count == 2 else '#34495e'};")
        self.btn_cut3.setStyleSheet(f"background-color: {'#c0392b' if off_count == 3 else '#34495e'};")

        if self.clutch_engaged:
            self.btn_clutch.setText("CLUTCH: ENGAGED (PROP ON)")
            self.btn_clutch.setStyleSheet("background-color: #27ae60;")
        else:
            self.btn_clutch.setText("CLUTCH: DISENGAGED")
            self.btn_clutch.setStyleSheet("background-color: #7f8c8d;")

        if self.oil_fault_active:
            self.btn_oil_fault.setText("OIL LEAK: ACTIVE (Click to Fix)")
            self.btn_oil_fault.setStyleSheet("background-color: #e74c3c;")
        else:
            self.btn_oil_fault.setText("TEST: SIMULATE OIL LEAK")
            self.btn_oil_fault.setStyleSheet("background-color: #8e44ad;")

    # --- Loop Fisika & Aktuator ---
    def _update_solenoid_and_rack(self, dt):
        """Simulasi koil Shutdown Solenoid 24V (Energize-to-Stop) dengan batas duty 30 detik."""
        if self.stop_solenoid_cmd and not self.solenoid_thermal_lockout:
            self.stop_solenoid_energized = True
            self.solenoid_energize_timer += dt
            if self.solenoid_energize_timer >= self.solenoid_max_duty_sec:
                self.stop_solenoid_energized = False
                self.stop_solenoid_cmd = False
                self.normal_shutdown_seq = False
                self.solenoid_thermal_lockout = True
                self.stop_reason = "SOLENOID COIL TIMEOUT (30s)"
            self._refresh_button_styles()
        else:
            self.stop_solenoid_energized = False
            if not self.stop_solenoid_cmd:
                self.solenoid_energize_timer = 0.0

        # Posisi Fuel Rack Pompa Injeksi (0% = Zero Delivery, 100% = Full Rack)
        if self.stop_solenoid_energized or self.state in ("STOPPED", "SHUTDOWN", "TRIPPED"):
            target_rack = 0.0
        elif self.state == "CRANKING":
            target_rack = 45.0
        else:
            target_rack = min(100.0, 22.0 + 0.65 * self.throttle + 0.25 * self.engine_load_pct)

        self.fuel_rack_pos += (target_rack - self.fuel_rack_pos) * 18.0 * dt
        if self.fuel_rack_pos < 0.5:
            self.fuel_rack_pos = 0.0

    def _update_physics(self, dt):
        self._update_solenoid_and_rack(dt)

        # Efek langsung Shutdown Solenoid: mendorong fuel rack ke 0% -> memutus pembakaran seketika
        if self.stop_solenoid_energized and self.state == "RUNNING":
            self.state = "SHUTDOWN"
            if not self.normal_shutdown_seq:
                self.stop_reason = "SHUTDOWN SOLENOID ACTIVATED"
            self.clutch_engaged = False
            self._refresh_button_styles()

        active_cyls = sum(self.cyl_fuel_enabled) if self.fuel_rack_pos > 1.0 else 0
        active_ratio = active_cyls / float(self.num_cylinders)
        clog_ratio = self.intake_clog_pct / 100.0

        # Jika kurang dari 2 silinder menyala saat running -> Stall
        if self.state == "RUNNING" and active_cyls < 2:
            self.state = "SHUTDOWN"
            self.stop_reason = "STALL (NO FUEL DELIVERY)"
            self.clutch_engaged = False
            self._refresh_button_styles()

        # Kalkulasi Beban Baling-Baling (Propeller Law)
        if self.clutch_engaged and self.state == "RUNNING":
            rpm_ratio = self.rpm / 1000.0
            pitch_factor = self.prop_pitch / 100.0
            self.engine_load_pct = min(100.0, (rpm_ratio ** 2) * 65.0 * pitch_factor)
            self.prop_power_kw = (rpm_ratio ** 3) * 2150.0 * pitch_factor
        else:
            self.engine_load_pct = 5.0 if self.state == "RUNNING" else 0.0
            self.prop_power_kw = 0.0

        # Tekanan Udara Bilas / Charge Air (Boost Pressure)
        if self.rpm > 50:
            clean_boost = ((self.rpm / self.max_rpm) ** 1.6) * (0.6 + 1.4 * (self.engine_load_pct / 100.0))
            target_boost = clean_boost * (1.0 - clog_ratio * 1.35) - (clog_ratio * 0.35 * (self.rpm / self.max_rpm))
        else:
            target_boost = 0.0
        self.boost_pressure += (target_boost - self.boost_pressure) * 3.0 * dt

        if self.state == "STOPPED":
            self.rpm = 0.0
            self.stall_guard_armed = False

        elif self.state == "CRANKING":
            self.crank_timer += dt
            crank_cap = self.crank_target_rpm * (1.0 - clog_ratio * 0.35)
            self.rpm += (crank_cap - self.rpm) * 3.5 * dt
            if (
                self.crank_timer >= 1.8
                and self.rpm >= self.ignition_threshold_rpm
                and active_cyls >= 3
                and not self.stop_solenoid_energized
            ):
                self.state = "RUNNING"
                self.stop_reason = "RUNNING NORMAL"
                self.stall_guard_armed = False
            elif self.stop_solenoid_energized:
                self.stop_reason = "CRANKING BLOCKED (SOLENOID ON)"

        elif self.state == "RUNNING":
            air_starvation_factor = 1.0 - (clog_ratio ** 1.4) * 0.58
            unloaded_target = (
                (self.idle_rpm + (self.throttle / 100.0) * (self.max_rpm - self.idle_rpm))
                * (0.45 + 0.55 * active_ratio)
                * air_starvation_factor
            )

            if self.clutch_engaged:
                torque_loss_mult = 1.0 + (clog_ratio ** 1.5) * 2.2
                prop_drag_drop = (self.engine_load_pct / 100.0) * (165.0 / max(0.35, active_ratio)) * torque_loss_mult
                target_rpm = max(250.0, unloaded_target - prop_drag_drop)
                inertia_factor = 1.1
            else:
                target_rpm = max(280.0, unloaded_target)
                inertia_factor = 2.4

            missing_cyls = self.num_cylinders - active_cyls
            choke_roughness = (clog_ratio ** 2) * 18.0 if clog_ratio > 0.4 else 0.0
            if missing_cyls > 0 or choke_roughness > 0:
                lope_freq = (self.rpm / 60.0) * 0.5
                roughness_amp = missing_cyls * 11.0 + choke_roughness
                oscillation = roughness_amp * math.sin(2 * math.pi * lope_freq * time.time())
                target_rpm += oscillation

            self.rpm += (target_rpm - self.rpm) * inertia_factor * dt

            if self.rpm >= 480.0:
                self.stall_guard_armed = True

            if self.stall_guard_armed and self.rpm < 330.0:
                self.state = "SHUTDOWN"
                self.stop_reason = "ENGINE STALL (AIR STARVATION / OVERLOAD)" if clog_ratio > 0.4 else "ENGINE STALL (OVERLOAD)"
                self.clutch_engaged = False
                self._refresh_button_styles()

        elif self.state in ("SHUTDOWN", "TRIPPED"):
            cut_drag = 62.0 if self.stop_solenoid_energized else 48.0
            self.rpm -= (cut_drag + self.rpm * 0.48) * dt
            if self.rpm <= 1.0:
                self.rpm = 0.0
                if self.state == "SHUTDOWN":
                    self.state = "STOPPED"
                    # Jika sedang dalam siklus Normal Shutdown, lepas Stop Solenoid otomatis saat RPM mencapai 0
                    if self.normal_shutdown_seq:
                        self.normal_shutdown_seq = False
                        self.stop_solenoid_cmd = False
                        self.stop_solenoid_energized = False
                        self.solenoid_energize_timer = 0.0
                        self.stop_reason = "NORMAL SHUTDOWN COMPLETE"
                        self._refresh_button_styles()

        # Update sudut engkol & baling-baling
        deg_per_sec = (self.rpm / 60.0) * 360.0
        self.crank_angle = (self.crank_angle + deg_per_sec * dt) % 720.0
        if self.clutch_engaged:
            self.prop_angle = (self.prop_angle + (deg_per_sec / 3.0) * dt) % 360.0

        # Update EGT per silinder
        max_egt_current = 0.0
        for i in range(self.num_cylinders):
            if self.state == "RUNNING" and self.cyl_fuel_enabled[i] and self.fuel_rack_pos > 1.0:
                overload_comp = 1.0 + (self.num_cylinders - active_cyls) * 0.07
                base_egt = 260.0 + (self.rpm / self.max_rpm) * 140.0 + self.engine_load_pct * 1.4
                fuel_demand = 0.35 + 0.65 * (self.throttle / 100.0) + 0.4 * (self.engine_load_pct / 100.0)
                rich_mixture_heat = (clog_ratio ** 1.3) * 320.0 * fuel_demand
                target_egt = base_egt * overload_comp + rich_mixture_heat
            elif self.rpm > 20:
                target_egt = 65.0
            else:
                target_egt = 32.0

            self.cyl_egt[i] += (target_egt - self.cyl_egt[i]) * 0.8 * dt
            if self.cyl_egt[i] > max_egt_current:
                max_egt_current = self.cyl_egt[i]

        # Tekanan Oli & Suhu Pendingin
        normal_oil = (self.rpm / self.idle_rpm) * 3.8 if self.rpm > 10 else 0.0
        target_oil = normal_oil * 0.25 if self.oil_fault_active else normal_oil
        self.oil_pressure += (target_oil - self.oil_pressure) * 2.5 * dt

        if self.state == "RUNNING":
            target_temp = 35.0 + (self.rpm / self.max_rpm) * 35.0 + (self.engine_load_pct / 100.0) * 22.0 + (clog_ratio * 14.0)
        else:
            target_temp = 32.0
        self.coolant_temp += (target_temp - self.coolant_temp) * 0.15 * dt

        # Evaluasi Sistem Proteksi & Alarm
        if self.rpm >= self.overspeed_trip_rpm:
            self.alarm_overspeed = True
            self._trigger_auto_shutdown("OVERSPEED TRIP (>1150 RPM)")

        if self.state == "RUNNING":
            self.low_oil_timer += dt
            if self.low_oil_timer > 1.5:
                if self.oil_pressure < 1.8:
                    self.alarm_low_oil = True
                if self.oil_pressure < 1.2:
                    self._trigger_auto_shutdown("LOW OIL TRIP (<1.2 Bar)")

            if max_egt_current >= self.high_egt_alarm_c:
                self.alarm_high_egt = True
            if max_egt_current >= self.high_egt_trip_c:
                self._trigger_auto_shutdown(f"HIGH EGT TRIP (>{int(self.high_egt_trip_c)}°C)")

        # Kirim parameter ke Audio Generator
        self.sound_gen.rpm = self.rpm
        self.sound_gen.state = self.state
        self.sound_gen.load_factor = self.engine_load_pct / 100.0
        self.sound_gen.intake_clog = clog_ratio
        self.sound_gen.fuel_rack_pos = self.fuel_rack_pos
        self.sound_gen.alarm_active = (self.alarm_overspeed or self.alarm_low_oil or self.alarm_high_egt)
        self.sound_gen.cyl_fuel_enabled = list(self.cyl_fuel_enabled)

    def _update_telemetry_ui(self):
        st_colors = {
            "STOPPED": "#95a5a6",
            "CRANKING": "#f39c12",
            "RUNNING": "#2ecc71",
            "SHUTDOWN": "#e67e22",
            "TRIPPED": "#ff2e2e"
        }
        self.lbl_status.setText(self.state)
        self.lbl_status.setStyleSheet(f"color: {st_colors[self.state]}; font-weight: bold; font-size: 12px;")

        self.lbl_rpm.setText(f"{self.rpm:6.1f} RPM  (Idle: 600)")
        self.lbl_rpm.setStyleSheet("color: #f1c40f; font-weight: bold; font-size: 12px;")

        # Status Shutdown Solenoid & Fuel Rack
        if self.solenoid_thermal_lockout:
            self.lbl_solenoid_state.setText("COIL TIMEOUT (Auto-Off)")
            self.lbl_solenoid_state.setStyleSheet("color: #e67e22; font-weight: bold;")
        elif self.stop_solenoid_energized:
            self.lbl_solenoid_state.setText("ENERGIZED 24V (Rack 0%)")
            self.lbl_solenoid_state.setStyleSheet("color: #ff2e2e; font-weight: bold;")
        else:
            self.lbl_solenoid_state.setText(f"IDLE (Rack {int(self.fuel_rack_pos)}%)")
            self.lbl_solenoid_state.setStyleSheet("color: #2ecc71; font-weight: bold;")

        active_cyls = sum(self.cyl_fuel_enabled) if self.fuel_rack_pos > 1.0 else 0
        cyl_col = "#2ecc71" if active_cyls == self.num_cylinders else ("#ff2e2e" if self.stop_solenoid_energized else "#f39c12")
        if self.stop_solenoid_energized:
            mode_tag = "ZERO DELIVERY"
        elif active_cyls == self.num_cylinders:
            mode_tag = "NORMAL"
        else:
            mode_tag = f"MISFIRE ({self.num_cylinders - active_cyls} CUT)"
        self.lbl_active_cyl.setText(f"{active_cyls} / {self.num_cylinders}  ({mode_tag})")
        self.lbl_active_cyl.setStyleSheet(f"color: {cyl_col}; font-weight: bold;")

        self.lbl_prop_load.setText(f"{self.engine_load_pct:5.1f} %  ({int(self.prop_power_kw)} kW)")
        self.lbl_prop_load.setStyleSheet("color: #1abc9c; font-weight: bold;")

        if self.boost_pressure < -0.05:
            boost_tag = "VACUUM / CLOGGED"
            boost_col = "#ff2e2e"
        elif self.intake_clog_pct >= 30:
            boost_tag = "RESTRICTED"
            boost_col = "#f39c12"
        else:
            boost_tag = "NORMAL"
            boost_col = "#5dade2"
        self.lbl_boost.setText(f"{self.boost_pressure:+5.2f} Bar ({boost_tag})")
        self.lbl_boost.setStyleSheet(f"color: {boost_col}; font-weight: bold;")

        oil_col = "#ff2e2e" if (self.oil_pressure < 1.8 and self.state == "RUNNING") else "#3498db"
        self.lbl_oil.setText(f"{self.oil_pressure:4.1f} Bar")
        self.lbl_oil.setStyleSheet(f"color: {oil_col}; font-weight: bold;")

        self.lbl_temp.setText(f"{self.coolant_temp:4.1f} °C")
        self.lbl_temp.setStyleSheet("color: #e67e22; font-weight: bold;")

        event_col = "#ff2e2e" if ("TRIP" in self.stop_reason or "STALL" in self.stop_reason or "SOLENOID" in self.stop_reason) else "#bdc3c7"
        self.lbl_stop_cause.setText(self.stop_reason)
        self.lbl_stop_cause.setStyleSheet(f"color: {event_col}; font-weight: bold;")

        # Indikator Alarm
        if self.alarm_overspeed:
            self.ind_overspeed.setText("OVERSPEED (>1150 RPM)\nALARM / TRIP!")
            self.ind_overspeed.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_overspeed.setText("OVERSPEED (>1150 RPM)\nNORMAL")
            self.ind_overspeed.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

        if self.alarm_low_oil:
            self.ind_low_oil.setText("LOW LUBE OIL (<1.8 Bar)\nALARM / TRIP!")
            self.ind_low_oil.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_low_oil.setText("LOW LUBE OIL (<1.8 Bar)\nNORMAL")
            self.ind_low_oil.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

        if self.alarm_high_egt:
            self.ind_high_egt.setText("HIGH EXH TEMP (>560°C)\nALARM / TRIP!")
            self.ind_high_egt.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_high_egt.setText("HIGH EXH TEMP (>560°C)\nNORMAL")
            self.ind_high_egt.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

    def _update_loop(self):
        now = time.time()
        dt = min(now - self.last_time, 0.05)
        self.last_time = now

        self._update_physics(dt)
        self._update_telemetry_ui()
        self.canvas.update()

    def closeEvent(self, event):
        self.timer.stop()
        self.sound_gen.stop()
        pygame.mixer.quit()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MarineEngineMainWindow()
    window.show()
    sys.exit(app.exec())