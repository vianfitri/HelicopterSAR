import sys
import math
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QLinearGradient, QPainterPath
)
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout


class TrawlGeometryWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(460, 680)

        # Data Telemetri Default (sesuai referensi gambar)
        self.door_spread = 24.9       # S (m)
        self.port_sweep = 34.3        # m
        self.stbd_sweep = 34.0        # m
        self.flow_speed = 1.5         # F1 (kn)
        self.vertical_opening = 14.8  # H (m)
        self.opening_trend = 1        # +1 naik (segitiga atas), -1 turun
        self.clearance = 0.4          # G (m)
        self.bottom_slope = -6.0      # derajat kemiringan dasar laut pada ikon G
        self.phase = 0.0

    def update_state(self, spread, flow, opening, clearance, phase):
        self.door_spread = spread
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

        # Kotak Lencana Huruf (S, F1, H, G)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#3c74a8")))
        painter.drawRoundedRect(badge_rect, 2, 2)

        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        # Kotak Nilai Utama
        painter.setPen(QPen(QColor("#5b88b5"), 1.2))
        painter.setBrush(QBrush(QColor(238, 241, 244, bg_alpha)))
        painter.drawRect(box_rect)

        # Jika ada ikon tren segitiga (pada indikator H)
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

        # Teks Angka Utama + Desimal + Satuan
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

        # Unit (m / kn)
        painter.setPen(QColor("#1c446e"))
        f_unit = QFont("Segoe UI", dec_font_size, QFont.Normal)
        painter.setFont(f_unit)
        unit_w = painter.fontMetrics().horizontalAdvance(unit)
        painter.drawText(
            QRectF(right_cursor - unit_w, box_rect.top(), unit_w, box_rect.height() - 4),
            Qt.AlignBottom | Qt.AlignRight, unit
        )
        right_cursor -= unit_w + 1

        # Angka Desimal (.9)
        if dec_part:
            f_dec = QFont("Segoe UI", dec_font_size, QFont.Bold)
            painter.setFont(f_dec)
            dec_w = painter.fontMetrics().horizontalAdvance(dec_part)
            painter.drawText(
                QRectF(right_cursor - dec_w, box_rect.top(), dec_w, box_rect.height() - 4),
                Qt.AlignBottom | Qt.AlignRight, dec_part
            )
            right_cursor -= dec_w + 1

        # Angka Utama (24)
        f_int = QFont("Segoe UI", int_font_size, QFont.Normal)
        painter.setFont(f_int)
        int_w = painter.fontMetrics().horizontalAdvance(int_part)
        painter.drawText(
            QRectF(right_cursor - int_w, box_rect.top(), int_w, box_rect.height() - 2),
            Qt.AlignBottom | Qt.AlignRight, int_part
        )
        right_cursor -= int_w + 6

        # Angka Nol Kecil di Depan (0 / 1)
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
        sway = math.sin(self.phase * 0.8) * 3.0

        # Koordinat Kunci Geometri
        door_y = 54.0
        door_half_span = min(w * 0.43, 195.0)
        port_door = QPointF(cx - door_half_span, door_y)
        stbd_door = QPointF(cx + door_half_span, door_y)

        # Titik belokan Bridles / Sweeps
        mid_sweep_y = 195.0
        port_mid = QPointF(cx - door_half_span * 0.62 + sway * 0.4, mid_sweep_y)
        stbd_mid = QPointF(cx + door_half_span * 0.62 + sway * 0.4, mid_sweep_y)

        # Ujung Sayap Jaring (Wingtips)
        wing_y = 248.0
        wing_half_w = min(w * 0.21, 95.0)
        port_wing = QPointF(cx - wing_half_w + sway * 0.7, wing_y)
        stbd_wing = QPointF(cx + wing_half_w + sway * 0.7, wing_y)

        # Batas Segmen Jaring (Hijau -> Biru -> Merah)
        green_end_y = 375.0
        green_half_w = wing_half_w * 0.72

        blue_end_y = 535.0
        blue_half_w = wing_half_w * 0.30

        cod_end_y = 655.0
        cod_tip_half_w = wing_half_w * 0.14
        cod_cx = cx + sway * 1.1

        # =================================================================
        # 2. GAMBAR KABEL SWEEPS / BRIDLES & TRAWL DOORS
        # =================================================================
        # Garis penghubung horizontal antar door
        painter.setPen(QPen(QColor("#3b73a8"), 2.0))
        painter.drawLine(port_door, stbd_door)

        # Kabel Sweeps (2 segmen sudut seperti aslinya)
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

        # Kotak Panjang Kabel Kiri & Kanan (34.3m & 34.0m)
        for pt_top, pt_bot, val_txt in [
            (port_door, port_mid, f"{self.port_sweep:.1f}m"),
            (stbd_door, stbd_mid, f"{self.stbd_sweep:.1f}m"),
        ]:
            mx = (pt_top.x() + pt_bot.x()) * 0.5
            my = (pt_top.y() + pt_bot.y()) * 0.5 + 8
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
        for ry in (572, 608):
            t = (ry - blue_end_y) / (cod_end_y - blue_end_y)
            hw = blue_half_w * (1 - t) + cod_tip_half_w * t
            painter.drawLine(QPointF(cod_cx - hw + 2, ry), QPointF(cod_cx + hw - 2, ry))

        # --- SEGMEN 2 (TENGAH): BELLY BIRU ---
        blue_path = QPainterPath()
        blue_path.moveTo(cx - green_half_w + sway * 0.85, green_end_y)
        blue_path.quadTo(cx + sway * 0.85, green_end_y + 10, cx + green_half_w + sway * 0.85, green_end_y)
        blue_path.lineTo(cod_cx + blue_half_w, blue_end_y)
        blue_path.quadTo(cod_cx, blue_end_y + 7, cod_cx - blue_half_w, blue_end_y)
        blue_path.closeSubpath()

        grad_blue = QLinearGradient(cx - green_half_w, 0, cx + green_half_w, 0)
        grad_blue.setColorAt(0.0, QColor("#5d9bc7"))
        grad_blue.setColorAt(0.35, QColor("#86c2eb"))
        grad_blue.setColorAt(0.75, QColor("#6fb0de"))
        grad_blue.setColorAt(1.0, QColor("#4982ab"))
        painter.setPen(QPen(QColor("#528cb5"), 1.0))
        painter.setBrush(QBrush(grad_blue))
        painter.drawPath(blue_path)

        # Garis rusuk melintang di segmen Biru
        painter.setPen(QPen(QColor("#5696c4"), 1.0))
        for by in (418, 462, 502):
            t = (by - green_end_y) / (blue_end_y - green_end_y)
            hw = green_half_w * (1 - t) + blue_half_w * t
            bcx = (cx + sway * 0.85) * (1 - t) + cod_cx * t
            painter.drawLine(QPointF(bcx - hw + 2, by), QPointF(bcx + hw - 2, by))

        # --- SEGMEN 1 (DEPAN): MULUT & SAYAP JARING HIJAU ---
        green_path = QPainterPath()
        green_path.moveTo(port_wing.x(), port_wing.y())
        # Lengkungan atas sayap kiri ke tengah headrope lalu ke sayap kanan
        green_path.quadTo(cx + sway * 0.7, wing_y + 42, stbd_wing.x(), stbd_wing.y())
        # Sisi kanan sedikit menggembung (wing panel)
        green_path.quadTo(stbd_wing.x() + 6, (wing_y + green_end_y) * 0.52,
                          cx + green_half_w + sway * 0.85, green_end_y)
        green_path.quadTo(cx + sway * 0.85, green_end_y + 10,
                          cx - green_half_w + sway * 0.85, green_end_y)
        green_path.quadTo(port_wing.x() - 6, (wing_y + green_end_y) * 0.52,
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
        # 4. HEADROPE (TITIK PELAMPUNG KUNING) & FOOTROPE (PEMBERAT HITAM)
        # =================================================================
        # Kurva Headrope (melengkung landai di depan)
        hr_path = QPainterPath()
        hr_ctrl = QPointF(cx + sway * 0.7, wing_y + 46)
        hr_path.moveTo(port_wing)
        hr_path.quadTo(hr_ctrl, stbd_wing)
        painter.setPen(QPen(QColor("#528c56"), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(hr_path)

        # Pelampung kuning sepanjang Headrope
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#e8d425")))
        for i in range(1, 18):
            t = i / 18.0
            pt = hr_path.pointAtPercent(t)
            painter.drawEllipse(pt, 2.3, 2.3)

        # Kurva Footrope / Groundgear (melengkung V lebih dalam ke bawah)
        fr_path = QPainterPath()
        fr_start = QPointF(port_wing.x() + 10, port_wing.y() + 14)
        fr_end = QPointF(stbd_wing.x() - 10, stbd_wing.y() + 14)
        fr_ctrl = QPointF(cx + sway * 0.75, wing_y + 150)
        fr_path.moveTo(fr_start)
        fr_path.quadTo(fr_ctrl, fr_end)
        painter.setPen(QPen(QColor("#4c5752"), 2.0))
        painter.drawPath(fr_path)

        # Pemberat / Bobbins sepanjang Footrope
        painter.setBrush(QBrush(QColor("#2c3330")))
        for i in range(1, 14):
            t = i / 14.0
            pt = fr_path.pointAtPercent(t)
            painter.drawRect(QRectF(pt.x() - 2.2, pt.y() - 2.2, 4.4, 4.4))

        # =================================================================
        # 5. KOTAK-KOTAK TELEMETRI & IKON KHAS SIMRAD TV80
        # =================================================================
        # A. Kotak S (Door Spread) di bagian atas
        s_box = QRectF(cx - 125, 22, 250, 62)
        self._draw_badge_box(
            painter, "S", s_box, f"{self.door_spread:.1f}", "m",
            prefix_zero="0", badge_on_right=True
        )

        # Panah putih + Lingkaran huruf C merah di bawah kotak S
        arrow = QPainterPath()
        arrow.moveTo(cx, 88)
        arrow.lineTo(cx + 11, 100)
        arrow.lineTo(cx + 4, 100)
        arrow.lineTo(cx + 4, 114)
        arrow.lineTo(cx - 4, 114)
        arrow.lineTo(cx - 4, 100)
        arrow.lineTo(cx - 11, 100)
        arrow.closeSubpath()
        painter.setPen(QPen(QColor("#4a79a8"), 1.2))
        painter.setBrush(QBrush(QColor("#ffffff")))
        painter.drawPath(arrow)

        c_circle = QRectF(cx - 16, 117, 32, 32)
        painter.setPen(QPen(QColor("#4a79a8"), 1.2))
        painter.setBrush(QBrush(QColor("#eef1f4")))
        painter.drawEllipse(c_circle)
        painter.setPen(QColor("#d92626"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        painter.drawText(c_circle, Qt.AlignCenter, "C")

        # B. Kotak F1 (Flow / Speed)
        f1_box = QRectF(cx - 68, 206, 136, 32)
        self._draw_badge_box(
            painter, "F1", f1_box, f"{self.flow_speed:.1f}", "kn",
            prefix_zero="0", badge_on_right=False
        )

        # C. Kotak H (Vertical Opening)
        h_box = QRectF(cx - 68, 242, 136, 32)
        self._draw_badge_box(
            painter, "H", h_box, f"{self.vertical_opening:.1f}", "m",
            prefix_zero="1", badge_on_right=False, trend=self.opening_trend
        )

        # D. Kotak G (Ground Clearance dengan ilustrasi dasar laut & bar hijau)
        g_box = QRectF(cx - 68, 278, 136, 74)
        # Gambar Lencana G
        g_badge = QRectF(g_box.left() - 27, g_box.top(), 24, 24)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#3c74a8")))
        painter.drawRoundedRect(g_badge, 2, 2)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
        painter.drawText(g_badge, Qt.AlignCenter, "G")

        # Kotak semi-transparan di atas mulut jaring
        painter.setPen(QPen(QColor("#5b88b5"), 1.2))
        painter.setBrush(QBrush(QColor(235, 242, 236, 175)))
        painter.drawRect(g_box)

        # Ilustrasi Wedge Dasar Laut + Indikator Hijau di dalam kotak G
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

        # Bar Status Hijau di ujung kanan wedge
        bar_rect = QRectF(wedge_right - 8, wedge_bot - 11, 7, 11)
        painter.setPen(QPen(QColor("#2c5e3b"), 1.0))
        painter.setBrush(QBrush(QColor("#149e49")))
        painter.drawRect(bar_rect)

        # Angka Clearance (0.4 m) di bawah wedge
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


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = QWidget()
    win.setWindowTitle("Simrad TV80 - Trawl Top View")
    win.setStyleSheet("background-color: #e7e7ea;")
    layout = QVBoxLayout(win)
    layout.setContentsMargins(0, 0, 0, 0)

    trawl_view = TrawlGeometryWidget()
    layout.addWidget(trawl_view)

    # Animasi gerakan lembut jaring di dalam air
    phase = [0.0]
    timer = QTimer()
    def animate():
        phase[0] += 0.08
        trawl_view.update_state(
            spread=24.9 + math.sin(phase[0] * 0.5) * 0.4,
            flow=1.5 + math.sin(phase[0] * 0.7) * 0.1,
            opening=14.8 + math.cos(phase[0] * 0.6) * 0.2,
            clearance=max(0.1, 0.4 + math.sin(phase[0] * 0.4) * 0.2),
            phase=phase[0]
        )
    timer.timeout.connect(animate)
    timer.start(100)

    win.resize(480, 700)
    win.show()
    sys.exit(app.exec())