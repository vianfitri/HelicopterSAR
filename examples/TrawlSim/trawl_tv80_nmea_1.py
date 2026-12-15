import sys
import math
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QLinearGradient, QPainterPath
)
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
from nmea_codec import parse_nmea_sentence


class TrawlNmeaClientWidget(QWidget):
    def __init__(self, host="127.0.0.1", port=5050, parent=None):
        super().__init__(parent)
        self.setMinimumSize(620, 740)

        self.host = host
        self.port = port
        self.rx_buffer = b""
        self.conn_status = "Menghubungkan NMEA TCP..."
        self.is_connected = False
        self.valid_packets = 0
        self.bad_checksums = 0

        # Data Telemetri Utama
        self.vessel_heading = 45.0
        self.door_spread = 24.9
        self.port_sweep = 34.3
        self.stbd_sweep = 34.0
        self.flow_speed = 1.5
        self.vertical_opening = 14.8
        self.opening_trend = 1
        self.clearance = 0.4
        self.phase = 0.0

        # Data Akustik Port Door & Starboard Door
        self.port_brg = 228.3
        self.port_rel_brg = 183.3
        self.port_slant_rng = 238.7
        self.port_horiz_rng = 223.3

        self.stbd_brg = 221.8
        self.stbd_rel_brg = 176.8
        self.stbd_slant_rng = 236.9
        self.stbd_horiz_rng = 221.4

        self.nominal_spread = 25.0
        self.nominal_sweep = 34.0

        self.socket = QTcpSocket(self)
        self.socket.connected.connect(self._on_connected)
        self.socket.disconnected.connect(self._on_disconnected)
        self.socket.readyRead.connect(self._on_ready_read)
        self.socket.errorOccurred.connect(self._on_socket_error)

        self.reconnect_timer = QTimer(self)
        self.reconnect_timer.timeout.connect(self._connect_to_server)
        self.reconnect_timer.start(2000)

        self._connect_to_server()

    def _connect_to_server(self):
        if self.socket.state() == QTcpSocket.SocketState.UnconnectedState:
            self.conn_status = f"Menghubungkan NMEA {self.host}:{self.port}..."
            self.update()
            self.socket.connectToHost(self.host, self.port)

    def _on_connected(self):
        self.is_connected = True
        self.rx_buffer = b""
        self.conn_status = f"NMEA 0183 AKTIF ({self.host}:{self.port})"
        self.update()

    def _on_disconnected(self):
        self.is_connected = False
        self.conn_status = "NMEA TERPUTUS - Menghubungkan ulang..."
        self.update()

    def _on_socket_error(self, socket_error):
        self.is_connected = False
        self.conn_status = f"Menunggu NMEA Server ({self.host}:{self.port})..."
        self.update()

    def _on_ready_read(self):
        self.rx_buffer += bytes(self.socket.readAll())
        while b"\n" in self.rx_buffer:
            raw_line, self.rx_buffer = self.rx_buffer.split(b"\n", 1)
            line_str = raw_line.decode("ascii", errors="ignore").strip()
            if not line_str:
                continue

            parsed = parse_nmea_sentence(line_str)
            if parsed is None:
                self.bad_checksums += 1
                continue

            self.valid_packets += 1
            formatter, fields = parsed
            self._handle_nmea_sentence(formatter, fields)

    def _handle_nmea_sentence(self, formatter: str, fields: list):
        try:
            # $HEHDT,<hdg>,T
            if formatter == "HEHDT" and len(fields) >= 2:
                self.vessel_heading = float(fields[0])
                self.update()

            # $PSIMP,D,<spread>,M,<port_warp>,M,<stbd_warp>,M,<phase>,A
            elif formatter == "PSIMP" and len(fields) >= 9 and fields[0] == "D":
                if fields[8] == "A":
                    self.door_spread = float(fields[1])
                    self.port_sweep = float(fields[3])
                    self.stbd_sweep = float(fields[5])
                    self.phase = float(fields[7])
                    self.update()

            # $PSIMP,P,<P/S>,<brg>,T,<rel_brg>,R,<slant_rng>,M,<horiz_rng>,M,A
            elif formatter == "PSIMP" and len(fields) >= 11 and fields[0] == "P":
                if fields[10] == "A":
                    side = fields[1]
                    brg = float(fields[2])
                    rel_brg = float(fields[4])
                    slant_rng = float(fields[6])
                    horiz_rng = float(fields[8])

                    if side == "P":
                        self.port_brg = brg
                        self.port_rel_brg = rel_brg
                        self.port_slant_rng = slant_rng
                        self.port_horiz_rng = horiz_rng
                    elif side == "S":
                        self.stbd_brg = brg
                        self.stbd_rel_brg = rel_brg
                        self.stbd_slant_rng = slant_rng
                        self.stbd_horiz_rng = horiz_rng
                    self.update()

            # $PTSAL,<flow>,N,<opening>,M,<clearance>,M,A
            elif formatter == "PTSAL" and len(fields) >= 7:
                if fields[6] == "A":
                    new_opening = float(fields[2])
                    if new_opening > self.vertical_opening + 0.01:
                        self.opening_trend = 1
                    elif new_opening < self.vertical_opening - 0.01:
                        self.opening_trend = -1

                    self.flow_speed = float(fields[0])
                    self.vertical_opening = new_opening
                    self.clearance = float(fields[4])
                    self.update()
        except (ValueError, IndexError):
            pass

    def _draw_background_grid(self, painter: QPainter, w: int, h: int, cx: float):
        """Menggambar latar gelap dan grid referensi halus khas TV80 Night Mode."""
        painter.fillRect(0, 0, w, h, QColor("#111822"))

        # Grid halus 40px
        painter.setPen(QPen(QColor("#1a2533"), 1.0))
        step = 40
        for x in range(int(cx % step), w, step):
            painter.drawLine(x, 0, x, h)
        for y in range(0, h, step):
            painter.drawLine(0, y, w, y)

        # Garis sumbu tengah vertikal putus-putus (Centerline kapal)
        painter.setPen(QPen(QColor("#26384f"), 1.2, Qt.DashLine))
        painter.drawLine(QPointF(cx, 0), QPointF(cx, h - 22))

    def _draw_badge_box(self, painter: QPainter, badge_text: str, box_rect: QRectF,
                        main_val: str, unit: str, prefix_zero: str = "0",
                        badge_on_right: bool = False, trend: int = 0,
                        bg_alpha: int = 230):
        badge_size = 24.0
        gap = 3.0

        if badge_on_right:
            badge_rect = QRectF(box_rect.right() + gap, box_rect.top(), badge_size, badge_size)
        else:
            badge_rect = QRectF(box_rect.left() - badge_size - gap, box_rect.top(), badge_size, badge_size)

        # Lencana Biru Terang
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#2c6ba3")))
        painter.drawRoundedRect(badge_rect, 2, 2)

        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        # Kotak Telemetri Gelap
        painter.setPen(QPen(QColor("#3c648c"), 1.2))
        painter.setBrush(QBrush(QColor(22, 33, 48, bg_alpha)))
        painter.drawRect(box_rect)

        # Indikator Tren Segitiga (Cyan terang agar jelas di gelap)
        if trend != 0:
            tri_x = box_rect.left() + 18
            tri_y = box_rect.center().y()
            tri = QPainterPath()
            if trend > 0:
                tri.moveTo(tri_x, tri_y - 6)
                tri.lineTo(tri_x + 7, tri_y + 5)
                tri.lineTo(tri_x - 7, tri_y + 5)
            else:
                tri.moveTo(tri_x, tri_y + 6)
                tri.lineTo(tri_x + 7, tri_y - 5)
                tri.lineTo(tri_x - 7, tri_y - 5)
            tri.closeSubpath()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor("#4fc3f7")))
            painter.drawPath(tri)

        if "." in main_val:
            int_part, dec_part = main_val.split(".", 1)
            dec_part = "." + dec_part
        else:
            int_part, dec_part = main_val, ""

        h_box = box_rect.height()
        int_font_size = int(h_box * 0.56)
        dec_font_size = int(h_box * 0.34)
        pre_font_size = int(h_box * 0.28)

        right_cursor = box_rect.right() - 8

        # Unit (Biru muda)
        painter.setPen(QColor("#8cb3d9"))
        f_unit = QFont("Segoe UI", dec_font_size, QFont.Normal)
        painter.setFont(f_unit)
        unit_w = painter.fontMetrics().horizontalAdvance(unit)
        painter.drawText(
            QRectF(right_cursor - unit_w, box_rect.top(), unit_w, box_rect.height() - 4),
            Qt.AlignBottom | Qt.AlignRight, unit
        )
        right_cursor -= unit_w + 1

        # Angka Desimal (Putih kebiruan terang)
        if dec_part:
            painter.setPen(QColor("#d0e6fa"))
            f_dec = QFont("Segoe UI", dec_font_size, QFont.Bold)
            painter.setFont(f_dec)
            dec_w = painter.fontMetrics().horizontalAdvance(dec_part)
            painter.drawText(
                QRectF(right_cursor - dec_w, box_rect.top(), dec_w, box_rect.height() - 4),
                Qt.AlignBottom | Qt.AlignRight, dec_part
            )
            right_cursor -= dec_w + 1

        # Angka Utama (Putih terang)
        painter.setPen(QColor("#f2f7fc"))
        f_int = QFont("Segoe UI", int_font_size, QFont.Normal)
        painter.setFont(f_int)
        int_w = painter.fontMetrics().horizontalAdvance(int_part)
        painter.drawText(
            QRectF(right_cursor - int_w, box_rect.top(), int_w, box_rect.height() - 2),
            Qt.AlignBottom | Qt.AlignRight, int_part
        )
        right_cursor -= int_w + 6

        # Angka Nol Kecil di Depan (Abu-abu kebiruan redup)
        if prefix_zero:
            painter.setPen(QColor("#6c8eb0"))
            f_pre = QFont("Segoe UI", pre_font_size, QFont.Normal)
            painter.setFont(f_pre)
            pre_w = painter.fontMetrics().horizontalAdvance(prefix_zero)
            painter.drawText(
                QRectF(right_cursor - pre_w, box_rect.top() + 5, pre_w, box_rect.height() * 0.5),
                Qt.AlignTop | Qt.AlignRight, prefix_zero
            )

    def _draw_door_telemetry_box(self, painter: QPainter, box_rect: QRectF,
                                 title: str, badge_code: str, accent_color: str,
                                 brg: float, rel_brg: float, slant_rng: float, horiz_rng: float,
                                 door_pt: QPointF):
        """Menggambar kotak telemetri 4-baris versi Dark Mode."""
        # Garis penghubung putus-putus ke titik Trawl Door
        painter.setPen(QPen(QColor(accent_color), 1.2, Qt.DashLine))
        anchor_x = box_rect.right() if box_rect.center().x() < door_pt.x() else box_rect.left()
        painter.drawLine(QPointF(anchor_x, box_rect.bottom() - 12), door_pt)

        # Background Kotak Utama Gelap
        painter.setPen(QPen(QColor("#3c648c"), 1.2))
        painter.setBrush(QBrush(QColor(22, 33, 48, 238)))
        painter.drawRect(box_rect)

        # Header Bar
        header_h = 20.0
        header_rect = QRectF(box_rect.left(), box_rect.top(), box_rect.width(), header_h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(accent_color)))
        painter.drawRect(header_rect)

        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 8.5, QFont.Bold))
        painter.drawText(
            QRectF(header_rect.left() + 6, header_rect.top(), header_rect.width() - 12, header_h),
            Qt.AlignVCenter | Qt.AlignLeft, title
        )
        painter.drawText(
            QRectF(header_rect.left() + 6, header_rect.top(), header_rect.width() - 12, header_h),
            Qt.AlignVCenter | Qt.AlignRight, badge_code
        )

        signed_rb = rel_brg - 360.0 if rel_brg > 180.0 else rel_brg

        rows = [
            ("BRG (True)", f"{brg:05.1f}°"),
            ("REL BRG", f"{signed_rb:+06.1f}°"),
            ("SLANT RNG", f"{slant_rng:05.1f} m"),
            ("HORIZ RNG", f"{horiz_rng:05.1f} m"),
        ]

        row_h = (box_rect.height() - header_h) / len(rows)
        for idx, (lbl, val) in enumerate(rows):
            ry = box_rect.top() + header_h + idx * row_h
            row_rect = QRectF(box_rect.left(), ry, box_rect.width(), row_h)

            if idx > 0:
                painter.setPen(QPen(QColor("#283d57"), 0.9))
                painter.drawLine(QPointF(box_rect.left() + 4, ry), QPointF(box_rect.right() - 4, ry))

            # Label Kiri
            painter.setPen(QColor("#8cb3d9"))
            painter.setFont(QFont("Segoe UI", 8.5, QFont.Bold))
            painter.drawText(
                QRectF(row_rect.left() + 6, ry, row_rect.width() * 0.52, row_h),
                Qt.AlignVCenter | Qt.AlignLeft, lbl
            )

            # Nilai Kanan
            painter.setPen(QColor("#f2f7fc"))
            painter.setFont(QFont("Consolas", 9.5, QFont.Bold))
            painter.drawText(
                QRectF(row_rect.left(), ry, row_rect.width() - 6, row_h),
                Qt.AlignVCenter | Qt.AlignRight, val
            )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx = w * 0.5

        # 1. Background Gelap + Grid Referensi
        self._draw_background_grid(painter, w, h, cx)

        sway = math.sin(self.phase * 0.8) * 2.5

        # Perhitungan Geometri Dinamis
        spread_ratio = max(0.35, min(1.55, self.door_spread / self.nominal_spread))
        warp_diff = self.stbd_sweep - self.port_sweep
        px_per_meter = 5.5
        port_y_offset = max(-35.0, min(55.0, -warp_diff * 0.5 * px_per_meter))
        stbd_y_offset = max(-35.0, min(55.0, warp_diff * 0.5 * px_per_meter))

        avg_sweep = (self.port_sweep + self.stbd_sweep) * 0.5
        sweep_len_offset = max(-20.0, min(35.0, (avg_sweep - self.nominal_sweep) * 1.4))
        skew_x = max(-32.0, min(32.0, warp_diff * 2.2))

        base_door_y = 135.0
        max_door_half = w * 0.42
        door_half_span = min(max_door_half, 165.0 * spread_ratio)

        port_door = QPointF(cx - door_half_span, base_door_y + port_y_offset)
        stbd_door = QPointF(cx + door_half_span, base_door_y + stbd_y_offset)

        base_wing_y = 310.0 + sweep_len_offset * 0.6
        wing_spread_factor = 1.0 + (spread_ratio - 1.0) * 0.65
        wing_half_w = min(door_half_span * 0.85, 88.0 * wing_spread_factor)

        port_wing = QPointF(
            cx - wing_half_w + skew_x * 0.6 + sway * 0.7,
            base_wing_y + port_y_offset * 0.75
        )
        stbd_wing = QPointF(
            cx + wing_half_w + skew_x * 0.6 + sway * 0.7,
            base_wing_y + stbd_y_offset * 0.75
        )

        port_mid = QPointF(
            port_door.x() * 0.38 + port_wing.x() * 0.62,
            port_door.y() * 0.32 + port_wing.y() * 0.68
        )
        stbd_mid = QPointF(
            stbd_door.x() * 0.38 + stbd_wing.x() * 0.62,
            stbd_door.y() * 0.32 + stbd_wing.y() * 0.68
        )

        stretch_y = 1.0 - (spread_ratio - 1.0) * 0.08
        wing_center_y = (port_wing.y() + stbd_wing.y()) * 0.5

        green_end_y = wing_center_y + 115.0 * stretch_y
        green_half_w = wing_half_w * 0.70

        blue_end_y = green_end_y + 145.0 * stretch_y
        blue_half_w = wing_half_w * 0.30

        cod_end_y = min(h - 28.0, blue_end_y + 105.0 * stretch_y)
        cod_tip_half_w = max(8.0, wing_half_w * 0.14)

        mid_cx = cx + skew_x * 0.85 + sway * 0.85
        cod_cx = cx + skew_x * 1.15 + sway * 1.1

        # 2. Kabel Sweeps & Trawl Doors (Kontras Tinggi untuk Dark Mode)
        # Garis penghubung antar door (Cyan terang)
        painter.setPen(QPen(QColor("#4ea8de"), 2.0))
        painter.drawLine(port_door, stbd_door)

        # Kabel Sweeps (Abu-abu baja terang)
        painter.setPen(QPen(QColor("#8d9eb5"), 1.8))
        painter.drawLine(port_door, port_mid)
        painter.drawLine(port_mid, port_wing)
        painter.drawLine(stbd_door, stbd_mid)
        painter.drawLine(stbd_mid, stbd_wing)

        # Titik Lingkaran Port Door & Starboard Door dengan ring luar terang
        painter.setPen(QPen(QColor("#e2edf8"), 1.6))
        painter.setBrush(QBrush(QColor("#e04848")))
        painter.drawEllipse(port_door, 6.2, 6.2)

        painter.setBrush(QBrush(QColor("#28b85c")))
        painter.drawEllipse(stbd_door, 6.2, 6.2)

        # Label Panjang Kabel (Dark Slate Box)
        is_imbalanced = abs(warp_diff) > 1.5
        for pt_top, pt_bot, val_txt in [
            (port_door, port_mid, f"{self.port_sweep:.1f}m"),
            (stbd_door, stbd_mid, f"{self.stbd_sweep:.1f}m"),
        ]:
            mx = (pt_top.x() + pt_bot.x()) * 0.5
            my = (pt_top.y() + pt_bot.y()) * 0.5 + 8
            lbl_box = QRectF(mx - 32, my - 11, 64, 22)
            painter.setPen(QPen(QColor("#f59e0b" if is_imbalanced else "#476c91"), 1.2))
            painter.setBrush(QBrush(QColor("#332211" if is_imbalanced else "#182433")))
            painter.drawRect(lbl_box)
            painter.setPen(QColor("#fbbf24" if is_imbalanced else "#e2edf8"))
            painter.setFont(QFont("Segoe UI", 10, QFont.Bold if is_imbalanced else QFont.Normal))
            painter.drawText(lbl_box, Qt.AlignCenter, val_txt)

        # 3. Badan Jaring (Cod-end Merah, Belly Biru, Mulut Hijau - Palet Dark Mode)
        # --- SEGMEN 3: COD-END MERAH ---
        red_path = QPainterPath()
        red_path.moveTo(cod_cx - blue_half_w, blue_end_y)
        red_path.quadTo(cod_cx, blue_end_y + 7, cod_cx + blue_half_w, blue_end_y)
        red_path.lineTo(cod_cx + cod_tip_half_w, cod_end_y - 12)
        red_path.quadTo(cod_cx + cod_tip_half_w, cod_end_y + 4, cod_cx, cod_end_y + 4)
        red_path.quadTo(cod_cx - cod_tip_half_w, cod_end_y + 4, cod_cx - cod_tip_half_w, cod_end_y - 12)
        red_path.closeSubpath()

        grad_red = QLinearGradient(cod_cx - blue_half_w, 0, cod_cx + blue_half_w, 0)
        grad_red.setColorAt(0.0, QColor("#7a2e2e"))
        grad_red.setColorAt(0.35, QColor("#b84b4b"))
        grad_red.setColorAt(0.75, QColor("#9e3c3c"))
        grad_red.setColorAt(1.0, QColor("#662424"))
        painter.setPen(QPen(QColor("#d96c6c"), 1.2))
        painter.setBrush(QBrush(grad_red))
        painter.drawPath(red_path)

        painter.setPen(QPen(QColor("#cf6363"), 1.0))
        for frac in (0.32, 0.65):
            ry = blue_end_y + (cod_end_y - blue_end_y) * frac
            hw = blue_half_w * (1 - frac) + cod_tip_half_w * frac
            painter.drawLine(QPointF(cod_cx - hw + 2, ry), QPointF(cod_cx + hw - 2, ry))

        # --- SEGMEN 2: BELLY BIRU ---
        blue_path = QPainterPath()
        blue_path.moveTo(mid_cx - green_half_w, green_end_y)
        blue_path.quadTo(mid_cx, green_end_y + 10, mid_cx + green_half_w, green_end_y)
        blue_path.lineTo(cod_cx + blue_half_w, blue_end_y)
        blue_path.quadTo(cod_cx, blue_end_y + 7, cod_cx - blue_half_w, blue_end_y)
        blue_path.closeSubpath()

        grad_blue = QLinearGradient(mid_cx - green_half_w, 0, mid_cx + green_half_w, 0)
        grad_blue.setColorAt(0.0, QColor("#255378"))
        grad_blue.setColorAt(0.35, QColor("#3f82b5"))
        grad_blue.setColorAt(0.75, QColor("#326d9c"))
        grad_blue.setColorAt(1.0, QColor("#1d4363"))
        painter.setPen(QPen(QColor("#5ea3d6"), 1.2))
        painter.setBrush(QBrush(grad_blue))
        painter.drawPath(blue_path)

        painter.setPen(QPen(QColor("#5599cc"), 1.0))
        for frac in (0.27, 0.54, 0.80):
            by = green_end_y + (blue_end_y - green_end_y) * frac
            hw = green_half_w * (1 - frac) + blue_half_w * frac
            bcx = mid_cx * (1 - frac) + cod_cx * frac
            painter.drawLine(QPointF(bcx - hw + 2, by), QPointF(bcx + hw - 2, by))

        # --- SEGMEN 1: MULUT & SAYAP JARING HIJAU ---
        wing_mid_x = (port_wing.x() + stbd_wing.x()) * 0.5
        wing_mid_y = (port_wing.y() + stbd_wing.y()) * 0.5

        green_path = QPainterPath()
        green_path.moveTo(port_wing.x(), port_wing.y())
        green_path.quadTo(wing_mid_x, wing_mid_y + 42 * stretch_y, stbd_wing.x(), stbd_wing.y())
        green_path.quadTo(stbd_wing.x() + 6, (stbd_wing.y() + green_end_y) * 0.52,
                          mid_cx + green_half_w, green_end_y)
        green_path.quadTo(mid_cx, green_end_y + 10,
                          mid_cx - green_half_w, green_end_y)
        green_path.quadTo(port_wing.x() - 6, (port_wing.y() + green_end_y) * 0.52,
                          port_wing.x(), port_wing.y())
        green_path.closeSubpath()

        grad_green = QLinearGradient(port_wing.x(), 0, stbd_wing.x(), 0)
        grad_green.setColorAt(0.0, QColor(38, 89, 53, 215))
        grad_green.setColorAt(0.35, QColor(62, 138, 84, 215))
        grad_green.setColorAt(0.75, QColor(49, 115, 68, 215))
        grad_green.setColorAt(1.0, QColor(31, 74, 44, 215))
        painter.setPen(QPen(QColor("#5ec47c"), 1.3))
        painter.setBrush(QBrush(grad_green))
        painter.drawPath(green_path)

        # 4. Headrope & Footrope (Garis lebih terang agar kontras di latar gelap)
        hr_path = QPainterPath()
        hr_ctrl = QPointF(wing_mid_x, wing_mid_y + 46 * stretch_y)
        hr_path.moveTo(port_wing)
        hr_path.quadTo(hr_ctrl, stbd_wing)
        painter.setPen(QPen(QColor("#7ce098"), 1.8))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(hr_path)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#ffe63b")))
        for i in range(1, 18):
            pt = hr_path.pointAtPercent(i / 18.0)
            painter.drawEllipse(pt, 2.4, 2.4)

        fr_path = QPainterPath()
        fr_start = QPointF(port_wing.x() + 8 * spread_ratio, port_wing.y() + 14)
        fr_end = QPointF(stbd_wing.x() - 8 * spread_ratio, stbd_wing.y() + 14)
        fr_ctrl = QPointF(wing_mid_x + skew_x * 0.25, wing_mid_y + 145 * stretch_y)
        fr_path.moveTo(fr_start)
        fr_path.quadTo(fr_ctrl, fr_end)
        painter.setPen(QPen(QColor("#9aa8b8"), 2.0))
        painter.drawPath(fr_path)

        painter.setPen(QPen(QColor("#cbd5e1"), 0.8))
        painter.setBrush(QBrush(QColor("#1e293b")))
        for i in range(1, 14):
            pt = fr_path.pointAtPercent(i / 14.0)
            painter.drawRect(QRectF(pt.x() - 2.3, pt.y() - 2.3, 4.6, 4.6))

        # 5. Kotak Telemetri Atas: Door Spread (S) & Heading Badge
        s_box = QRectF(cx - 105, 14, 210, 50)
        self._draw_badge_box(
            painter, "S", s_box, f"{self.door_spread:.1f}", "m",
            prefix_zero="0" if self.door_spread < 100 else "", badge_on_right=True
        )

        # Badge Vessel Heading (HDG)
        hdg_pill = QRectF(cx - 52, 68, 104, 20)
        painter.setPen(QPen(QColor("#3c648c"), 1.0))
        painter.setBrush(QBrush(QColor("#182433")))
        painter.drawRoundedRect(hdg_pill, 3, 3)
        painter.setPen(QColor("#93c5fd"))
        painter.setFont(QFont("Segoe UI", 8.5, QFont.Bold))
        painter.drawText(hdg_pill, Qt.AlignCenter, f"HDG {self.vessel_heading:05.1f}° T")

        # Panah + Lingkaran C merah
        arrow = QPainterPath()
        arrow.moveTo(cx, 92)
        arrow.lineTo(cx + 10, 102)
        arrow.lineTo(cx + 4, 102)
        arrow.lineTo(cx + 4, 113)
        arrow.lineTo(cx - 4, 113)
        arrow.lineTo(cx - 4, 102)
        arrow.lineTo(cx - 10, 102)
        arrow.closeSubpath()
        painter.setPen(QPen(QColor("#4ea8de"), 1.2))
        painter.setBrush(QBrush(QColor("#1e2f42")))
        painter.drawPath(arrow)

        c_circle = QRectF(cx - 14, 116, 28, 28)
        painter.setPen(QPen(QColor("#4ea8de"), 1.2))
        painter.setBrush(QBrush(QColor("#182433")))
        painter.drawEllipse(c_circle)
        painter.setPen(QColor("#ff5252"))
        painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
        painter.drawText(c_circle, Qt.AlignCenter, "C")

        # 6. Telemetry Box Port Door & Starboard Door
        box_w = 166.0
        box_h = 104.0
        port_box = QRectF(12, 14, box_w, box_h)
        stbd_box = QRectF(w - box_w - 12, 14, box_w, box_h)

        self._draw_door_telemetry_box(
            painter, port_box,
            title="PORT DOOR", badge_code="DP", accent_color="#c43b3b",
            brg=self.port_brg, rel_brg=self.port_rel_brg,
            slant_rng=self.port_slant_rng, horiz_rng=self.port_horiz_rng,
            door_pt=port_door
        )

        self._draw_door_telemetry_box(
            painter, stbd_box,
            title="STBD DOOR", badge_code="DS", accent_color="#228b47",
            brg=self.stbd_brg, rel_brg=self.stbd_rel_brg,
            slant_rng=self.stbd_slant_rng, horiz_rng=self.stbd_horiz_rng,
            door_pt=stbd_door
        )

        # 7. Kotak Telemetri Tengah Mulut Jaring (F1, H, G)
        hud_cx = cx + skew_x * 0.45
        hud_top = wing_mid_y - 38

        f1_box = QRectF(hud_cx - 68, hud_top, 136, 32)
        self._draw_badge_box(
            painter, "F1", f1_box, f"{self.flow_speed:.1f}", "kn",
            prefix_zero="0", badge_on_right=False
        )

        h_box = QRectF(hud_cx - 68, hud_top + 36, 136, 32)
        self._draw_badge_box(
            painter, "H", h_box, f"{self.vertical_opening:.1f}", "m",
            prefix_zero="1" if self.vertical_opening >= 10 else "0",
            badge_on_right=False, trend=self.opening_trend
        )

        # Kotak G (Ground Clearance - Dark Mode)
        g_box = QRectF(hud_cx - 68, hud_top + 72, 136, 74)
        g_badge = QRectF(g_box.left() - 27, g_box.top(), 24, 24)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#2c6ba3")))
        painter.drawRoundedRect(g_badge, 2, 2)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        painter.drawText(g_badge, Qt.AlignCenter, "G")

        painter.setPen(QPen(QColor("#3c648c"), 1.2))
        painter.setBrush(QBrush(QColor(22, 33, 48, 200)))
        painter.drawRect(g_box)

        wedge_left = g_box.left() + 26
        wedge_right = g_box.right() - 14
        wedge_bot = g_box.top() + 42
        wedge_path = QPainterPath()
        wedge_path.moveTo(wedge_left, wedge_bot)
        wedge_path.lineTo(wedge_right - 8, wedge_bot - 11)
        wedge_path.lineTo(wedge_right - 8, wedge_bot)
        wedge_path.closeSubpath()

        grad_wedge = QLinearGradient(wedge_left, 0, wedge_right, 0)
        grad_wedge.setColorAt(0.0, QColor("#2c3e50"))
        grad_wedge.setColorAt(1.0, QColor("#64748b"))
        painter.setPen(QPen(QColor("#94a3b8"), 1.0))
        painter.setBrush(QBrush(grad_wedge))
        painter.drawPath(wedge_path)

        bar_rect = QRectF(wedge_right - 8, wedge_bot - 11, 7, 11)
        painter.setPen(QPen(QColor("#4ade80"), 1.0))
        painter.setBrush(QBrush(QColor("#16a34a")))
        painter.drawRect(bar_rect)

        painter.setPen(QColor("#f2f7fc"))
        painter.setFont(QFont("Segoe UI", 16))
        painter.drawText(
            QRectF(g_box.left(), g_box.top() + 44, g_box.width() - 12, 26),
            Qt.AlignCenter, f"{self.clearance:.1f}"
        )
        painter.setPen(QColor("#8cb3d9"))
        painter.setFont(QFont("Segoe UI", 11))
        painter.drawText(
            QRectF(g_box.left() + 34, g_box.top() + 47, g_box.width() - 12, 24),
            Qt.AlignCenter, "m"
        )

        # 8. Status Bar NMEA 0183 (Dark)
        status_rect = QRectF(0, h - 22, w, 22)
        painter.fillRect(status_rect, QColor("#0c121a"))
        painter.setPen(QPen(QColor("#233245"), 1.0))
        painter.drawLine(0, h - 22, w, h - 22)

        dot_color = QColor("#22c55e") if self.is_connected else QColor("#f59e0b")
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(dot_color))
        painter.drawEllipse(QPointF(14, h - 11), 4.5, 4.5)

        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(QFont("Segoe UI", 8.5, QFont.Bold))
        info_txt = f"{self.conn_status}  |  RX OK: {self.valid_packets}  |  Err: {self.bad_checksums}"
        painter.drawText(QRectF(24, h - 22, w - 30, 22), Qt.AlignVCenter | Qt.AlignLeft, info_txt)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = QWidget()
    win.setWindowTitle("Simrad TV80 - NMEA 0183 Trawl Client (Dark Mode)")
    win.setStyleSheet("background-color: #111822;")
    layout = QVBoxLayout(win)
    layout.setContentsMargins(0, 0, 0, 0)

    client_view = TrawlNmeaClientWidget(host="127.0.0.1", port=5050)
    layout.addWidget(client_view)

    win.resize(640, 760)
    win.show()
    sys.exit(app.exec())