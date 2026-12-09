import sys
import math
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QLinearGradient, QPainterPath
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QFrame
)


class TrawlGeometryWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 680)

        # Data Telemetri Default
        self.door_spread = 24.9       # S (m) - Lebar antar door
        self.port_warp = 34.3         # Panjang warp kiri (m)
        self.stbd_warp = 34.0         # Panjang warp kanan (m)
        self.flow_speed = 1.5         # F1 (kn)
        self.vertical_opening = 14.8  # H (m)
        self.opening_trend = 1        # +1 naik, -1 turun
        self.clearance = 0.4          # G (m)
        self.phase = 0.0

    def update_state(self, spread, port_warp, stbd_warp, flow, opening, clearance, phase):
        self.door_spread = spread
        self.port_warp = port_warp
        self.stbd_warp = stbd_warp
        self.flow_speed = flow
        self.vertical_opening = opening
        self.clearance = clearance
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

        painter.setPen(QColor("#1c446e"))
        f_unit = QFont("Segoe UI", dec_font_size, QFont.Normal)
        painter.setFont(f_unit)
        unit_w = painter.fontMetrics().horizontalAdvance(unit)
        painter.drawText(
            QRectF(right_cursor - unit_w, box_rect.top(), unit_w, box_rect.height() - 4),
            Qt.AlignBottom | Qt.AlignRight, unit
        )
        right_cursor -= unit_w + 1

        if dec_part:
            f_dec = QFont("Segoe UI", dec_font_size, QFont.Bold)
            painter.setFont(f_dec)
            dec_w = painter.fontMetrics().horizontalAdvance(dec_part)
            painter.drawText(
                QRectF(right_cursor - dec_w, box_rect.top(), dec_w, box_rect.height() - 4),
                Qt.AlignBottom | Qt.AlignRight, dec_part
            )
            right_cursor -= dec_w + 1

        f_int = QFont("Segoe UI", int_font_size, QFont.Normal)
        painter.setFont(f_int)
        int_w = painter.fontMetrics().horizontalAdvance(int_part)
        painter.drawText(
            QRectF(right_cursor - int_w, box_rect.top(), int_w, box_rect.height() - 2),
            Qt.AlignBottom | Qt.AlignRight, int_part
        )
        right_cursor -= int_w + 6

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
        # KALKULASI KINEMATIKA WARP & DOOR SPREAD
        # =================================================================
        # Skala piksel per meter untuk lebar horizontal
        px_per_m_x = min(w / 46.0, 9.5)
        # Skala piksel per meter untuk pergeseran panjang warp
        px_per_m_y = 4.2

        # 1) Pengaruh Door Spread terhadap bentangan pintu & bukaan sayap jaring
        door_half_span = np.clip((self.door_spread * 0.5) * px_per_m_x, 45.0, w * 0.45)

        # Rasio spread terhadap kondisi nominal (24.9m)
        spread_ratio = self.door_spread / 24.9
        # Bukaan sayap jaring mengikuti lebar spread door (proporsional namun dibatasi)
        wing_half_w = np.clip(door_half_span * 0.48, 28.0, w * 0.32)

        # 2) Pengaruh Perbedaan Panjang Warp (Port vs Starboard)
        warp_diff = self.port_warp - self.stbd_warp  # positif = Port lebih panjang (mundur ke bawah)
        # Pergeseran vertikal masing-masing door relatif terhadap rata-rata warp
        avg_warp = (self.port_warp + self.stbd_warp) * 0.5
        base_door_y = 62.0 + (avg_warp - 34.0) * 1.4

        port_y_offset = (warp_diff * 0.5) * px_per_m_y
        stbd_y_offset = -(warp_diff * 0.5) * px_per_m_y

        # Sudut kemiringan (skew angle) garis antar-door dalam radian
        skew_angle = math.atan2(port_y_offset - stbd_y_offset, door_half_span * 2.0)

        # Ketika satu warp lebih pendek, jaring sedikit tertarik ke sisi warp yang lebih pendek
        lateral_pull = -warp_diff * 1.8

        port_door = QPointF(cx - door_half_span + lateral_pull * 0.3, base_door_y + port_y_offset)
        stbd_door = QPointF(cx + door_half_span + lateral_pull * 0.3, base_door_y + stbd_y_offset)
        door_mid = QPointF((port_door.x() + stbd_door.x()) * 0.5, (port_door.y() + stbd_door.y()) * 0.5)

        # Titik belokan Bridles / Sweeps mengikuti posisi masing-masing door + panjang warp-nya
        port_sweep_len_px = 132.0 + (self.port_warp - 34.0) * 2.2
        stbd_sweep_len_px = 132.0 + (self.stbd_warp - 34.0) * 2.2

        port_mid = QPointF(
            port_door.x() + (door_half_span * 0.38) + lateral_pull * 0.4 + sway * 0.4,
            port_door.y() + port_sweep_len_px
        )
        stbd_mid = QPointF(
            stbd_door.x() - (door_half_span * 0.38) + lateral_pull * 0.4 + sway * 0.4,
            stbd_door.y() + stbd_sweep_len_px
        )

        # Ujung Sayap Jaring (Wingtips) ikut miring mengikuti perbedaan warp dan melebar mengikuti spread
        wing_center_x = cx + lateral_pull * 0.75 + sway * 0.7
        wing_center_y = max(port_mid.y(), stbd_mid.y()) + 46.0 - abs(warp_diff) * 0.5

        # Tinggi sayap kiri & kanan berbeda sesuai sudut skew warp
        wing_skew_dy = math.tan(skew_angle) * wing_half_w * 0.85
        port_wing = QPointF(wing_center_x - wing_half_w, wing_center_y + wing_skew_dy)
        stbd_wing = QPointF(wing_center_x + wing_half_w, wing_center_y - wing_skew_dy)

        # Efek kontraksi memanjang: jika spread sangat lebar, panjang jaring sedikit memendek
        length_scale = np.clip(1.08 - (spread_ratio - 1.0) * 0.22, 0.82, 1.22)

        # Batas Segmen Jaring (Hijau -> Biru -> Merah)
        green_len = 126.0 * length_scale
        green_end_y = wing_center_y + green_len
        green_half_w = wing_half_w * 0.72
        green_cx = wing_center_x + lateral_pull * 0.2 + sway * 0.15
        green_skew_dy = wing_skew_dy * 0.55

        blue_len = 158.0 * length_scale
        blue_end_y = green_end_y + blue_len
        blue_half_w = max(14.0, wing_half_w * 0.30)
        blue_cx = green_cx + lateral_pull * 0.25 + sway * 0.25

        cod_len = 118.0 * length_scale
        cod_end_y = blue_end_y + cod_len
        cod_tip_half_w = max(7.0, wing_half_w * 0.14)
        cod_cx = blue_cx + lateral_pull * 0.2 + sway * 0.25

        # =================================================================
        # 2. GAMBAR KABEL SWEEPS / BRIDLES & TRAWL DOORS
        # =================================================================
        painter.setPen(QPen(QColor("#3b73a8"), 2.0))
        painter.drawLine(port_door, stbd_door)

        painter.setPen(QPen(QColor("#555a60"), 1.8))
        painter.drawLine(port_door, port_mid)
        painter.drawLine(port_mid, port_wing)
        painter.drawLine(stbd_door, stbd_mid)
        painter.drawLine(stbd_mid, stbd_wing)

        # Titik Lingkaran Trawl Doors
        painter.setPen(QPen(QColor("#1e4976"), 1.5))
        painter.setBrush(QBrush(QColor("#2c689c")))
        painter.drawEllipse(port_door, 5.5, 5.5)
        painter.drawEllipse(stbd_door, 5.5, 5.5)

        # Kotak Panjang Kabel Kiri & Kanan
        for pt_top, pt_bot, val_txt in [
            (port_door, port_mid, f"{self.port_warp:.1f}m"),
            (stbd_door, stbd_mid, f"{self.stbd_warp:.1f}m"),
        ]:
            mx = (pt_top.x() + pt_bot.x()) * 0.5
            my = (pt_top.y() + pt_bot.y()) * 0.5 + 4
            lbl_box = QRectF(mx - 32, my - 11, 64, 22)
            painter.setPen(QPen(QColor("#759bc0"), 1.0))
            painter.setBrush(QBrush(QColor("#eef1f4")))
            painter.drawRect(lbl_box)
            painter.setPen(QColor("#1c446e"))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(lbl_box, Qt.AlignCenter, val_txt)

        # =================================================================
        # 3. GAMBAR BADAN JARING 3 SEGMEN (HIJAU - BIRU - MERAH)
        # =================================================================
        # --- SEGMEN 3: COD-END MERAH ---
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

        painter.setPen(QPen(QColor("#b56262"), 0.9))
        for frac in (0.32, 0.64):
            ry = blue_end_y + cod_len * frac
            hw = blue_half_w * (1 - frac) + cod_tip_half_w * frac
            painter.drawLine(QPointF(cod_cx - hw + 2, ry), QPointF(cod_cx + hw - 2, ry))

        # --- SEGMEN 2: BELLY BIRU ---
        g_left_bot = QPointF(green_cx - green_half_w, green_end_y + green_skew_dy)
        g_right_bot = QPointF(green_cx + green_half_w, green_end_y - green_skew_dy)

        blue_path = QPainterPath()
        blue_path.moveTo(g_left_bot)
        blue_path.quadTo(green_cx, green_end_y + 10, g_right_bot)
        blue_path.lineTo(cod_cx + blue_half_w, blue_end_y)
        blue_path.quadTo(cod_cx, blue_end_y + 7, cod_cx - blue_half_w, blue_end_y)
        blue_path.closeSubpath()

        grad_blue = QLinearGradient(g_left_bot.x(), 0, g_right_bot.x(), 0)
        grad_blue.setColorAt(0.0, QColor("#5d9bc7"))
        grad_blue.setColorAt(0.35, QColor("#86c2eb"))
        grad_blue.setColorAt(0.75, QColor("#6fb0de"))
        grad_blue.setColorAt(1.0, QColor("#4982ab"))
        painter.setPen(QPen(QColor("#528cb5"), 1.0))
        painter.setBrush(QBrush(grad_blue))
        painter.drawPath(blue_path)

        painter.setPen(QPen(QColor("#5696c4"), 1.0))
        for frac in (0.28, 0.55, 0.80):
            by = green_end_y + blue_len * frac
            hw = green_half_w * (1 - frac) + blue_half_w * frac
            bcx = green_cx * (1 - frac) + cod_cx * frac
            skew_r = green_skew_dy * (1 - frac)
            painter.drawLine(QPointF(bcx - hw + 2, by + skew_r), QPointF(bcx + hw - 2, by - skew_r))

        # --- SEGMEN 1: MULUT & SAYAP JARING HIJAU ---
        green_path = QPainterPath()
        green_path.moveTo(port_wing)
        green_path.quadTo(wing_center_x, wing_center_y + 42 * length_scale, stbd_wing)
        green_path.quadTo(stbd_wing.x() + 5, (stbd_wing.y() + g_right_bot.y()) * 0.52,
                          g_right_bot.x(), g_right_bot.y())
        green_path.quadTo(green_cx, green_end_y + 10, g_left_bot.x(), g_left_bot.y())
        green_path.quadTo(port_wing.x() - 5, (port_wing.y() + g_left_bot.y()) * 0.52,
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
        hr_ctrl = QPointF(wing_center_x, wing_center_y + 46 * length_scale)
        hr_path.moveTo(port_wing)
        hr_path.quadTo(hr_ctrl, stbd_wing)
        painter.setPen(QPen(QColor("#528c56"), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(hr_path)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#e8d425")))
        num_floats = max(12, int(wing_half_w / 5.2))
        for i in range(1, num_floats):
            pt = hr_path.pointAtPercent(i / float(num_floats))
            painter.drawEllipse(pt, 2.3, 2.3)

        fr_path = QPainterPath()
        fr_start = QPointF(port_wing.x() + wing_half_w * 0.11, port_wing.y() + 14)
        fr_end = QPointF(stbd_wing.x() - wing_half_w * 0.11, stbd_wing.y() + 14)
        fr_ctrl = QPointF(wing_center_x + lateral_pull * 0.1, wing_center_y + 148 * length_scale)
        fr_path.moveTo(fr_start)
        fr_path.quadTo(fr_ctrl, fr_end)
        painter.setPen(QPen(QColor("#4c5752"), 2.0))
        painter.drawPath(fr_path)

        painter.setBrush(QBrush(QColor("#2c3330")))
        num_bobbins = max(10, int(wing_half_w / 6.5))
        for i in range(1, num_bobbins):
            pt = fr_path.pointAtPercent(i / float(num_bobbins))
            painter.drawRect(QRectF(pt.x() - 2.2, pt.y() - 2.2, 4.4, 4.4))

        # =================================================================
        # 5. KOTAK-KOTAK TELEMETRI & IKON KHAS SIMRAD TV80
        # =================================================================
        # Kotak S (Door Spread) mengikuti titik tengah antar-door
        s_box = QRectF(door_mid.x() - 120, door_mid.y() - 32, 240, 60)
        self._draw_badge_box(
            painter, "S", s_box, f"{self.door_spread:.1f}", "m",
            prefix_zero="0", badge_on_right=True
        )

        # Panah putih + Lingkaran huruf C merah di bawah kotak S
        arrow_y = s_box.bottom() + 4
        arrow = QPainterPath()
        arrow.moveTo(door_mid.x(), arrow_y)
        arrow.lineTo(door_mid.x() + 11, arrow_y + 12)
        arrow.lineTo(door_mid.x() + 4, arrow_y + 12)
        arrow.lineTo(door_mid.x() + 4, arrow_y + 26)
        arrow.lineTo(door_mid.x() - 4, arrow_y + 26)
        arrow.lineTo(door_mid.x() - 4, arrow_y + 12)
        arrow.lineTo(door_mid.x() - 11, arrow_y + 12)
        arrow.closeSubpath()
        painter.setPen(QPen(QColor("#4a79a8"), 1.2))
        painter.setBrush(QBrush(QColor("#ffffff")))
        painter.drawPath(arrow)

        c_circle = QRectF(door_mid.x() - 16, arrow_y + 29, 32, 32)
        painter.setPen(QPen(QColor("#4a79a8"), 1.2))
        painter.setBrush(QBrush(QColor("#eef1f4")))
        painter.drawEllipse(c_circle)
        painter.setPen(QColor("#d92626"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        painter.drawText(c_circle, Qt.AlignCenter, "C")

        # Indikator Peringatan Asimetri Warp jika selisih > 0.5 m
        if abs(warp_diff) >= 0.5:
            side_txt = "PORT LONGER" if warp_diff > 0 else "STBD LONGER"
            warn_rect = QRectF(door_mid.x() - 78, c_circle.bottom() + 6, 156, 20)
            painter.setPen(QPen(QColor("#c94a4a"), 1.0))
            painter.setBrush(QBrush(QColor("#fbeaea")))
            painter.drawRoundedRect(warn_rect, 3, 3)
            painter.setPen(QColor("#b82525"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.drawText(warn_rect, Qt.AlignCenter, f"ΔWARP: {abs(warp_diff):.1f}m ({side_txt})")

        # Kotak F1, H, G mengikuti pergeseran posisi mulut jaring
        ui_cx = wing_center_x
        ui_top = wing_center_y - 42

        f1_box = QRectF(ui_cx - 68, ui_top, 136, 32)
        self._draw_badge_box(
            painter, "F1", f1_box, f"{self.flow_speed:.1f}", "kn",
            prefix_zero="0", badge_on_right=False
        )

        h_box = QRectF(ui_cx - 68, ui_top + 36, 136, 32)
        self._draw_badge_box(
            painter, "H", h_box, f"{self.vertical_opening:.1f}", "m",
            prefix_zero="1", badge_on_right=False, trend=self.opening_trend
        )

        g_box = QRectF(ui_cx - 68, ui_top + 72, 136, 74)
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


# =====================================================================
# DEMO INTERAKTIF DENGAN KONTROL WARP & DOOR SPREAD
# =====================================================================
class TrawlInteractiveDemo(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Simrad TV80 - Trawl Warp & Spread Kinematics")
        self.setStyleSheet("background-color: #d6dae0; color: #1c446e;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.trawl_view = TrawlGeometryWidget()
        layout.addWidget(self.trawl_view, stretch=1)

        # Panel Kontrol Simulasi Winch & Spread
        ctrl_frame = QFrame()
        ctrl_frame.setStyleSheet("""
            QFrame {
                background-color: #eef1f4;
                border: 1px solid #759bc0;
                border-radius: 4px;
            }
            QLabel { border: none; font-weight: bold; font-size: 11px; }
        """)
        c_layout = QVBoxLayout(ctrl_frame)
        c_layout.setContentsMargins(10, 8, 10, 8)
        c_layout.setSpacing(6)

        self.sl_spread, self.lbl_spread = self._make_slider(c_layout, "Door Spread (S):", 120, 400, 249, "m")
        self.sl_port, self.lbl_port = self._make_slider(c_layout, "Port Warp Length:", 250, 480, 343, "m")
        self.sl_stbd, self.lbl_stbd = self._make_slider(c_layout, "Stbd Warp Length:", 250, 480, 340, "m")

        layout.addWidget(ctrl_frame)

        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(80)

    def _make_slider(self, parent_layout, title, min_v, max_v, init_v, unit):
        row = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setFixedWidth(125)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(min_v, max_v)
        slider.setValue(init_v)

        lbl_val = QLabel(f"{init_v / 10.0:.1f} {unit}")
        lbl_val.setFixedWidth(55)
        lbl_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        slider.valueChanged.connect(lambda v: lbl_val.setText(f"{v / 10.0:.1f} {unit}"))

        row.addWidget(lbl_t)
        row.addWidget(slider)
        row.addWidget(lbl_val)
        parent_layout.addLayout(row)
        return slider, lbl_val

    def _on_tick(self):
        self.phase += 0.08
        spread = self.sl_spread.value() / 10.0
        port_w = self.sl_port.value() / 10.0
        stbd_w = self.sl_stbd.value() / 10.0

        # Bukaan vertikal (H) sedikit menyusut jika spread terlalu lebar
        opening = max(6.0, 14.8 - (spread - 24.9) * 0.28 + math.cos(self.phase * 0.6) * 0.15)
        flow = 1.5 + math.sin(self.phase * 0.7) * 0.1
        clearance = max(0.1, 0.4 + math.sin(self.phase * 0.4) * 0.15)

        self.trawl_view.update_state(spread, port_w, stbd_w, flow, opening, clearance, self.phase)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    demo = TrawlInteractiveDemo()
    demo.resize(500, 820)
    demo.show()
    sys.exit(app.exec())