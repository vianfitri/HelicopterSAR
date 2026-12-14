import sys
import math
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QLinearGradient, QPainterPath
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QSlider, QDoubleSpinBox, QGroupBox, QGridLayout, QCheckBox
)


class TrawlGeometryWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 660)

        # Data Telemetri Default
        self.door_spread = 24.9       # S (m) - Jarak antar pintu trawl
        self.port_sweep = 34.3        # Panjang warp/sweep kiri (m)
        self.stbd_sweep = 34.0        # Panjang warp/sweep kanan (m)
        self.flow_speed = 1.5         # F1 (kn)
        self.vertical_opening = 14.8  # H (m)
        self.opening_trend = 1        # +1 naik, -1 turun
        self.clearance = 0.4          # G (m)
        self.phase = 0.0

        # Parameter Referensi Kalibrasi Visual
        self.nominal_spread = 25.0    # Spread standar untuk skala 1.0x
        self.nominal_sweep = 34.0     # Panjang warp standar

    def update_state(self, spread=None, port_sweep=None, stbd_sweep=None,
                     flow=None, opening=None, clearance=None, phase=None):
        if spread is not None:
            self.door_spread = spread
        if port_sweep is not None:
            self.port_sweep = port_sweep
        if stbd_sweep is not None:
            self.stbd_sweep = stbd_sweep
        if flow is not None:
            self.flow_speed = flow
        if opening is not None:
            self.vertical_opening = opening
        if clearance is not None:
            self.clearance = clearance
        if phase is not None:
            self.phase = phase
        self.update()

    def _draw_badge_box(self, painter: QPainter, badge_text: str, box_rect: QRectF,
                        main_val: str, unit: str, prefix_zero: str = "0",
                        badge_on_right: bool = False, trend: int = 0,
                        bg_alpha: int = 235):
        """Menggambar kotak telemetri + lencana huruf biru khas Simrad TV80."""
        badge_size = 24.0
        gap = 3.0

        if badge_on_right:
            badge_rect = QRectF(box_rect.right() + gap, box_rect.top(), badge_size, badge_size)
        else:
            badge_rect = QRectF(box_rect.left() - badge_size - gap, box_rect.top(), badge_size, badge_size)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#3c74a8")))
        painter.drawRoundedRect(badge_rect, 2, 2)

        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        painter.setPen(QPen(QColor("#5b88b5"), 1.2))
        painter.setBrush(QBrush(QColor(238, 241, 244, bg_alpha)))
        painter.drawRect(box_rect)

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
            painter.setBrush(QBrush(QColor("#1e4976")))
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

        # Unit
        painter.setPen(QColor("#1c446e"))
        f_unit = QFont("Segoe UI", dec_font_size, QFont.Normal)
        painter.setFont(f_unit)
        unit_w = painter.fontMetrics().horizontalAdvance(unit)
        painter.drawText(
            QRectF(right_cursor - unit_w, box_rect.top(), unit_w, box_rect.height() - 4),
            Qt.AlignBottom | Qt.AlignRight, unit
        )
        right_cursor -= unit_w + 1

        # Angka Desimal
        if dec_part:
            f_dec = QFont("Segoe UI", dec_font_size, QFont.Bold)
            painter.setFont(f_dec)
            dec_w = painter.fontMetrics().horizontalAdvance(dec_part)
            painter.drawText(
                QRectF(right_cursor - dec_w, box_rect.top(), dec_w, box_rect.height() - 4),
                Qt.AlignBottom | Qt.AlignRight, dec_part
            )
            right_cursor -= dec_w + 1

        # Angka Utama
        f_int = QFont("Segoe UI", int_font_size, QFont.Normal)
        painter.setFont(f_int)
        int_w = painter.fontMetrics().horizontalAdvance(int_part)
        painter.drawText(
            QRectF(right_cursor - int_w, box_rect.top(), int_w, box_rect.height() - 2),
            Qt.AlignBottom | Qt.AlignRight, int_part
        )
        right_cursor -= int_w + 6

        # Angka Nol Kecil di Depan
        if prefix_zero:
            f_pre = QFont("Segoe UI", pre_font_size, QFont.Normal)
            painter.setFont(f_pre)
            pre_w = painter.fontMetrics().horizontalAdvance(prefix_zero)
            painter.drawText(
                QRectF(right_cursor - pre_w, box_rect.top() + 5, pre_w, box_rect.height() * 0.5),
                Qt.AlignTop | Qt.AlignRight, prefix_zero
            )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        # 1. Background Abu-Abu Terang Khas TV80 Day Mode
        painter.fillRect(0, 0, w, h, QColor("#e7e7ea"))

        cx = w * 0.5
        sway = math.sin(self.phase * 0.8) * 2.5

        # =================================================================
        # PERHITUNGAN DINAMIS: DOOR SPREAD & PERBEDAAN PANJANG WARP
        # =================================================================
        # Rasio lebar pintu (dibatasi agar tetap proporsional di layar)
        spread_ratio = max(0.35, min(1.55, self.door_spread / self.nominal_spread))

        # Selisih panjang warp (positif = kanan lebih panjang, negatif = kiri lebih panjang)
        warp_diff = self.stbd_sweep - self.port_sweep
        # Pergeseran vertikal (piksel per meter selisih warp)
        px_per_meter = 5.5
        port_y_offset = max(-35.0, min(55.0, -warp_diff * 0.5 * px_per_meter))
        stbd_y_offset = max(-35.0, min(55.0, warp_diff * 0.5 * px_per_meter))

        # Efek panjang kabel rata-rata terhadap jarak pintu ke mulut jaring
        avg_sweep = (self.port_sweep + self.stbd_sweep) * 0.5
        sweep_len_offset = max(-20.0, min(35.0, (avg_sweep - self.nominal_sweep) * 1.4))

        # Efek kemiringan (yaw/skew) jaring akibat ketidakseimbangan warp
        skew_x = max(-32.0, min(32.0, warp_diff * 2.2))

        # Koordinat Trawl Doors
        base_door_y = 65.0
        max_door_half = w * 0.44
        door_half_span = min(max_door_half, 145.0 * spread_ratio)

        port_door = QPointF(cx - door_half_span, base_door_y + port_y_offset)
        stbd_door = QPointF(cx + door_half_span, base_door_y + stbd_y_offset)

        # Ujung Sayap Jaring (Wingtips) - ikut melebar & bergeser asimetris
        base_wing_y = 248.0 + sweep_len_offset * 0.6
        # Sayap jaring tidak melebar 1:1 dengan pintu (sekitar 65% dari rasio spread)
        wing_spread_factor = 1.0 + (spread_ratio - 1.0) * 0.65
        wing_half_w = min(door_half_span * 0.85, 82.0 * wing_spread_factor)

        port_wing = QPointF(
            cx - wing_half_w + skew_x * 0.6 + sway * 0.7,
            base_wing_y + port_y_offset * 0.75
        )
        stbd_wing = QPointF(
            cx + wing_half_w + skew_x * 0.6 + sway * 0.7,
            base_wing_y + stbd_y_offset * 0.75
        )

        # Titik belokan Bridles / Sweeps (interpolasi antara door dan wing)
        port_mid = QPointF(
            port_door.x() * 0.38 + port_wing.x() * 0.62,
            port_door.y() * 0.32 + port_wing.y() * 0.68
        )
        stbd_mid = QPointF(
            stbd_door.x() * 0.38 + stbd_wing.x() * 0.62,
            stbd_door.y() * 0.32 + stbd_wing.y() * 0.68
        )

        # Batas Segmen Jaring (Hijau -> Biru -> Merah)
        # Jika spread sangat lebar, jaring sedikit memendek secara visual (efek tarikan)
        stretch_y = 1.0 - (spread_ratio - 1.0) * 0.08
        wing_center_y = (port_wing.y() + stbd_wing.y()) * 0.5

        green_end_y = wing_center_y + 125.0 * stretch_y
        green_half_w = wing_half_w * 0.70

        blue_end_y = green_end_y + 155.0 * stretch_y
        blue_half_w = wing_half_w * 0.30

        cod_end_y = min(h - 15.0, blue_end_y + 115.0 * stretch_y)
        cod_tip_half_w = max(8.0, wing_half_w * 0.14)

        # Pusat segmen belakang terseret mengikuti arah warp yang lebih panjang
        mid_cx = cx + skew_x * 0.85 + sway * 0.85
        cod_cx = cx + skew_x * 1.15 + sway * 1.1

        # =================================================================
        # 2. GAMBAR KABEL SWEEPS / BRIDLES & TRAWL DOORS
        # =================================================================
        # Garis penghubung antar door (ikut miring sesuai selisih warp)
        painter.setPen(QPen(QColor("#3b73a8"), 2.0))
        painter.drawLine(port_door, stbd_door)

        # Kabel Sweeps (2 segmen sudut)
        painter.setPen(QPen(QColor("#555a60"), 1.8))
        painter.drawLine(port_door, port_mid)
        painter.drawLine(port_mid, port_wing)
        painter.drawLine(stbd_door, stbd_mid)
        painter.drawLine(stbd_mid, stbd_wing)

        # Titik Lingkaran Trawl Doors (Kiri & Kanan)
        painter.setPen(QPen(QColor("#1e4976"), 1.5))
        painter.setBrush(QBrush(QColor("#2c689c")))
        painter.drawEllipse(port_door, 5.5, 5.5)
        painter.drawEllipse(stbd_door, 5.5, 5.5)

        # Kotak Panjang Kabel Kiri & Kanan (Warnai oranye muda jika selisih > 1.5m)
        is_imbalanced = abs(warp_diff) > 1.5
        for pt_top, pt_bot, val_txt in [
            (port_door, port_mid, f"{self.port_sweep:.1f}m"),
            (stbd_door, stbd_mid, f"{self.stbd_sweep:.1f}m"),
        ]:
            mx = (pt_top.x() + pt_bot.x()) * 0.5
            my = (pt_top.y() + pt_bot.y()) * 0.5 + 8
            lbl_box = QRectF(mx - 32, my - 11, 64, 22)
            painter.setPen(QPen(QColor("#d97724" if is_imbalanced else "#759bc0"), 1.2))
            painter.setBrush(QBrush(QColor("#fff3e6" if is_imbalanced else "#eef1f4")))
            painter.drawRect(lbl_box)
            painter.setPen(QColor("#8a4100" if is_imbalanced else "#1c446e"))
            painter.setFont(QFont("Segoe UI", 10, QFont.Bold if is_imbalanced else QFont.Normal))
            painter.drawText(lbl_box, Qt.AlignCenter, val_txt)

        # =================================================================
        # 3. GAMBAR BADAN JARING 3 SEGMEN (HIJAU - BIRU - MERAH)
        # =================================================================
        # --- SEGMEN 3 (PALING BAWAH): COD-END MERAH ---
        red_path = QPainterPath()
        red_path.moveTo(cod_cx - blue_half_w, blue_end_y)
        red_path.quadTo(cod_cx, blue_end_y + 7, cod_cx + blue_half_w, blue_end_y)
        red_path.lineTo(cod_cx + cod_tip_half_w, cod_end_y - 12)
        red_path.quadTo(cod_cx + cod_tip_half_w, cod_end_y + 4, cod_cx, cod_end_y + 4)
        red_path.quadTo(cod_cx - cod_tip_half_w, cod_end_y + 4, cod_cx - cod_tip_half_w, cod_end_y - 12)
        red_path.closeSubpath()

        grad_red = QLinearGradient(cod_cx - blue_half_w, 0, cod_cx + blue_half_w, 0)
        grad_red.setColorAt(0.0, QColor("#b86b6b"))
        grad_red.setColorAt(0.35, QColor("#e38b8b"))
        grad_red.setColorAt(0.75, QColor("#d47a7a"))
        grad_red.setColorAt(1.0, QColor("#9c5252"))
        painter.setPen(QPen(QColor("#a85c5c"), 1.0))
        painter.setBrush(QBrush(grad_red))
        painter.drawPath(red_path)

        # Garis rusuk tipis di Cod-End
        painter.setPen(QPen(QColor("#b56262"), 0.9))
        for frac in (0.32, 0.65):
            ry = blue_end_y + (cod_end_y - blue_end_y) * frac
            hw = blue_half_w * (1 - frac) + cod_tip_half_w * frac
            painter.drawLine(QPointF(cod_cx - hw + 2, ry), QPointF(cod_cx + hw - 2, ry))

        # --- SEGMEN 2 (TENGAH): BELLY BIRU ---
        blue_path = QPainterPath()
        blue_path.moveTo(mid_cx - green_half_w, green_end_y)
        blue_path.quadTo(mid_cx, green_end_y + 10, mid_cx + green_half_w, green_end_y)
        blue_path.lineTo(cod_cx + blue_half_w, blue_end_y)
        blue_path.quadTo(cod_cx, blue_end_y + 7, cod_cx - blue_half_w, blue_end_y)
        blue_path.closeSubpath()

        grad_blue = QLinearGradient(mid_cx - green_half_w, 0, mid_cx + green_half_w, 0)
        grad_blue.setColorAt(0.0, QColor("#5d9bc7"))
        grad_blue.setColorAt(0.35, QColor("#86c2eb"))
        grad_blue.setColorAt(0.75, QColor("#6fb0de"))
        grad_blue.setColorAt(1.0, QColor("#4982ab"))
        painter.setPen(QPen(QColor("#528cb5"), 1.0))
        painter.setBrush(QBrush(grad_blue))
        painter.drawPath(blue_path)

        # Garis rusuk melintang di segmen Biru
        painter.setPen(QPen(QColor("#5696c4"), 1.0))
        for frac in (0.27, 0.54, 0.80):
            by = green_end_y + (blue_end_y - green_end_y) * frac
            hw = green_half_w * (1 - frac) + blue_half_w * frac
            bcx = mid_cx * (1 - frac) + cod_cx * frac
            painter.drawLine(QPointF(bcx - hw + 2, by), QPointF(bcx + hw - 2, by))

        # --- SEGMEN 1 (DEPAN): MULUT & SAYAP JARING HIJAU ---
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
        grad_green.setColorAt(0.0, QColor(115, 175, 120, 215))
        grad_green.setColorAt(0.35, QColor(156, 214, 160, 215))
        grad_green.setColorAt(0.75, QColor(134, 194, 138, 215))
        grad_green.setColorAt(1.0, QColor(98, 156, 103, 215))
        painter.setPen(QPen(QColor("#69a86e"), 1.2))
        painter.setBrush(QBrush(grad_green))
        painter.drawPath(green_path)

        # =================================================================
        # 4. HEADROPE (PELAMPUNG KUNING) & FOOTROPE (PEMBERAT HITAM)
        # =================================================================
        hr_path = QPainterPath()
        hr_ctrl = QPointF(wing_mid_x, wing_mid_y + 46 * stretch_y)
        hr_path.moveTo(port_wing)
        hr_path.quadTo(hr_ctrl, stbd_wing)
        painter.setPen(QPen(QColor("#528c56"), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(hr_path)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#e8d425")))
        for i in range(1, 18):
            t = i / 18.0
            pt = hr_path.pointAtPercent(t)
            painter.drawEllipse(pt, 2.3, 2.3)

        fr_path = QPainterPath()
        fr_start = QPointF(port_wing.x() + 8 * spread_ratio, port_wing.y() + 14)
        fr_end = QPointF(stbd_wing.x() - 8 * spread_ratio, stbd_wing.y() + 14)
        fr_ctrl = QPointF(wing_mid_x + skew_x * 0.25, wing_mid_y + 145 * stretch_y)
        fr_path.moveTo(fr_start)
        fr_path.quadTo(fr_ctrl, fr_end)
        painter.setPen(QPen(QColor("#4c5752"), 2.0))
        painter.drawPath(fr_path)

        painter.setBrush(QBrush(QColor("#2c3330")))
        for i in range(1, 14):
            t = i / 14.0
            pt = fr_path.pointAtPercent(t)
            painter.drawRect(QRectF(pt.x() - 2.2, pt.y() - 2.2, 4.4, 4.4))

        # =================================================================
        # 5. KOTAK-KOTAK TELEMETRI & IKON KHAS SIMRAD TV80
        # =================================================================
        s_box = QRectF(cx - 125, 16, 250, 58)
        self._draw_badge_box(
            painter, "S", s_box, f"{self.door_spread:.1f}", "m",
            prefix_zero="0" if self.door_spread < 100 else "", badge_on_right=True
        )

        # Panah putih + Lingkaran C merah
        #arrow = QPainterPath()
        #arrow.moveTo(cx, 78)
        #arrow.lineTo(cx + 11, 90)
        #arrow.lineTo(cx + 4, 90)
        #arrow.lineTo(cx + 4, 102)
        #arrow.lineTo(cx - 4, 102)
        #arrow.lineTo(cx - 4, 90)
        #arrow.lineTo(cx - 11, 90)
        #arrow.closeSubpath()
        #painter.setPen(QPen(QColor("#4a79a8"), 1.2))
        #painter.setBrush(QBrush(QColor("#ffffff")))
        #painter.drawPath(arrow)

        #c_circle = QRectF(cx - 15, 105, 30, 30)
        #painter.setPen(QPen(QColor("#4a79a8"), 1.2))
        #painter.setBrush(QBrush(QColor("#eef1f4")))
        #painter.drawEllipse(c_circle)
        #painter.setPen(QColor("#d92626"))
        #painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        #painter.drawText(c_circle, Qt.AlignCenter, "C")

        # Posisi kotak F1, H, G mengikuti pusat mulut jaring secara halus
        hud_cx = cx + skew_x * 0.45
        hud_top = wing_mid_y - 42

        f1_box = QRectF(hud_cx - 68, hud_top, 136, 32)
        self._draw_badge_box(
            painter, "F1", f1_box, f"{self.flow_speed:.1f}", "kn",
            prefix_zero="0", badge_on_right=False
        )

        h_box = QRectF(hud_cx - 68, hud_top + 36, 136, 32)
        self._draw_badge_box(
            painter, "H", h_box, f"{self.vertical_opening:.1f}", "m",
            prefix_zero="1", badge_on_right=False, trend=self.opening_trend
        )

        g_box = QRectF(hud_cx - 68, hud_top + 72, 136, 74)
        g_badge = QRectF(g_box.left() - 27, g_box.top(), 24, 24)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#3c74a8")))
        painter.drawRoundedRect(g_badge, 2, 2)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        painter.drawText(g_badge, Qt.AlignCenter, "G")

        painter.setPen(QPen(QColor("#5b88b5"), 1.2))
        painter.setBrush(QBrush(QColor(235, 242, 236, 175)))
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
        grad_wedge.setColorAt(0.0, QColor("#e6e8eb"))
        grad_wedge.setColorAt(1.0, QColor("#8f969e"))
        painter.setPen(QPen(QColor("#6e757d"), 1.0))
        painter.setBrush(QBrush(grad_wedge))
        painter.drawPath(wedge_path)

        bar_rect = QRectF(wedge_right - 8, wedge_bot - 11, 7, 11)
        painter.setPen(QPen(QColor("#2c5e3b"), 1.0))
        painter.setBrush(QBrush(QColor("#149e49")))
        painter.drawRect(bar_rect)

        painter.setPen(QColor("#1c446e"))
        painter.setFont(QFont("Segoe UI", 16))
        painter.drawText(
            QRectF(g_box.left(), g_box.top() + 44, g_box.width() - 12, 26),
            Qt.AlignCenter, f"{self.clearance:.1f}"
        )
        painter.setFont(QFont("Segoe UI", 11))
        painter.drawText(
            QRectF(g_box.left() + 34, g_box.top() + 47, g_box.width() - 12, 24),
            Qt.AlignCenter, "m"
        )


class TrawlSimulatorWindow(QWidget):
    """Jendela utama dengan panel kontrol Door Spread & Panjang Warp."""
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Simrad TV80 - Trawl Geometry & Warp Control")
        self.setStyleSheet("background-color: #e7e7ea; color: #1c446e;")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # Widget Visualisasi Jaring
        self.trawl_view = TrawlGeometryWidget()
        main_layout.addWidget(self.trawl_view, stretch=1)

        # Panel Kontrol Pengaturan
        ctrl_group = QGroupBox("Pengaturan Geometri Trawl")
        ctrl_group.setStyleSheet("""
            QGroupBox {
                font-weight: bold;
                border: 1px solid #9ab4ce;
                border-radius: 5px;
                margin-top: 8px;
                padding-top: 10px;
                background-color: #f4f6f8;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
        """)
        grid = QGridLayout(ctrl_group)

        # 1. Kontrol Door Spread (S)
        self.spread_slider, self.spread_spin = self._create_control_pair(10.0, 50.0, 24.9, " m")
        grid.addWidget(QLabel("Door Spread (S):"), 0, 0)
        grid.addWidget(self.spread_slider, 0, 1)
        grid.addWidget(self.spread_spin, 0, 2)

        # 2. Kontrol Port Warp / Sweep (Kiri)
        self.port_slider, self.port_spin = self._create_control_pair(20.0, 60.0, 34.3, " m")
        grid.addWidget(QLabel("Port Warp (Kiri):"), 1, 0)
        grid.addWidget(self.port_slider, 1, 1)
        grid.addWidget(self.port_spin, 1, 2)

        # 3. Kontrol Starboard Warp / Sweep (Kanan)
        self.stbd_slider, self.stbd_spin = self._create_control_pair(20.0, 60.0, 34.0, " m")
        grid.addWidget(QLabel("Stbd Warp (Kanan):"), 2, 0)
        grid.addWidget(self.stbd_slider, 2, 1)
        grid.addWidget(self.stbd_spin, 2, 2)

        # Indikator Selisih Warp & Toggle Animasi Arus
        bottom_bar = QHBoxLayout()
        self.lbl_diff = QLabel("Selisih Warp: -0.3 m (Seimbang)")
        self.lbl_diff.setStyleSheet("font-weight: bold; color: #2c5e3b;")
        self.chk_anim = QCheckBox("Animasi Arus Air")
        self.chk_anim.setChecked(True)
        bottom_bar.addWidget(self.lbl_diff)
        bottom_bar.addStretch()
        bottom_bar.addWidget(self.chk_anim)
        grid.addLayout(bottom_bar, 3, 0, 1, 3)

        main_layout.addWidget(ctrl_group)

        # Hubungkan sinyal kontrol
        self.spread_spin.valueChanged.connect(self._on_params_changed)
        self.port_spin.valueChanged.connect(self._on_params_changed)
        self.stbd_spin.valueChanged.connect(self._on_params_changed)

        # Timer Animasi
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._animate)
        self.timer.start(80)

    def _create_control_pair(self, min_val: float, max_val: float, init_val: float, suffix: str):
        """Membuat pasangan Slider dan DoubleSpinBox yang tersinkronisasi."""
        slider = QSlider(Qt.Horizontal)
        slider.setRange(int(min_val * 10), int(max_val * 10))
        slider.setValue(int(init_val * 10))

        spin = QDoubleSpinBox()
        spin.setRange(min_val, max_val)
        spin.setSingleStep(0.1)
        spin.setDecimals(1)
        spin.setSuffix(suffix)
        spin.setValue(init_val)
        spin.setFixedWidth(82)

        # Sinkronisasi dua arah
        slider.valueChanged.connect(lambda v: spin.setValue(v / 10.0))
        spin.valueChanged.connect(lambda v: slider.setValue(int(round(v * 10))))

        return slider, spin

    def _on_params_changed(self):
        spread = self.spread_spin.value()
        port_w = self.port_spin.value()
        stbd_w = self.stbd_spin.value()
        diff = stbd_w - port_w

        if abs(diff) <= 0.5:
            status = "Seimbang"
            color = "#2c5e3b"
        elif diff > 0:
            status = "Miring ke Kanan (Stbd lebih panjang)"
            color = "#b35900"
        else:
            status = "Miring ke Kiri (Port lebih panjang)"
            color = "#b35900"

        self.lbl_diff.setText(f"Selisih Warp: {diff:+.1f} m ({status})")
        self.lbl_diff.setStyleSheet(f"font-weight: bold; color: {color};")

        self.trawl_view.update_state(
            spread=spread,
            port_sweep=port_w,
            stbd_sweep=stbd_w
        )

    def _animate(self):
        if self.chk_anim.isChecked():
            self.phase += 0.08
            base_spread = self.spread_spin.value()
            self.trawl_view.update_state(
                spread=base_spread + math.sin(self.phase * 0.5) * 0.25,
                flow=1.5 + math.sin(self.phase * 0.7) * 0.1,
                opening=14.8 + math.cos(self.phase * 0.6) * 0.2,
                clearance=max(0.1, 0.4 + math.sin(self.phase * 0.4) * 0.2),
                phase=self.phase
            )


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = TrawlSimulatorWindow()
    win.resize(520, 820)
    win.show()
    sys.exit(app.exec())