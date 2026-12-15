import sys
import math
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtNetwork import QTcpServer, QHostAddress
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QTextEdit,
    QLabel, QSlider, QDoubleSpinBox, QGroupBox, QGridLayout, QCheckBox, QPushButton
)
from nmea_codec import build_nmea_sentence


class TrawlNmeaServer(QWidget):
    def __init__(self, host="127.0.0.1", port=5050):
        super().__init__()
        self.setWindowTitle(f"Simrad NMEA 0183 Trawl Server - TCP ({host}:{port})")
        self.setStyleSheet("background-color: #f4f6f8; color: #1c446e;")

        self.host = host
        self.port = port
        self.clients = []
        self.phase = 0.0

        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._on_new_connection)

        self._setup_ui()
        self._start_server()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._broadcast_tick)
        self.timer.start(100)  # 10 Hz standar NMEA maritim

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # Status Jaringan
        net_group = QGroupBox("Status Jaringan TCP (NMEA 0183 Stream)")
        net_layout = QHBoxLayout(net_group)
        self.lbl_status = QLabel("Menyiapkan server...")
        self.lbl_status.setStyleSheet("font-weight: bold;")
        self.lbl_clients = QLabel("Client terhubung: 0")
        net_layout.addWidget(self.lbl_status)
        net_layout.addStretch()
        net_layout.addWidget(self.lbl_clients)
        layout.addWidget(net_group)

        # Panel Kontrol Geometri
        ctrl_group = QGroupBox("Kontrol Simulasi Sensor Trawl")
        grid = QGridLayout(ctrl_group)

        self.spread_slider, self.spread_spin = self._create_pair(10.0, 50.0, 24.9, " m")
        grid.addWidget(QLabel("Door Spread (S):"), 0, 0)
        grid.addWidget(self.spread_slider, 0, 1)
        grid.addWidget(self.spread_spin, 0, 2)

        self.port_slider, self.port_spin = self._create_pair(20.0, 60.0, 34.3, " m")
        grid.addWidget(QLabel("Port Warp (Kiri):"), 1, 0)
        grid.addWidget(self.port_slider, 1, 1)
        grid.addWidget(self.port_spin, 1, 2)

        self.stbd_slider, self.stbd_spin = self._create_pair(20.0, 60.0, 34.0, " m")
        grid.addWidget(QLabel("Stbd Warp (Kanan):"), 2, 0)
        grid.addWidget(self.stbd_slider, 2, 1)
        grid.addWidget(self.stbd_spin, 2, 2)

        self.flow_slider, self.flow_spin = self._create_pair(0.0, 5.0, 1.5, " kn")
        grid.addWidget(QLabel("Flow Speed (F1):"), 3, 0)
        grid.addWidget(self.flow_slider, 3, 1)
        grid.addWidget(self.flow_spin, 3, 2)

        self.open_slider, self.open_spin = self._create_pair(2.0, 25.0, 14.8, " m")
        grid.addWidget(QLabel("Vertical Opening (H):"), 4, 0)
        grid.addWidget(self.open_slider, 4, 1)
        grid.addWidget(self.open_spin, 4, 2)

        self.clear_slider, self.clear_spin = self._create_pair(0.0, 15.0, 0.4, " m")
        grid.addWidget(QLabel("Ground Clearance (G):"), 5, 0)
        grid.addWidget(self.clear_slider, 5, 1)
        grid.addWidget(self.clear_spin, 5, 2)

        bottom_bar = QHBoxLayout()
        self.lbl_diff = QLabel("Selisih Warp: -0.3 m (Seimbang)")
        self.lbl_diff.setStyleSheet("font-weight: bold; color: #2c5e3b;")
        self.chk_anim = QCheckBox("Gelombang Arus")
        self.chk_anim.setChecked(True)
        btn_reset = QPushButton("Reset")
        btn_reset.clicked.connect(self._reset_defaults)

        bottom_bar.addWidget(self.lbl_diff)
        bottom_bar.addStretch()
        bottom_bar.addWidget(self.chk_anim)
        bottom_bar.addWidget(btn_reset)
        grid.addLayout(bottom_bar, 6, 0, 1, 3)

        layout.addWidget(ctrl_group)

        # Monitor Live NMEA Output
        nmea_group = QGroupBox("Transmitted NMEA 0183 Sentences")
        nmea_layout = QVBoxLayout(nmea_group)
        self.txt_nmea = QTextEdit()
        self.txt_nmea.setReadOnly(True)
        self.txt_nmea.setFixedHeight(68)
        self.txt_nmea.setFont(QFont("Consolas", 10))
        self.txt_nmea.setStyleSheet("background-color: #16222f; color: #5ce68a; border-radius: 4px;")
        nmea_layout.addWidget(self.txt_nmea)
        layout.addWidget(nmea_group)

        for spin in (self.spread_spin, self.port_spin, self.stbd_spin,
                     self.flow_spin, self.open_spin, self.clear_spin):
            spin.valueChanged.connect(self._on_param_changed)

    def _create_pair(self, min_val, max_val, init_val, suffix):
        slider = QSlider(Qt.Horizontal)
        slider.setRange(int(min_val * 10), int(max_val * 10))
        slider.setValue(int(init_val * 10))

        spin = QDoubleSpinBox()
        spin.setRange(min_val, max_val)
        spin.setSingleStep(0.1)
        spin.setDecimals(1)
        spin.setSuffix(suffix)
        spin.setValue(init_val)
        spin.setFixedWidth(85)

        slider.valueChanged.connect(lambda v: spin.setValue(v / 10.0))
        spin.valueChanged.connect(lambda v: slider.setValue(int(round(v * 10))))
        return slider, spin

    def _reset_defaults(self):
        self.spread_spin.setValue(24.9)
        self.port_spin.setValue(34.3)
        self.stbd_spin.setValue(34.0)
        self.flow_spin.setValue(1.5)
        self.open_spin.setValue(14.8)
        self.clear_spin.setValue(0.4)

    def _start_server(self):
        if self.server.listen(QHostAddress(self.host), self.port):
            self.lbl_status.setText(f"AKTIF - {self.host}:{self.port}")
            self.lbl_status.setStyleSheet("font-weight: bold; color: #149e49;")
        else:
            self.lbl_status.setText(f"GAGAL: {self.server.errorString()}")
            self.lbl_status.setStyleSheet("font-weight: bold; color: #d92626;")

    def _on_new_connection(self):
        while self.server.hasPendingConnections():
            client_socket = self.server.nextPendingConnection()
            client_socket.disconnected.connect(lambda s=client_socket: self._on_client_disconnected(s))
            self.clients.append(client_socket)
            self._update_client_count()
            self._send_nmea_telemetry()

    def _on_client_disconnected(self, socket):
        if socket in self.clients:
            self.clients.remove(socket)
        socket.deleteLater()
        self._update_client_count()

    def _update_client_count(self):
        self.lbl_clients.setText(f"Client terhubung: {len(self.clients)}")

    def _on_param_changed(self):
        diff = self.stbd_spin.value() - self.port_spin.value()
        if abs(diff) <= 0.5:
            status, color = "Seimbang", "#2c5e3b"
        elif diff > 0:
            status, color = "Miring Kanan", "#b35900"
        else:
            status, color = "Miring Kiri", "#b35900"

        self.lbl_diff.setText(f"Selisih Warp: {diff:+.1f} m ({status})")
        self.lbl_diff.setStyleSheet(f"font-weight: bold; color: {color};")
        self._send_nmea_telemetry()

    def _broadcast_tick(self):
        if self.chk_anim.isChecked():
            self.phase += 0.08
        self._send_nmea_telemetry()

    def _send_nmea_telemetry(self):
        wobble = 1.0 if self.chk_anim.isChecked() else 0.0

        spread = self.spread_spin.value() + math.sin(self.phase * 0.5) * 0.25 * wobble
        port_w = self.port_spin.value()
        stbd_w = self.stbd_spin.value()
        flow = max(0.0, self.flow_spin.value() + math.sin(self.phase * 0.7) * 0.1 * wobble)
        opening = max(0.5, self.open_spin.value() + math.cos(self.phase * 0.6) * 0.2 * wobble)
        clearance = max(0.0, self.clear_spin.value() + math.sin(self.phase * 0.4) * 0.15 * wobble)

        # Kalimat 1: $PSIMP,D (Door Spread & Warp Lengths + Phase)
        # Format: $PSIMP,D,<spread_m>,M,<port_warp_m>,M,<stbd_warp_m>,M,<phase_rad>,A*CSUM
        nmea_door = build_nmea_sentence(
            f"PSIMP,D,{spread:.2f},M,{port_w:.1f},M,{stbd_w:.1f},M,{self.phase:.3f},A"
        )

        # Kalimat 2: $PTSAL (Trawl Sensor Acoustic Link: Flow, Vertical Opening, Clearance)
        # Format: $PTSAL,<flow_kn>,N,<opening_m>,M,<clearance_m>,M,A*CSUM
        nmea_net = build_nmea_sentence(
            f"PTSAL,{flow:.2f},N,{opening:.2f},M,{clearance:.2f},M,A"
        )

        packet = nmea_door + nmea_net
        self.txt_nmea.setPlainText(packet.strip())

        if not self.clients:
            return

        raw_bytes = packet.encode("ascii")
        for client in list(self.clients):
            if client.state() == client.SocketState.ConnectedState:
                client.write(raw_bytes)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = TrawlNmeaServer(host="127.0.0.1", port=5050)
    win.resize(500, 410)
    win.show()
    sys.exit(app.exec())