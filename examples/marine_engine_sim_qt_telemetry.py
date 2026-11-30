import sys
import math
import time
import threading
from collections import deque
import numpy as np
import pygame

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QPainterPath
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSlider, QGroupBox, QGridLayout, QSplitter
)

# Inisialisasi Audio Mixer Stereo 44.1 kHz
SAMPLE_RATE = 44100
pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=1024)


class EngineSoundGenerator:
    """Sintesis suara diesel 7-silinder berbasis sudut engkol 720° + buzzer alarm."""
    def __init__(self, cylinder_phase_deg):
        self.running = True
        self.rpm = 0.0
        self.load_factor = 0.0
        self.state = "STOPPED"
        self.alarm_active = False

        self.cyl_fuel_enabled = [True] * 7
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
                compression_pulse = 0.30 * (np.sin(3.5 * cycle_angles) ** 3)
                signal += starter_whir + compression_pulse
            else:
                load_boost = 1.0 + 0.45 * self.load_factor
                combustion_wave = np.zeros(num_samples, dtype=np.float64)

                for i in range(7):
                    local_angle = (cycle_angles + self.cyl_phase_rad[i]) % (4 * np.pi)
                    pumping_thump = 0.05 * np.cos(local_angle)

                    if self.cyl_fuel_enabled[i]:
                        fire_env = np.exp(-local_angle * 3.5) * (local_angle < 2.2)
                        pulse = fire_env * (
                            0.60 * np.sin(local_angle * 5.0)
                            + 0.32 * np.sin(local_angle * 10.0)
                            + 0.18 * np.random.normal(0, 0.35, num_samples)
                        )
                        combustion_wave += load_boost * pulse + pumping_thump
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
    """Canvas kustom QPainter untuk animasi Electric Starter, 7 Silinder, Clutch, & Propeller."""
    def __init__(self, sim_ref, parent=None):
        super().__init__(parent)
        self.sim = sim_ref
        self.setMinimumHeight(255)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()

        painter.fillRect(0, 0, w, h, QColor("#0b121a"))
        painter.setPen(QPen(QColor("#2c3e50"), 2))
        painter.drawRect(1, 1, w - 2, h - 2)

        font_bold = QFont("Consolas", 9, QFont.Bold)
        font_small = QFont("Consolas", 8, QFont.Bold)

        scale_x = w / 1040.0
        crank_cy = int(h * 0.72)

        # 1. Electric Motor Starter
        st_x = int(20 * scale_x)
        st_w = int(66 * scale_x)
        starter_col = QColor("#f39c12") if self.sim.state == "CRANKING" else QColor("#34495e")
        painter.setBrush(QBrush(starter_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(st_x, crank_cy - 22, st_w, 44)

        painter.setFont(font_small)
        painter.drawText(st_x, crank_cy - 22, st_w, 44, Qt.AlignCenter, "ELECTRIC\nSTARTER")

        pinion_w = int((14 if self.sim.state == "CRANKING" else 5) * scale_x)
        painter.setBrush(QBrush(QColor("#bdc3c7")))
        painter.setPen(Qt.NoPen)
        painter.drawRect(st_x + st_w, crank_cy - 8, pinion_w, 16)

        # 2. Flywheel
        fw_x = int(102 * scale_x)
        fw_w = int(13 * scale_x)
        painter.setBrush(QBrush(QColor("#7f8c8d")))
        painter.setPen(QPen(QColor("#ecf0f1"), 1))
        painter.drawRect(fw_x, crank_cy - 48, fw_w, 96)
        painter.setPen(QColor("#95a5a6"))
        painter.drawText(fw_x - 18, crank_cy + 50, 52, 16, Qt.AlignCenter, "FLYWHEEL")

        # 3. 7 Silinder In-Line
        start_x = 172 * scale_x
        spacing = 98 * scale_x
        crank_r = 22
        rod_len = 58
        piston_h = 24
        cyl_w = int(48 * scale_x)
        top_wall = crank_cy - 124
        liner_h = 92

        for i in range(self.sim.num_cylinders):
            cx = start_x + i * spacing
            deg = (self.sim.crank_angle + self.sim.cylinder_phase_deg[i]) % 720.0
            rad = math.radians(deg)
            fuel_ok = self.sim.cyl_fuel_enabled[i]

            pin_x = cx + crank_r * math.sin(rad)
            pin_y = crank_cy - crank_r * math.cos(rad)
            piston_y = pin_y - math.sqrt(rod_len**2 - (pin_x - cx)**2)

            if 0 <= deg < 180:
                stroke = "POWER" if fuel_ok else "NO FUEL"
                if self.sim.state == "RUNNING" and deg < 65 and fuel_ok:
                    c_col = QColor("#ff5722")
                else:
                    c_col = QColor("#3e2723") if fuel_ok else QColor("#16202a")
            elif 180 <= deg < 360:
                stroke = "EXHAUST"
                c_col = QColor("#3b3b3b")
            elif 360 <= deg < 540:
                stroke = "INTAKE"
                c_col = QColor("#1b4f72")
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
            painter.drawText(int(cx - 35), int(top_wall - 34), 70, 15, Qt.AlignCenter, f"CYL #{i+1}")

            painter.setFont(font_small)
            painter.setPen(QColor("#ecf0f1") if fuel_ok else QColor("#e74c3c"))
            painter.drawText(int(cx - 35), int(top_wall - 18), 70, 15, Qt.AlignCenter, stroke)

        # 4. Poros Engkol -> Clutch -> Propeller
        last_cx = start_x + (self.sim.num_cylinders - 1) * spacing
        clutch_x = last_cx + 50 * scale_x
        clutch_w = 40 * scale_x
        prop_x = 975 * scale_x

        painter.setPen(QPen(QColor("#95a5a6"), 6))
        painter.drawLine(QPointF(last_cx, crank_cy), QPointF(clutch_x, crank_cy))

        clutch_col = QColor("#27ae60") if self.sim.clutch_engaged else QColor("#7f8c8d")
        painter.setBrush(QBrush(clutch_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(int(clutch_x), crank_cy - 22, int(clutch_w), 44)

        painter.setPen(clutch_col)
        painter.drawText(int(clutch_x - 10), crank_cy - 38, int(clutch_w + 20), 15, Qt.AlignCenter, "CLUTCH")

        gap = 0 if self.sim.clutch_engaged else 8 * scale_x
        painter.setPen(QPen(QColor("#bdc3c7"), 6))
        painter.drawLine(QPointF(clutch_x + clutch_w + gap, crank_cy), QPointF(prop_x, crank_cy))

        painter.setPen(QPen(QColor("#f39c12"), 8, Qt.SolidLine, Qt.RoundCap))
        for b in range(4):
            brad = math.radians(self.sim.prop_angle + b * 90)
            bx = prop_x + 16 * math.cos(brad)
            by = crank_cy + 40 * math.sin(brad)
            painter.drawLine(QPointF(prop_x, crank_cy), QPointF(bx, by))

        painter.setBrush(QBrush(QColor("#ecf0f1")))
        painter.setPen(QPen(QColor("#2c3e50"), 2))
        painter.drawEllipse(QPointF(prop_x, crank_cy), 7, 7)

        painter.setPen(QColor("#f39c12"))
        painter.drawText(int(prop_x - 36), crank_cy + 48, 72, 16, Qt.AlignCenter, "PROPELLER")


class TelemetryChartsWidget(QWidget):
    """Panel Grafik Telemetri Real-Time: Tren RPM & Lube Oil + Bar Chart EGT 7 Silinder & Mean Line."""
    def __init__(self, sim_ref, parent=None):
        super().__init__(parent)
        self.sim = sim_ref
        self.setMinimumHeight(210)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()

        painter.fillRect(0, 0, w, h, QColor("#0b121a"))
        painter.setPen(QPen(QColor("#2c3e50"), 2))
        painter.drawRect(1, 1, w - 2, h - 2)

        # Bagi layar menjadi 2 area grafik berdampingan:
        # Kiri (58%): Real-Time Trend (RPM & Lube Oil Pressure)
        # Kanan (42%): Per-Cylinder EGT Bar Chart + Mean Line
        split_x = int(w * 0.58)
        self._draw_trend_chart(painter, QRectF(10, 8, split_x - 16, h - 16))
        self._draw_egt_bar_chart(painter, QRectF(split_x + 6, 8, w - split_x - 16, h - 16))

    def _draw_trend_chart(self, painter, rect):
        painter.fillRect(rect, QColor("#101923"))
        painter.setPen(QPen(QColor("#34495e"), 1))
        painter.drawRect(rect)

        font_title = QFont("Consolas", 9, QFont.Bold)
        font_axis = QFont("Consolas", 8)
        painter.setFont(font_title)

        # Header & Legenda
        painter.setPen(QColor("#ecf0f1"))
        painter.drawText(rect.left() + 8, rect.top() + 15, "REAL-TIME TREND (30s)")

        painter.setPen(QColor("#f1c40f"))
        painter.drawText(rect.left() + 185, rect.top() + 15, "— RPM (0-1300)")

        painter.setPen(QColor("#3498db"))
        painter.drawText(rect.left() + 315, rect.top() + 15, "— LUBE OIL (0-8 Bar)")

        # Area Plot Internal
        plot = QRectF(rect.left() + 44, rect.top() + 24, rect.width() - 82, rect.height() - 36)
        painter.fillRect(plot, QColor("#0a0f14"))

        # Grid Horizontal & Label Sumbu Y Kiri (RPM) + Kanan (Oil Bar)
        painter.setFont(font_axis)
        max_rpm_scale = 1300.0
        max_oil_scale = 8.0
        steps = 4
        for s in range(steps + 1):
            frac = s / steps
            y = plot.bottom() - frac * plot.height()

            painter.setPen(QPen(QColor("#1f2d3d"), 1, Qt.DashLine))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

            # Label Kiri: RPM
            rpm_val = int(frac * max_rpm_scale)
            painter.setPen(QColor("#f1c40f"))
            painter.drawText(QRectF(rect.left() + 2, y - 7, 38, 14), Qt.AlignRight | Qt.AlignVCenter, f"{rpm_val}")

            # Label Kanan: Oil Bar
            oil_val = frac * max_oil_scale
            painter.setPen(QColor("#3498db"))
            painter.drawText(QRectF(plot.right() + 4, y - 7, 32, 14), Qt.AlignLeft | Qt.AlignVCenter, f"{oil_val:.1f}")

        # Garis Batas Trip Overspeed (1150 RPM)
        y_trip_rpm = plot.bottom() - (1150.0 / max_rpm_scale) * plot.height()
        painter.setPen(QPen(QColor("#e74c3c"), 1, Qt.DotLine))
        painter.drawLine(QPointF(plot.left(), y_trip_rpm), QPointF(plot.right(), y_trip_rpm))

        # Garis Batas Low Oil Alarm (1.8 Bar)
        y_alarm_oil = plot.bottom() - (1.8 / max_oil_scale) * plot.height()
        painter.setPen(QPen(QColor("#e67e22"), 1, Qt.DotLine))
        painter.drawLine(QPointF(plot.left(), y_alarm_oil), QPointF(plot.right(), y_alarm_oil))

        # Gambar Kurva Historis RPM & Lube Oil
        rpm_hist = list(self.sim.rpm_history)
        oil_hist = list(self.sim.oil_history)
        n = len(rpm_hist)
        if n >= 2:
            max_pts = self.sim.history_maxlen
            dx = plot.width() / (max_pts - 1)
            start_offset = (max_pts - n) * dx

            path_rpm = QPainterPath()
            path_oil = QPainterPath()

            for idx in range(n):
                px = plot.left() + start_offset + idx * dx
                py_rpm = plot.bottom() - (min(max_rpm_scale, max(0.0, rpm_hist[idx])) / max_rpm_scale) * plot.height()
                py_oil = plot.bottom() - (min(max_oil_scale, max(0.0, oil_hist[idx])) / max_oil_scale) * plot.height()

                if idx == 0:
                    path_rpm.moveTo(px, py_rpm)
                    path_oil.moveTo(px, py_oil)
                else:
                    path_rpm.lineTo(px, py_rpm)
                    path_oil.lineTo(px, py_oil)

            painter.setPen(QPen(QColor("#f1c40f"), 2))
            painter.drawPath(path_rpm)

            painter.setPen(QPen(QColor("#3498db"), 2))
            painter.drawPath(path_oil)

    def _draw_egt_bar_chart(self, painter, rect):
        painter.fillRect(rect, QColor("#101923"))
        painter.setPen(QPen(QColor("#34495e"), 1))
        painter.drawRect(rect)

        font_title = QFont("Consolas", 9, QFont.Bold)
        font_axis = QFont("Consolas", 8)
        painter.setFont(font_title)

        egts = self.sim.cyl_egt
        mean_egt = sum(egts) / len(egts)

        painter.setPen(QColor("#ecf0f1"))
        painter.drawText(rect.left() + 8, rect.top() + 15, "CYLINDER EGT (°C)")

        painter.setPen(QColor("#00e5ff"))
        painter.drawText(rect.right() - 135, rect.top() + 15, f"MEAN: {mean_egt:5.1f}°C")

        plot = QRectF(rect.left() + 38, rect.top() + 24, rect.width() - 48, rect.height() - 42)
        painter.fillRect(plot, QColor("#0a0f14"))

        max_egt_scale = 650.0
        painter.setFont(font_axis)

        # Grid & Label Sumbu Y (0 - 650 °C)
        for temp_tick in (0, 150, 300, 450, 600):
            y = plot.bottom() - (temp_tick / max_egt_scale) * plot.height()
            painter.setPen(QPen(QColor("#1f2d3d"), 1, Qt.DashLine))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

            painter.setPen(QColor("#95a5a6"))
            painter.drawText(QRectF(rect.left() + 2, y - 7, 32, 14), Qt.AlignRight | Qt.AlignVCenter, f"{temp_tick}")

        # Pita Toleransi Deviasi Rata-Rata (±45°C)
        if mean_egt > 50:
            y_upper = plot.bottom() - (min(max_egt_scale, mean_egt + 45.0) / max_egt_scale) * plot.height()
            y_lower = plot.bottom() - (max(0.0, mean_egt - 45.0) / max_egt_scale) * plot.height()
            band_rect = QRectF(plot.left(), y_upper, plot.width(), y_lower - y_upper)
            painter.fillRect(band_rect, QColor(0, 229, 255, 22))

        # 7 Batang EGT Silinder
        bar_slot_w = plot.width() / 7.0
        bar_w = bar_slot_w * 0.56

        for i in range(7):
            val = min(max_egt_scale, max(0.0, egts[i]))
            bar_h = (val / max_egt_scale) * plot.height()
            bx = plot.left() + i * bar_slot_w + (bar_slot_w - bar_w) / 2.0
            by = plot.bottom() - bar_h

            fuel_ok = self.sim.cyl_fuel_enabled[i]
            deviation = abs(val - mean_egt)

            if not fuel_ok:
                bar_col = QColor("#566573")  # Abu-abu saat fuel cut-off
            elif self.sim.state == "RUNNING" and deviation > 45.0:
                bar_col = QColor("#e74c3c")  # Merah jika deviasi tinggi dari rata-rata
            elif val > 420.0:
                bar_col = QColor("#e67e22")  # Oranye beban panas tinggi
            else:
                bar_col = QColor("#2ecc71")  # Hijau normal

            painter.setBrush(QBrush(bar_col))
            painter.setPen(QPen(QColor("#ecf0f1"), 1))
            painter.drawRect(QRectF(bx, by, bar_w, bar_h))

            # Nilai suhu di atas batang
            painter.setPen(QColor("#ecf0f1"))
            painter.drawText(QRectF(bx - 6, by - 14, bar_w + 12, 13), Qt.AlignCenter, f"{int(val)}")

            # Label nomor silinder di bawah sumbu X
            lbl_col = QColor("#00e5ff") if fuel_ok else QColor("#e74c3c")
            painter.setPen(lbl_col)
            painter.drawText(QRectF(bx - 6, plot.bottom() + 2, bar_w + 12, 14), Qt.AlignCenter, f"#{i+1}")

        # Garis Rata-Rata (Mean EGT Line) melintang di atas batang
        y_mean = plot.bottom() - (min(max_egt_scale, mean_egt) / max_egt_scale) * plot.height()
        painter.setPen(QPen(QColor("#00e5ff"), 2, Qt.DashLine))
        painter.drawLine(QPointF(plot.left(), y_mean), QPointF(plot.right(), y_mean))


class MarineEngineMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Marine Diesel Engine 7-Cylinder Simulator — PySide6 + Real-Time Telemetry")
        self.resize(1160, 860)
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #1b2631; color: #ecf0f1; font-family: Consolas; }
            QGroupBox {
                border: 1px solid #34495e; border-radius: 6px; margin-top: 8px;
                font-weight: bold; font-size: 11px; color: #00e5ff;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
            QPushButton {
                border: 1px solid #bdc3c7; border-radius: 5px; padding: 5px;
                font-weight: bold; font-size: 11px; color: white;
            }
            QPushButton:hover { border: 2px solid #ffffff; }
        """)

        # Parameter Mesin
        self.num_cylinders = 7
        self.idle_rpm = 600.0
        self.max_rpm = 1220.0
        self.overspeed_trip_rpm = 1150.0
        self.crank_target_rpm = 180.0
        self.ignition_threshold_rpm = 150.0

        # Firing order 7-silinder 4-tak: 1-3-5-7-6-4-2
        self.firing_order = [1, 3, 5, 7, 6, 4, 2]
        self.cylinder_phase_deg = [0.0] * 7
        for step, cyl_num in enumerate(self.firing_order):
            self.cylinder_phase_deg[cyl_num - 1] = (step * (720.0 / 7.0)) % 720.0

        # State Mesin
        self.cyl_fuel_enabled = [True] * 7
        self.cyl_egt = [32.0] * 7
        self.state = "STOPPED"
        self.stop_reason = "NONE"
        self.stall_guard_armed = False

        self.rpm = 0.0
        self.crank_angle = 0.0
        self.prop_angle = 0.0
        self.throttle = 0.0
        self.prop_pitch = 100.0
        self.clutch_engaged = False

        self.oil_pressure = 0.0
        self.oil_fault_active = False
        self.coolant_temp = 32.0
        self.engine_load_pct = 0.0
        self.prop_power_kw = 0.0
        self.crank_timer = 0.0
        self.low_oil_timer = 0.0

        self.alarm_overspeed = False
        self.alarm_low_oil = False

        # Buffer Historis Telemetri (30 detik @ 10 Hz = 300 sampel)
        self.history_maxlen = 300
        self.rpm_history = deque(maxlen=self.history_maxlen)
        self.oil_history = deque(maxlen=self.history_maxlen)
        self._sample_accum = 0.0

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
        main_layout.setContentsMargins(12, 8, 12, 8)
        main_layout.setSpacing(6)

        # Header
        header_lbl = QLabel("MARINE MAIN PROPULSION ENGINE — 7-CYLINDER DIESEL + REAL-TIME TELEMETRY")
        header_lbl.setAlignment(Qt.AlignCenter)
        header_lbl.setStyleSheet("background-color: #111820; color: #00e5ff; font-size: 14px; font-weight: bold; padding: 6px; border-radius: 4px;")
        main_layout.addWidget(header_lbl)

        # Splitter Vertikal: Atas = Visualisasi Piston, Bawah = Grafik Telemetri Real-Time
        splitter = QSplitter(Qt.Vertical)
        self.canvas = EngineCanvasWidget(self)
        self.charts = TelemetryChartsWidget(self)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.charts)
        splitter.setSizes([265, 220])
        main_layout.addWidget(splitter, 1)

        # Baris Tombol Injeksi Bahan Bakar Per Silinder (#1 - #7)
        cyl_bar_group = QGroupBox(" INDIVIDUAL CYLINDER FUEL INJECTION CONTROL (Click to Cut-Off / Restore) ")
        cyl_bar_layout = QHBoxLayout(cyl_bar_group)
        cyl_bar_layout.setContentsMargins(8, 10, 8, 6)
        self.cyl_buttons = []

        for i in range(7):
            btn = QPushButton(f"CYL #{i+1}: FUEL ON")
            btn.setMinimumHeight(28)
            btn.clicked.connect(lambda checked=False, idx=i: self.toggle_single_cylinder(idx))
            cyl_bar_layout.addWidget(btn)
            self.cyl_buttons.append(btn)

        main_layout.addWidget(cyl_bar_group)

        # Panel Kontrol Bawah (4 Kolom)
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(10)

        # Kolom 1: Engine Control & Preset Cut-Off
        ctrl_group = QGroupBox(" ENGINE & CYLINDER MODE ")
        ctrl_layout = QVBoxLayout(ctrl_group)

        self.btn_start = QPushButton("START ENGINE (All 7 On)")
        self.btn_start.setStyleSheet("background-color: #27ae60;")
        self.btn_start.setMinimumHeight(36)
        self.btn_start.clicked.connect(self.start_engine)
        ctrl_layout.addWidget(self.btn_start)

        self.btn_shutdown = QPushButton("NORMAL SHUTDOWN")
        self.btn_shutdown.setStyleSheet("background-color: #c0392b;")
        self.btn_shutdown.setMinimumHeight(36)
        self.btn_shutdown.clicked.connect(self.shutdown_engine)
        ctrl_layout.addWidget(self.btn_shutdown)

        self.btn_reset = QPushButton("RESET ALARM / TRIP")
        self.btn_reset.setStyleSheet("background-color: #2980b9;")
        self.btn_reset.setMinimumHeight(32)
        self.btn_reset.clicked.connect(self.reset_alarms)
        ctrl_layout.addWidget(self.btn_reset)

        preset_row = QHBoxLayout()
        self.btn_all_on = QPushButton("ALL 7 ON")
        self.btn_cut3 = QPushButton("CUT 3 CYL")
        self.btn_cut4 = QPushButton("CUT 4 CYL")
        for b in (self.btn_all_on, self.btn_cut3, self.btn_cut4):
            b.setMinimumHeight(32)
            preset_row.addWidget(b)

        self.btn_all_on.clicked.connect(self.set_all_cylinders_on)
        self.btn_cut3.clicked.connect(lambda: self.cut_cylinders(3))
        self.btn_cut4.clicked.connect(lambda: self.cut_cylinders(4))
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
        tele_group = QGroupBox(" ENGINE & PROPULSION TELEMETRY ")
        tele_layout = QGridLayout(tele_group)
        tele_layout.setVerticalSpacing(5)

        self.lbl_status = QLabel("STOPPED")
        self.lbl_rpm = QLabel("0.0 RPM  (Idle: 600)")
        self.lbl_active_cyl = QLabel("7 / 7 (NORMAL)")
        self.lbl_prop_load = QLabel("0.0 %  (0 kW)")
        self.lbl_oil = QLabel("0.0 Bar")
        self.lbl_temp = QLabel("32.0 °C")
        self.lbl_stop_cause = QLabel("NONE")

        rows = [
            ("ENGINE STATUS :", self.lbl_status),
            ("ENGINE RPM    :", self.lbl_rpm),
            ("ACTIVE CYL    :", self.lbl_active_cyl),
            ("PROP LOAD     :", self.lbl_prop_load),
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

        self.ind_overspeed = QLabel("OVERSPEED (>1150 RPM)\nNORMAL")
        self.ind_overspeed.setAlignment(Qt.AlignCenter)
        self.ind_overspeed.setMinimumHeight(42)
        alarm_layout.addWidget(self.ind_overspeed)

        self.ind_low_oil = QLabel("LOW LUBE OIL (<1.8 Bar)\nNORMAL")
        self.ind_low_oil.setAlignment(Qt.AlignCenter)
        self.ind_low_oil.setMinimumHeight(42)
        alarm_layout.addWidget(self.ind_low_oil)

        alarm_layout.addStretch()

        self.btn_oil_fault = QPushButton("TEST: SIMULATE OIL LEAK")
        self.btn_oil_fault.setMinimumHeight(36)
        self.btn_oil_fault.clicked.connect(self.toggle_oil_fault)
        alarm_layout.addWidget(self.btn_oil_fault)

        bottom_layout.addWidget(alarm_group, 2)
        main_layout.addLayout(bottom_layout)

        self._refresh_button_styles()

    # --- Handler Kontrol ---
    def _on_throttle_changed(self, val):
        self.throttle = float(val)
        self.lbl_thr_val.setText(f"THR: {val}%")

    def _on_pitch_changed(self, val):
        self.prop_pitch = float(val)
        self.lbl_pitch_val.setText(f"PITCH: {val}%")

    def start_engine(self):
        if self.state == "TRIPPED":
            return
        if self.state in ("STOPPED", "SHUTDOWN") and self.rpm < 200:
            self.cyl_fuel_enabled = [True] * 7
            self.state = "CRANKING"
            self.stop_reason = "STARTING (ELECTRIC STARTER)"
            self.stall_guard_armed = False
            self.crank_timer = 0.0
            self.low_oil_timer = 0.0
            self._refresh_button_styles()

    def shutdown_engine(self):
        if self.state in ("CRANKING", "RUNNING"):
            self.state = "SHUTDOWN"
            self.stop_reason = "NORMAL SHUTDOWN"
            self.slider_throttle.setValue(0)
            self.clutch_engaged = False
            self._refresh_button_styles()

    def reset_alarms(self):
        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.low_oil_timer = 0.0
        if self.state == "TRIPPED":
            self.state = "STOPPED" if self.rpm < 5 else "SHUTDOWN"
            self.stop_reason = "ALARM RESET"
        else:
            self.stop_reason = "NONE"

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
        self.cyl_fuel_enabled = [True] * 7
        self._refresh_button_styles()

    def cut_cylinders(self, num_cut):
        self.cyl_fuel_enabled = [True] * 7
        cut_indices = [1, 3, 5] if num_cut == 3 else [1, 2, 4, 6]
        for idx in cut_indices:
            self.cyl_fuel_enabled[idx] = False
        self._refresh_button_styles()

    def _trigger_auto_shutdown(self, reason):
        if self.state != "TRIPPED":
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

        off_count = self.cyl_fuel_enabled.count(False)
        self.btn_all_on.setStyleSheet(f"background-color: {'#27ae60' if off_count == 0 else '#34495e'};")
        self.btn_cut3.setStyleSheet(f"background-color: {'#d35400' if off_count == 3 else '#34495e'};")
        self.btn_cut4.setStyleSheet(f"background-color: {'#c0392b' if off_count == 4 else '#34495e'};")

        if self.clutch_engaged:
            self.btn_clutch.setText("CLUTCH: ENGAGED (PROP ON)")
            self.btn_clutch.setStyleSheet("background-color: #27ae60;")
        else:
            self.btn_clutch.setText("CLUTCH: DISENGAGED")
            self.btn_clutch.setStyleSheet("background-color: #7f8c8d;")

        if self.oil_fault_active:
            self.btn_oil_fault.setText("OIL LEAK: ACTIVE (Fix)")
            self.btn_oil_fault.setStyleSheet("background-color: #e74c3c;")
        else:
            self.btn_oil_fault.setText("TEST: SIMULATE OIL LEAK")
            self.btn_oil_fault.setStyleSheet("background-color: #8e44ad;")

    # --- Loop Fisika & Update UI ---
    def _update_physics(self, dt):
        active_cyls = sum(self.cyl_fuel_enabled)
        active_ratio = active_cyls / 7.0

        if self.state == "RUNNING" and active_cyls < 2:
            self.state = "SHUTDOWN"
            self.stop_reason = "STALL (INSUFFICIENT FUEL)"
            self.clutch_engaged = False
            self._refresh_button_styles()

        if self.clutch_engaged and self.state == "RUNNING":
            rpm_ratio = self.rpm / 1000.0
            pitch_factor = self.prop_pitch / 100.0
            self.engine_load_pct = min(100.0, (rpm_ratio ** 2) * 65.0 * pitch_factor)
            self.prop_power_kw = (rpm_ratio ** 3) * 2500.0 * pitch_factor
        else:
            self.engine_load_pct = 5.0 if self.state == "RUNNING" else 0.0
            self.prop_power_kw = 0.0

        if self.state == "STOPPED":
            self.rpm = 0.0
            self.stall_guard_armed = False

        elif self.state == "CRANKING":
            self.crank_timer += dt
            self.rpm += (self.crank_target_rpm - self.rpm) * 3.5 * dt
            if self.crank_timer >= 1.8 and self.rpm >= self.ignition_threshold_rpm and active_cyls >= 3:
                self.state = "RUNNING"
                self.stop_reason = "RUNNING NORMAL"
                self.stall_guard_armed = False

        elif self.state == "RUNNING":
            unloaded_target = (self.idle_rpm + (self.throttle / 100.0) * (self.max_rpm - self.idle_rpm)) * (0.45 + 0.55 * active_ratio)

            if self.clutch_engaged:
                prop_drag_drop = (self.engine_load_pct / 100.0) * (165.0 / max(0.35, active_ratio))
                target_rpm = max(300.0, unloaded_target - prop_drag_drop)
                inertia_factor = 1.1
            else:
                target_rpm = max(360.0, unloaded_target)
                inertia_factor = 2.4

            missing_cyls = 7 - active_cyls
            if missing_cyls > 0:
                lope_freq = (self.rpm / 60.0) * 0.5
                roughness_amp = missing_cyls * 9.5
                oscillation = roughness_amp * math.sin(2 * math.pi * lope_freq * time.time())
                target_rpm += oscillation

            self.rpm += (target_rpm - self.rpm) * inertia_factor * dt

            if self.rpm >= 480.0:
                self.stall_guard_armed = True

            if self.stall_guard_armed and self.rpm < 330.0:
                self.state = "SHUTDOWN"
                self.stop_reason = "ENGINE STALL (OVERLOAD)"
                self.clutch_engaged = False
                self._refresh_button_styles()

        elif self.state in ("SHUTDOWN", "TRIPPED"):
            self.rpm -= (48.0 + self.rpm * 0.45) * dt
            if self.rpm <= 1.0:
                self.rpm = 0.0
                if self.state == "SHUTDOWN":
                    self.state = "STOPPED"

        deg_per_sec = (self.rpm / 60.0) * 360.0
        self.crank_angle = (self.crank_angle + deg_per_sec * dt) % 720.0
        if self.clutch_engaged:
            self.prop_angle = (self.prop_angle + (deg_per_sec / 3.0) * dt) % 360.0

        for i in range(7):
            if self.state == "RUNNING" and self.cyl_fuel_enabled[i]:
                overload_comp = 1.0 + (7 - active_cyls) * 0.06
                target_egt = (260.0 + (self.rpm / self.max_rpm) * 140.0 + self.engine_load_pct * 1.4) * overload_comp
            elif self.rpm > 20:
                target_egt = 65.0
            else:
                target_egt = 32.0
            self.cyl_egt[i] += (target_egt - self.cyl_egt[i]) * 0.8 * dt

        normal_oil = (self.rpm / self.idle_rpm) * 3.8 if self.rpm > 10 else 0.0
        target_oil = normal_oil * 0.25 if self.oil_fault_active else normal_oil
        self.oil_pressure += (target_oil - self.oil_pressure) * 2.5 * dt

        if self.state == "RUNNING":
            target_temp = 35.0 + (self.rpm / self.max_rpm) * 35.0 + (self.engine_load_pct / 100.0) * 22.0
        else:
            target_temp = 32.0
        self.coolant_temp += (target_temp - self.coolant_temp) * 0.15 * dt

        # Simpan sampel telemetri ke buffer historis setiap 0.1 detik (10 Hz)
        self._sample_accum += dt
        if self._sample_accum >= 0.1:
            self._sample_accum = 0.0
            self.rpm_history.append(self.rpm)
            self.oil_history.append(self.oil_pressure)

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

        self.sound_gen.rpm = self.rpm
        self.sound_gen.state = self.state
        self.sound_gen.load_factor = self.engine_load_pct / 100.0
        self.sound_gen.alarm_active = (self.alarm_overspeed or self.alarm_low_oil)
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

        active_cyls = sum(self.cyl_fuel_enabled)
        cyl_col = "#2ecc71" if active_cyls == 7 else "#f39c12"
        mode_tag = "NORMAL" if active_cyls == 7 else f"MISFIRE ({7 - active_cyls} CUT)"
        self.lbl_active_cyl.setText(f"{active_cyls} / 7  ({mode_tag})")
        self.lbl_active_cyl.setStyleSheet(f"color: {cyl_col}; font-weight: bold;")

        self.lbl_prop_load.setText(f"{self.engine_load_pct:5.1f} %  ({int(self.prop_power_kw)} kW)")
        self.lbl_prop_load.setStyleSheet("color: #1abc9c; font-weight: bold;")

        oil_col = "#ff2e2e" if (self.oil_pressure < 1.8 and self.state == "RUNNING") else "#3498db"
        self.lbl_oil.setText(f"{self.oil_pressure:4.1f} Bar")
        self.lbl_oil.setStyleSheet(f"color: {oil_col}; font-weight: bold;")

        self.lbl_temp.setText(f"{self.coolant_temp:4.1f} °C")
        self.lbl_temp.setStyleSheet("color: #e67e22; font-weight: bold;")

        event_col = "#ff2e2e" if ("TRIP" in self.stop_reason or "STALL" in self.stop_reason) else "#bdc3c7"
        self.lbl_stop_cause.setText(self.stop_reason)
        self.lbl_stop_cause.setStyleSheet(f"color: {event_col}; font-weight: bold;")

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

    def _update_loop(self):
        now = time.time()
        dt = min(now - self.last_time, 0.05)
        self.last_time = now

        self._update_physics(dt)
        self._update_telemetry_ui()
        self.canvas.update()
        self.charts.update()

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