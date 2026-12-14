import sys
import json
import socket
from datetime import datetime
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QGroupBox, QLabel, QPushButton, QSlider, QComboBox,
    QProgressBar, QTextEdit, QCheckBox, QFrame
)


class TrawlInstructorStation(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Trawl Simulator - Instructor Operator Station (Setting Scenario)")
        self.resize(1360, 820)

        # Konfigurasi jaringan ke Unity3D (UDP)
        self.unity_ip = "127.0.0.1"
        self.unity_port = 5055
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        # State simulasi
        self.sim_running = False
        self.warp_port_m = 0.0
        self.warp_stbd_m = 0.0
        self.winch_speed = 0.0  # m/menit
        self.current_stage_idx = 0

        self.stages = [
            "1. Pre-Check Winch & Deck",
            "2. Cod-End & Net Deployment",
            "3. Otter Board Hook-Up & Release",
            "4. Curtain Transition (Physical -> 3D)",
            "5. Paying Out Warp (Shooting)",
            "6. Stabilized Towing Depth"
        ]

        self._apply_dark_theme()
        self._init_ui()

        # Timer update simulasi & kirim data ke Unity3D (20 Hz)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_simulation)
        self.timer.start(50)

    def _apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #0b121a;
                color: #e2e8f0;
                font-family: 'Segoe UI', sans-serif;
                font-size: 13px;
            }
            QGroupBox {
                background-color: #111c29;
                border: 1px solid #1e324a;
                border-radius: 6px;
                margin-top: 12px;
                padding-top: 14px;
                font-weight: bold;
                color: #38bdf8;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
            }
            QPushButton {
                background-color: #1e293b;
                border: 1px solid #334155;
                border-radius: 4px;
                padding: 7px 14px;
                color: #f8fafc;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #29384e;
                border-color: #38bdf8;
            }
            QPushButton#btnStart {
                background-color: #0f766e;
                border-color: #14b8a6;
            }
            QPushButton#btnStart:hover {
                background-color: #115e59;
            }
            QPushButton#btnStop {
                background-color: #991b1b;
                border-color: #ef4444;
            }
            QPushButton#btnFault {
                background-color: #7c2d12;
                border-color: #f97316;
                text-align: left;
            }
            QPushButton#btnFault:checked {
                background-color: #dc2626;
                border-color: #fca5a5;
            }
            QProgressBar {
                border: 1px solid #1e324a;
                border-radius: 4px;
                background-color: #080f19;
                text-align: center;
                height: 18px;
            }
            QProgressBar::chunk {
                background-color: #0284c7;
            }
            QTextEdit {
                background-color: #080f19;
                border: 1px solid #1e324a;
                border-radius: 4px;
                font-family: 'Consolas', monospace;
                font-size: 12px;
                color: #94a3b8;
            }
        """)

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setSpacing(10)

        # --- TOP BAR: Status Skenario & Kontrol Utama ---
        top_bar = QFrame()
        top_bar.setStyleSheet("background-color: #111c29; border: 1px solid #1e324a; border-radius: 6px;")
        top_layout = QHBoxLayout(top_bar)

        title_lbl = QLabel("SCENARIO: TRAWL SETTING (PENURUNAN JARING)")
        title_lbl.setFont(QFont("Segoe UI", 14, QFont.Bold))
        title_lbl.setStyleSheet("color: #f8fafc; border: none;")

        self.lbl_unity_status = QLabel("UNITY3D UDP: 127.0.0.1:5055 [READY]")
        self.lbl_unity_status.setStyleSheet("color: #22c55e; font-weight: bold; border: none;")

        self.btn_start = QPushButton("START SCENARIO")
        self.btn_start.setObjectName("btnStart")
        self.btn_start.clicked.connect(self._toggle_simulation)

        self.btn_reset = QPushButton("RESET")
        self.btn_reset.clicked.connect(self._reset_simulation)

        top_layout.addWidget(title_lbl)
        top_layout.addStretch()
        top_layout.addWidget(self.lbl_unity_status)
        top_layout.addSpacing(20)
        top_layout.addWidget(self.btn_start)
        top_layout.addWidget(self.btn_reset)
        main_layout.addWidget(top_bar)

        # --- GRID UTAMA (3 Kolom) ---
        grid = QGridLayout()
        grid.setSpacing(10)

        # KOLOM 1: Lingkungan Laut & Target Ikan (Kirim ke Unity3D)
        grp_env = QGroupBox("1. Environment & Sea State (Unity3D Visual)")
        env_layout = QVBoxLayout(grp_env)

        self.slider_wave = self._create_slider(env_layout, "Wave Height (m)", 0, 50, 12, scale=0.1)
        self.slider_current = self._create_slider(env_layout, "Current Speed (knots)", 0, 40, 15, scale=0.1)
        self.slider_depth = self._create_slider(env_layout, "Sea Depth (m)", 30, 300, 120, scale=1.0)

        env_layout.addWidget(QLabel("Weather / Visibility:"))
        self.combo_weather = QComboBox()
        self.combo_weather.addItems(["Clear Day", "Overcast / Choppy", "Dusk / Low Light", "Night (Deck Floodlights)"])
        self.combo_weather.currentTextChanged.connect(lambda w: self._log(f"Weather changed to: {w}"))
        env_layout.addWidget(self.combo_weather)

        self.chk_fish_school = QCheckBox("Spawn Target Fish School (80m Depth)")
        self.chk_fish_school.setChecked(True)
        env_layout.addWidget(self.chk_fish_school)
        env_layout.addStretch()

        # KOLOM 2: Tahapan Prosedur & Telemetri Deck Fisik
        grp_proc = QGroupBox("2. Shooting Procedure & Physical Deck Telemetry")
        proc_layout = QVBoxLayout(grp_proc)

        proc_layout.addWidget(QLabel("Current Operational Stage:"))
        self.stage_labels = []
        for idx, st in enumerate(self.stages):
            lbl = QLabel(f"  {st}")
            lbl.setStyleSheet("padding: 5px; border-radius: 4px; background-color: #080f19;")
            proc_layout.addWidget(lbl)
            self.stage_labels.append(lbl)

        btn_stage_row = QHBoxLayout()
        btn_prev_stage = QPushButton("<< Prev Stage")
        btn_prev_stage.clicked.connect(lambda: self._change_stage(-1))
        btn_next_stage = QPushButton("Next Stage (Manual Override) >>")
        btn_next_stage.clicked.connect(lambda: self._change_stage(1))
        btn_stage_row.addWidget(btn_prev_stage)
        btn_stage_row.addWidget(btn_next_stage)
        proc_layout.addLayout(btn_stage_row)

        proc_layout.addSpacing(10)
        proc_layout.addWidget(QLabel("Physical Winch & Warp Feedback (Simulated Sensor):"))

        self.lbl_port_warp = QLabel("Port Warp Out: 0.0 m")
        self.bar_port_warp = QProgressBar()
        self.bar_port_warp.setRange(0, 300)

        self.lbl_stbd_warp = QLabel("Starboard Warp Out: 0.0 m")
        self.bar_stbd_warp = QProgressBar()
        self.bar_stbd_warp.setRange(0, 300)

        proc_layout.addWidget(self.lbl_port_warp)
        proc_layout.addWidget(self.bar_port_warp)
        proc_layout.addWidget(self.lbl_stbd_warp)
        proc_layout.addWidget(self.bar_stbd_warp)

        # Simulasi input winch fisik (untuk pengujian tanpa PLC)
        self.slider_sim_winch = self._create_slider(
            proc_layout, "Test Input: Physical Winch Pay-Out Speed (m/min)", 0, 60, 0, scale=1.0
        )

        # KOLOM 3: Fault Injection & Evaluasi Trainee
        grp_fault = QGroupBox("3. Fault Injection & Trainee Evaluation")
        fault_layout = QVBoxLayout(grp_fault)

        faults = [
            ("FAULT: Otter Board Crossed / Inverted", "otter_crossed"),
            ("FAULT: Port Winch Brake Slip", "brake_slip"),
            ("FAULT: Uneven Warp Tension (Asymmetric)", "uneven_warp"),
            ("FAULT: Net Snagged on Seabed Debris", "net_snag")
        ]
        self.fault_buttons = {}
        for label, key in faults:
            btn = QPushButton(label)
            btn.setObjectName("btnFault")
            btn.setCheckable(True)
            btn.toggled.connect(lambda checked, k=key, l=label: self._on_fault_toggled(k, l, checked))
            fault_layout.addWidget(btn)
            self.fault_buttons[key] = btn

        fault_layout.addSpacing(10)
        fault_layout.addWidget(QLabel("Quick Evaluation Notes:"))
        eval_row = QHBoxLayout()
        btn_good = QPushButton("+ Good Procedure")
        btn_good.clicked.connect(lambda: self._log("[EVAL] Trainee executed procedure accurately."))
        btn_warn = QPushButton("! Safety Violation")
        btn_warn.clicked.connect(lambda: self._log("[EVAL - WARNING] Unsafe deck/winch operation detected!"))
        eval_row.addWidget(btn_good)
        eval_row.addWidget(btn_warn)
        fault_layout.addLayout(eval_row)

        fault_layout.addWidget(QLabel("Session Event & Telemetry Log:"))
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        fault_layout.addWidget(self.log_box)

        grid.addWidget(grp_env, 0, 0)
        grid.addWidget(grp_proc, 0, 1)
        grid.addWidget(grp_fault, 0, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)

        main_layout.addLayout(grid)
        self._highlight_stage()
        self._log("Instructor Station initialized. Ready to start Trawl Setting scenario.")

    def _create_slider(self, parent_layout, title, min_v, max_v, init_v, scale=1.0):
        lbl = QLabel(f"{title}: {init_v * scale:.1f}")
        slider = QSlider(Qt.Horizontal)
        slider.setRange(min_v, max_v)
        slider.setValue(init_v)
        slider.valueChanged.connect(lambda val: lbl.setText(f"{title}: {val * scale:.1f}"))
        parent_layout.addWidget(lbl)
        parent_layout.addWidget(slider)
        return slider

    def _toggle_simulation(self):
        self.sim_running = not self.sim_running
        if self.sim_running:
            self.btn_start.setText("PAUSE SCENARIO")
            self.btn_start.setObjectName("btnStop")
            self._log("Scenario STARTED.")
        else:
            self.btn_start.setText("RESUME SCENARIO")
            self.btn_start.setObjectName("btnStart")
            self._log("Scenario PAUSED.")
        self.btn_start.setStyle(self.btn_start.style())

    def _reset_simulation(self):
        self.sim_running = False
        self.warp_port_m = 0.0
        self.warp_stbd_m = 0.0
        self.current_stage_idx = 0
        self.slider_sim_winch.setValue(0)
        for btn in self.fault_buttons.values():
            btn.setChecked(False)
        self.btn_start.setText("START SCENARIO")
        self.btn_start.setObjectName("btnStart")
        self.btn_start.setStyle(self.btn_start.style())
        self._highlight_stage()
        self._log("Scenario RESET to initial deck state.")

    def _change_stage(self, delta):
        new_idx = max(0, min(len(self.stages) - 1, self.current_stage_idx + delta))
        if new_idx != self.current_stage_idx:
            self.current_stage_idx = new_idx
            self._highlight_stage()
            self._log(f"Stage transitioned to: {self.stages[self.current_stage_idx]}")

    def _highlight_stage(self):
        for idx, lbl in enumerate(self.stage_labels):
            if idx == self.current_stage_idx:
                lbl.setStyleSheet(
                    "padding: 5px; border-radius: 4px; background-color: #0284c7; "
                    "color: #ffffff; font-weight: bold;"
                )
            elif idx < self.current_stage_idx:
                lbl.setStyleSheet(
                    "padding: 5px; border-radius: 4px; background-color: #064e3b; color: #a7f3d0;"
                )
            else:
                lbl.setStyleSheet(
                    "padding: 5px; border-radius: 4px; background-color: #080f19; color: #64748b;"
                )

    def _on_fault_toggled(self, key, label, active):
        state = "ACTIVATED" if active else "CLEARED"
        self._log(f"{label} -> {state}")

    def _log(self, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.append(f"[{ts}] {msg}")

    def _update_simulation(self):
        if self.sim_running:
            dt = 0.05  # 50 ms
            speed_m_per_sec = self.slider_sim_winch.value() / 60.0

            # Tambahan slip jika fault brake aktif
            port_extra = 0.4 if self.fault_buttons["brake_slip"].isChecked() else 0.0
            stbd_factor = 0.75 if self.fault_buttons["uneven_warp"].isChecked() else 1.0

            self.warp_port_m = min(300.0, self.warp_port_m + (speed_m_per_sec + port_extra) * dt)
            self.warp_stbd_m = min(300.0, self.warp_stbd_m + (speed_m_per_sec * stbd_factor) * dt)

            # Otomatis naik tahap berdasarkan panjang uluran warp
            if self.warp_port_m > 15.0 and self.current_stage_idx < 3:
                self.current_stage_idx = 3  # Curtain Transition
                self._highlight_stage()
                self._log("Net & Otter Boards passed curtain threshold -> 3D underwater view active.")
            elif self.warp_port_m > 40.0 and self.current_stage_idx == 3:
                self.current_stage_idx = 4  # Paying Out Warp
                self._highlight_stage()
            elif self.warp_port_m >= 220.0 and self.current_stage_idx == 4:
                self.current_stage_idx = 5  # Stabilized Towing
                self._highlight_stage()

        self.lbl_port_warp.setText(f"Port Warp Out: {self.warp_port_m:.1f} m")
        self.bar_port_warp.setValue(int(self.warp_port_m))
        self.lbl_stbd_warp.setText(f"Starboard Warp Out: {self.warp_stbd_m:.1f} m")
        self.bar_stbd_warp.setValue(int(self.warp_stbd_m))

        # Kirim paket state ke Unity3D
        payload = {
            "running": self.sim_running,
            "stage": self.current_stage_idx,
            "wave_height": round(self.slider_wave.value() * 0.1, 2),
            "current_speed": round(self.slider_current.value() * 0.1, 2),
            "sea_depth": self.slider_depth.value(),
            "weather": self.combo_weather.currentText(),
            "fish_school": self.chk_fish_school.isChecked(),
            "warp_port_m": round(self.warp_port_m, 2),
            "warp_stbd_m": round(self.warp_stbd_m, 2),
            "faults": {k: btn.isChecked() for k, btn in self.fault_buttons.items()}
        }
        try:
            self.sock.sendto(json.dumps(payload).encode("utf-8"), (self.unity_ip, self.unity_port))
        except OSError:
            pass


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = TrawlInstructorStation()
    window.show()
    sys.exit(app.exec())