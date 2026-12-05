import sys
import math
import random
import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QImage,
    QConicalGradient, QPolygonF, QPainterPath
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QSlider, QPushButton, QComboBox, QFrame, QGroupBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QCheckBox
)


@dataclass
class FishSchool:
    id: str
    x: float          # Posisi X dunia (meter, Timur +)
    y: float          # Posisi Y dunia (meter, Utara +)
    depth: float      # Kedalaman (meter)
    radius: float     # Radius rata-rata gerombolan (meter)
    density: float    # Kepadatan akustik (0.4 - 1.0)
    vx: float         # Kecepatan X (m/s)
    vy: float         # Kecepatan Y (m/s)
    elongation: float = 1.6
    morph_phase: float = 0.0
    harmonics: List[Tuple[int, float, float]] = field(default_factory=list)
    last_bearing: float = 0.0
    last_range: float = 0.0
    is_visible: bool = False
    in_beam_slice: bool = False

    def __post_init__(self):
        if not self.harmonics:
            rng = random.Random(hash(self.id))
            self.harmonics = [
                (2, rng.uniform(0.10, 0.22), rng.uniform(0, math.tau)),
                (3, rng.uniform(0.08, 0.18), rng.uniform(0, math.tau)),
                (5, rng.uniform(0.04, 0.10), rng.uniform(0, math.tau)),
            ]


@dataclass
class WakeParticle:
    x: float
    y: float
    age: float
    max_age: float
    spread: float


def build_furuno_maroon_lut() -> np.ndarray:
    """
    Lookup Table (LUT) 256 warna BGRA bergaya palet akustik Furuno/Simrad Red-Tone:
    0       : Latar gelap anjungan malam (kolom air bersih)
    1..65   : Biru kehijauan tua / zaitun gelap (volume reverberation & clutter rendah)
    66..125 : Kuning kecokelatan / oker (gema sedang / tepi gerombolan)
    126..185: Oranye kemerahan -> Merah terang (gerombolan ikan / mulut trawl / batas dasar)
    186..255: Merah marun gelap / merah bata tua (hamparan seabed & inti gerombolan padat)
    """
    stops = [
        (0,   (18, 12, 8, 255)),      # B, G, R, A -> Hitam kecokelatan sangat gelap
        (25,  (28, 22, 16, 255)),     # Background noise floor
        (55,  (32, 68, 42, 255)),     # Hijau zaitun gelap (plankton / weak clutter)
        (90,  (25, 115, 110, 255)),   # Kuning oker / cokelat keemasan
        (130, (20, 95, 185, 255)),    # Oranye tua
        (165, (25, 42, 225, 255)),    # Merah terang (ikan padat / first bottom strike)
        (205, (22, 22, 145, 255)),    # Merah marun sedang (hamparan seabed / inti ikan)
        (255, (14, 12, 82, 255)),     # Merah marun sangat gelap (seabed keras / > -30 dB)
    ]
    lut = np.zeros((256, 4), dtype=np.uint8)
    for i in range(len(stops) - 1):
        idx0, c0 = stops[i]
        idx1, c1 = stops[i + 1]
        span = idx1 - idx0
        for k in range(span + 1):
            t = k / span
            for ch in range(4):
                lut[idx0 + k, ch] = int(c0[ch] * (1.0 - t) + c1[ch] * t)
    return lut


class SonarDisplayWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(680, 680)
        self.setMouseTracking(True)

        # Resolusi Grid Polar Akustik (360 derajat x 240 range bins)
        self.num_angles = 360
        self.num_bins = 240
        self.echo_grid = np.zeros((self.num_angles, self.num_bins), dtype=np.float32)
        self.lut_bgra = build_furuno_maroon_lut()

        # Precompute lookup koordinat raster PPI (520x520 piksel)
        self.tex_size = 520
        self._init_polar_raster_map()

        # Parameter Kapal & Lingkungan Laut
        self.vessel_x = 0.0
        self.vessel_y = 0.0
        self.vessel_heading = 35.0
        self.vessel_speed = 2.6
        self.sea_depth = 85.0         # Kedalaman dasar laut di bawah kapal (meter)
        self.seabed_slope_deg = 5.5   # Kemiringan dasar laut (derajat, naik ke arah Timur Laut)
        self.slope_azimuth_deg = 55.0 # Arah kenaikan dasar laut (dangkal ke arah 055° NE)

        # Parameter Sonar
        self.max_range = 500.0
        self.gain = 82                # 20 - 100
        self.clutter_filter = 32      # 0 - 85
        self.tilt_angle = -11.0       # Derajat (negatif ke bawah)
        self.vertical_beamwidth = 11.0
        self.beam_angle = 0.0
        self.scan_speed = 150.0       # Derajat per detik
        self.head_up = True
        self.is_running = True
        self.sim_time = 0.0

        # Parameter Trawl Gear
        self.trawl_deployed = True
        self.warp_length = 210.0
        self.door_spread = 75.0
        self.trawl_depth = 40.0
        self.trawl_bearing_world = (self.vessel_heading + 180.0) % 360.0
        self.show_trawl_overlay = True

        # Jejak Propeller Wake
        self.wake_particles: List[WakeParticle] = []
        self._wake_accum = 0.0

        # Data Kelompok Ikan
        self.schools: List[FishSchool] = []
        self.selected_school: Optional[FishSchool] = None
        self.mouse_range_bearing = (0.0, 0.0)

        self._init_default_schools()

        # Timer Simulasi (30 FPS)
        self.dt = 0.033
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_simulation)
        self.timer.start(int(self.dt * 1000))

    def _init_polar_raster_map(self):
        half = self.tex_size / 2.0
        y_idx, x_idx = np.indices((self.tex_size, self.tex_size), dtype=np.float32)
        dx = x_idx - half
        dy = half - y_idx

        r_norm = np.hypot(dx, dy) / half
        self.valid_mask = r_norm <= 1.0

        angles_deg = (np.degrees(np.arctan2(dx, dy)) + 360.0) % 360.0
        self.angle_map = np.clip(angles_deg.astype(np.int32), 0, self.num_angles - 1)
        self.bin_map = np.clip((r_norm * (self.num_bins - 1)).astype(np.int32), 0, self.num_bins - 1)

    def _init_default_schools(self):
        self.schools = [
            FishSchool("FS-01", 135.0, 205.0, 42.0, 34.0, 0.94, -0.5, -0.4, elongation=1.9, morph_phase=0.4),
            FishSchool("FS-02", -210.0, 145.0, 52.0, 48.0, 0.88, 0.7, -0.3, elongation=2.3, morph_phase=1.8),
            FishSchool("FS-03", 75.0, -280.0, 58.0, 26.0, 0.82, -0.4, 0.6, elongation=1.4, morph_phase=3.1),
            FishSchool("FS-04", -115.0, -175.0, 44.0, 42.0, 0.96, 0.3, 0.5, elongation=2.1, morph_phase=4.5),
            FishSchool("FS-05", 295.0, -85.0, 56.0, 30.0, 0.75, -0.6, 0.2, elongation=1.7, morph_phase=2.2),
        ]
        self.echo_grid.fill(0.0)

    def _compute_tilt_response(self, horizontal_range: float, target_depth: float) -> float:
        if horizontal_range < 5.0:
            return 0.25
        target_elev_deg = -math.degrees(math.atan2(target_depth, horizontal_range))
        angle_diff = abs(target_elev_deg - self.tilt_angle)
        half_bw = self.vertical_beamwidth * 0.5
        if angle_diff <= half_bw:
            return 1.0
        elif angle_diff <= half_bw * 1.9:
            return max(0.0, 1.0 - (angle_diff - half_bw) / (half_bw * 0.9))
        return 0.0

    def _seabed_depth_array(self, wx_arr: np.ndarray, wy_arr: np.ndarray) -> np.ndarray:
        """
        Menghitung kedalaman dasar laut sepanjang ray (vektor NumPy):
        - Kemiringan dasar laut (slope) relatif terhadap posisi kapal
        - Variasi batimetri alami (punggungan / cekungan dasar laut)
        """
        dx = wx_arr - self.vessel_x
        dy = wy_arr - self.vessel_y
        slope_rad = math.radians(self.slope_azimuth_deg)
        # Proyeksi jarak searah kemiringan dasar laut (positif = makin dangkal)
        upslope_dist = dx * math.sin(slope_rad) + dy * math.cos(slope_rad)
        slope_change = upslope_dist * math.tan(math.radians(self.seabed_slope_deg))

        undulation = (
            7.5 * np.sin(wx_arr * 0.0042 + wy_arr * 0.0031) +
            4.2 * np.cos(wx_arr * 0.0085 - wy_arr * 0.0068) +
            2.4 * np.sin(wx_arr * 0.017 + wy_arr * 0.015)
        )
        return np.maximum(14.0, self.sea_depth - slope_change + undulation)

    def spawn_school_at_screen(self, sx: float, sy: float):
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius_px = min(cx, cy) - 45.0
        if radius_px <= 0:
            return

        dx_px = sx - cx
        dy_px = cy - sy
        dist_px = math.hypot(dx_px, dy_px)
        if dist_px > radius_px:
            return

        scale = self.max_range / radius_px
        rel_angle_rad = math.atan2(dx_px, dy_px)
        world_angle_rad = rel_angle_rad + (math.radians(self.vessel_heading) if self.head_up else 0.0)

        dist_m = dist_px * scale
        wx = self.vessel_x + dist_m * math.sin(world_angle_rad)
        wy = self.vessel_y + dist_m * math.cos(world_angle_rad)

        local_bottom = float(self._seabed_depth_array(np.array([wx]), np.array([wy]))[0])
        beam_center_depth = min(
            local_bottom - 6.0,
            max(10.0, dist_m * math.tan(math.radians(abs(self.tilt_angle))))
        )
        idx = len(self.schools) + 1
        new_school = FishSchool(
            id=f"FS-{idx:02d}",
            x=wx,
            y=wy,
            depth=round(beam_center_depth, 1),
            radius=round(random.uniform(22.0, 52.0), 1),
            density=round(random.uniform(0.75, 0.98), 2),
            vx=round(random.uniform(-1.0, 1.0), 2),
            vy=round(random.uniform(-1.0, 1.0), 2),
            elongation=round(random.uniform(1.3, 2.4), 2),
            morph_phase=random.uniform(0, math.tau),
        )
        self.schools.append(new_school)
        self.selected_school = new_school

    def _simulate_acoustic_ping(self, disp_deg: int):
        """
        Menghitung profil gema 1D (0..max_range) pada satu sudut sapuan (disp_deg):
        1. Acoustic speckle & volume reverberation
        2. Pantulan dasar laut berkelanjutan hingga batas max_range dengan peluruhan alami
        3. Kontribusi gema gerombolan ikan, jaring trawl, dan propeller wake
        """
        ranges = np.linspace(2.0, self.max_range, self.num_bins, dtype=np.float32)
        gain_mult = (self.gain / 75.0) ** 1.15
        clutter_thresh = (self.clutter_filter / 100.0) * 0.34

        # 1. Volume reverberation + acoustic speckle noise
        speckle = np.random.rayleigh(scale=0.105, size=self.num_bins).astype(np.float32)
        tvg = 0.85 + 0.32 * (ranges / self.max_range)
        ray = speckle * tvg * gain_mult

        # Koordinat dunia di sepanjang ray ini
        world_deg = (disp_deg + self.vessel_heading) % 360.0 if self.head_up else float(disp_deg)
        world_rad = math.radians(world_deg)
        sin_w = math.sin(world_rad)
        cos_w = math.cos(world_rad)

        wx_arr = self.vessel_x + ranges * sin_w
        wy_arr = self.vessel_y + ranges * cos_w

        # 2. Pantulan Dasar Laut Berkelanjutan (Continuous Seabed Backscatter)
        # Begitu tepi bawah beam menyentuh dasar laut, gema dasar laut terus berlanjut
        # hingga tepi luar layar PPI dengan peluruhan sudut & jarak alami (tanpa lubang donat di luar).
        if self.tilt_angle < -0.5:
            local_depths = self._seabed_depth_array(wx_arr, wy_arr)
            # Sudut elevasi dari transduser ke dasar laut di setiap bin jarak (negatif)
            elev_angles = -np.degrees(np.arctan2(local_depths, ranges))
            half_bw = self.vertical_beamwidth * 0.55
            lower_beam_edge = self.tilt_angle - half_bw

            # Dasar laut mulai terdeteksi begitu elev_angles >= lower_beam_edge
            seabed_mask = elev_angles >= lower_beam_edge
            if np.any(seabed_mask):
                elev_hit = elev_angles[seabed_mask]
                r_hit = ranges[seabed_mask]

                # Selisih sudut dari pusat beam (tilt_angle)
                delta_from_center = elev_hit - self.tilt_angle

                # Puncak pantulan utama (First Bottom Strike) tepat saat melewati pusat beam,
                # diikuti tail reverberation & sidelobe yang meluruh halus hingga batas max_range
                main_lobe = np.exp(-0.5 * (delta_from_center / (half_bw * 0.65)) ** 2)
                tail_decay = np.where(
                    delta_from_center > 0.0,
                    np.exp(-delta_from_center * 0.055) * (1.0 - 0.18 * (r_hit / self.max_range)),
                    0.0
                )
                envelope = np.maximum(main_lobe, 0.78 * tail_decay)

                # Tekstur kekasaran dasar laut (speckle akustik dasar laut)
                n_hit = np.count_nonzero(seabed_mask)
                bottom_texture = np.random.uniform(0.76, 1.18, size=n_hit).astype(np.float32)

                # Intensitas dasar laut: ~0.68 - 0.96 -> terpetakan ke Merah Terang -> Merah Marun Gelap
                seabed_echo = (0.32 + 0.64 * envelope) * bottom_texture * gain_mult
                ray[seabed_mask] = np.maximum(ray[seabed_mask], seabed_echo)

        # 3. Propeller Wake Clutter di belakang buritan
        for wp in self.wake_particles:
            dx = wp.x - self.vessel_x
            dy = wp.y - self.vessel_y
            along = dx * sin_w + dy * cos_w
            if 0.0 < along < self.max_range:
                perp = abs(dx * cos_w - dy * sin_w)
                if perp <= wp.spread * 1.5:
                    life = 1.0 - (wp.age / wp.max_age)
                    tilt_att = max(0.25, 1.0 - abs(self.tilt_angle) / 35.0)
                    b_idx = int((along / self.max_range) * (self.num_bins - 1))
                    if 0 <= b_idx < self.num_bins:
                        wake_val = 0.58 * life * tilt_att * gain_mult * random.uniform(0.6, 1.2)
                        ray[b_idx] = max(ray[b_idx], wake_val)

        # 4. Kontribusi Jaring Trawl & Trawl Doors
        if self.trawl_deployed and self.warp_length <= self.max_range:
            tilt_resp = self._compute_tilt_response(self.warp_length, self.trawl_depth)
            if tilt_resp > 0.15:
                trawl_rad = math.radians(self.trawl_bearing_world)
                mouth_wx = self.vessel_x + self.warp_length * math.sin(trawl_rad)
                mouth_wy = self.vessel_y + self.warp_length * math.cos(trawl_rad)
                perp_rad = trawl_rad + math.pi / 2.0
                half_sp = self.door_spread * 0.5

                for t in np.linspace(-1.0, 1.0, 15):
                    is_door = abs(t) > 0.88
                    sag = (1.0 - t * t) * (self.door_spread * 0.35)
                    px = mouth_wx + (t * half_sp) * math.sin(perp_rad) + sag * math.sin(trawl_rad)
                    py = mouth_wy + (t * half_sp) * math.cos(perp_rad) + sag * math.cos(trawl_rad)

                    dx, dy = px - self.vessel_x, py - self.vessel_y
                    along = dx * sin_w + dy * cos_w
                    if 0.0 < along < self.max_range:
                        perp = abs(dx * cos_w - dy * sin_w)
                        hit_w = 7.5 if is_door else 5.0
                        if perp <= hit_w:
                            b_idx = int((along / self.max_range) * (self.num_bins - 1))
                            if 0 <= b_idx < self.num_bins:
                                strength = (0.96 if is_door else 0.70) * tilt_resp * gain_mult
                                ray[b_idx] = max(ray[b_idx], strength)

        # 5. Kontribusi Gerombolan Ikan (Fish Schools Organik)
        for fs in self.schools:
            if not fs.is_visible or not fs.in_beam_slice:
                continue
            dx = fs.x - self.vessel_x
            dy = fs.y - self.vessel_y
            along = dx * sin_w + dy * cos_w
            max_r = fs.radius * fs.elongation * 1.35
            if abs(along - fs.last_range) > max_r:
                continue

            perp = abs(dx * cos_w - dy * sin_w)
            if perp <= max_r:
                swim_rad = math.atan2(fs.vx, fs.vy)
                rel_angle = world_rad - swim_rad
                harm = 1.0 + sum(amp * math.sin(f * rel_angle + fs.morph_phase + ph) for f, amp, ph in fs.harmonics)
                eff_radius = fs.radius * harm * (1.0 + 0.08 * math.sin(fs.morph_phase))

                r_start = max(2.0, along - eff_radius * fs.elongation)
                r_end = min(self.max_range, along + eff_radius * fs.elongation)
                b_start = int((r_start / self.max_range) * (self.num_bins - 1))
                b_end = int((r_end / self.max_range) * (self.num_bins - 1))

                tilt_resp = self._compute_tilt_response(fs.last_range, fs.depth)
                for b in range(b_start, b_end + 1):
                    r_bin = ranges[b]
                    px = self.vessel_x + r_bin * sin_w - fs.x
                    py = self.vessel_y + r_bin * cos_w - fs.y

                    cos_s, sin_s = math.cos(-swim_rad), math.sin(-swim_rad)
                    ly = (px * sin_s + py * cos_s) / fs.elongation
                    lx = (px * cos_s - py * sin_s) * math.sqrt(fs.elongation)

                    norm_dist = math.hypot(lx, ly) / max(1.0, eff_radius)
                    if norm_dist <= 1.0:
                        core_profile = (1.0 - norm_dist ** 1.7)
                        fish_speckle = random.uniform(0.84, 1.18)
                        echo_val = fs.density * core_profile * tilt_resp * gain_mult * fish_speckle
                        ray[b] = max(ray[b], echo_val)

        # 6. Terapkan Clutter Filter & Simpan ke Grid Polar
        ray = np.clip(ray - clutter_thresh, 0.0, 1.0)
        self.echo_grid[disp_deg % self.num_angles, :] = ray

    def update_simulation(self):
        if not self.is_running:
            self.update()
            return

        self.sim_time += self.dt

        # 1. Update posisi kapal
        hdg_rad = math.radians(self.vessel_heading)
        self.vessel_x += self.vessel_speed * math.sin(hdg_rad) * self.dt
        self.vessel_y += self.vessel_speed * math.cos(hdg_rad) * self.dt

        # 2. Update dinamika trawl
        astern_world = (self.vessel_heading + 180.0) % 360.0
        diff_ang = (astern_world - self.trawl_bearing_world + 540.0) % 360.0 - 180.0
        self.trawl_bearing_world = (self.trawl_bearing_world + diff_ang * 0.65 * self.dt) % 360.0

        # 3. Update partikel Propeller Wake
        self._wake_accum += self.dt
        if self._wake_accum >= 0.14:
            self._wake_accum = 0.0
            stern_x = self.vessel_x - 14.0 * math.sin(hdg_rad)
            stern_y = self.vessel_y - 14.0 * math.cos(hdg_rad)
            self.wake_particles.append(WakeParticle(
                x=stern_x + random.uniform(-2.0, 2.0),
                y=stern_y + random.uniform(-2.0, 2.0),
                age=0.0,
                max_age=26.0,
                spread=random.uniform(3.0, 5.5)
            ))
        for wp in self.wake_particles:
            wp.age += self.dt
            wp.spread += 0.35 * self.dt
        self.wake_particles = [wp for wp in self.wake_particles if wp.age < wp.max_age]

        # 4. Update telemetri ikan
        for fs in self.schools:
            fs.x += fs.vx * self.dt
            fs.y += fs.vy * self.dt
            fs.morph_phase += self.dt * 0.85

            dx = fs.x - self.vessel_x
            dy = fs.y - self.vessel_y
            rng = math.hypot(dx, dy)
            fs.last_range = rng
            fs.last_bearing = (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0
            fs.is_visible = rng <= self.max_range
            fs.in_beam_slice = self._compute_tilt_response(rng, fs.depth) > 0.25

        # 5. Efek fosfor/afterglow memudar perlahan di seluruh layar
        self.echo_grid *= 0.984

        # 6. Sapu seluruh derajat yang dilewati beam pada frame ini
        prev_beam = self.beam_angle
        step_deg = self.scan_speed * self.dt
        self.beam_angle = (self.beam_angle + step_deg) % 360.0

        num_steps = max(1, int(math.ceil(step_deg)))
        for s in range(num_steps):
            deg = int((prev_beam + (s / num_steps) * step_deg)) % 360
            self._simulate_acoustic_ping(deg)

        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            clicked = self._find_school_at_pixel(event.position().x(), event.position().y())
            if clicked:
                self.selected_school = clicked
            else:
                self.spawn_school_at_screen(event.position().x(), event.position().y())
            self.update()

    def mouseMoveEvent(self, event):
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius_px = min(cx, cy) - 45.0
        if radius_px <= 0:
            return

        dx_px = event.position().x() - cx
        dy_px = cy - event.position().y()
        dist_px = math.hypot(dx_px, dy_px)
        scale = self.max_range / radius_px

        rel_deg = (math.degrees(math.atan2(dx_px, dy_px)) + 360.0) % 360.0
        true_deg = (rel_deg + self.vessel_heading) % 360.0 if self.head_up else rel_deg
        rng_m = min(self.max_range, dist_px * scale)

        self.mouse_range_bearing = (rng_m, true_deg)
        self.update()

    def _find_school_at_pixel(self, px: float, py: float) -> Optional[FishSchool]:
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius_px = min(cx, cy) - 45.0
        scale = self.max_range / radius_px

        for fs in self.schools:
            if not fs.is_visible:
                continue
            sx, sy = self._world_to_screen(fs.x, fs.y, cx, cy, scale)
            r_px = max(14.0, (fs.radius * fs.elongation) / scale)
            if math.hypot(px - sx, py - sy) <= r_px:
                return fs
        return None

    def _world_to_screen(self, wx: float, wy: float, cx: float, cy: float, scale: float):
        dx = wx - self.vessel_x
        dy = wy - self.vessel_y
        rng = math.hypot(dx, dy)
        true_rad = math.atan2(dx, dy)
        disp_rad = true_rad - (math.radians(self.vessel_heading) if self.head_up else 0.0)

        r_px = rng / scale
        sx = cx + r_px * math.sin(disp_rad)
        sy = cy - r_px * math.cos(disp_rad)
        return sx, sy

    def _render_acoustic_ppi_image(self) -> QImage:
        indices = np.clip((self.echo_grid[self.angle_map, self.bin_map] * 255.0).astype(np.uint8), 0, 255)
        rgba_img = self.lut_bgra[indices]
        rgba_img[~self.valid_mask, 3] = 0
        return QImage(rgba_img.data, self.tex_size, self.tex_size, self.tex_size * 4, QImage.Format_ARGB32).copy()

    def _draw_color_scale_bar(self, painter: QPainter):
        bar_w = 14
        bar_h = 180
        x0 = self.width() - 34
        y0 = 24

        painter.setFont(QFont("Consolas", 7, QFont.Bold))
        painter.setPen(QColor("#d9a79c"))
        painter.drawText(x0 - 12, y0 - 6, "dB SCALE")

        for i in range(bar_h):
            ratio = 1.0 - (i / bar_h)
            idx = int(ratio * 255)
            b, g, r, _ = self.lut_bgra[idx]
            painter.setPen(QColor(int(r), int(g), int(b)))
            painter.drawLine(x0, y0 + i, x0 + bar_w, y0 + i)

        painter.setPen(QPen(QColor("#5e2a24"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(x0, y0, bar_w, bar_h)

        painter.setPen(QColor("#e0b8b0"))
        painter.drawText(x0 - 28, y0 + 8, "-25")
        painter.drawText(x0 - 28, y0 + bar_h // 2, "-45")
        painter.drawText(x0 - 28, y0 + bar_h, "-65")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        painter.fillRect(self.rect(), QColor("#0d0807"))

        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius_px = min(cx, cy) - 45.0
        if radius_px <= 20:
            return
        scale = self.max_range / radius_px

        # 1. Render Raster Akustik PPI
        ppi_img = self._render_acoustic_ppi_image()
        target_rect = QPointF(cx - radius_px, cy - radius_px)
        painter.drawImage(
            target_rect.x(), target_rect.y(),
            ppi_img.scaled(int(radius_px * 2), int(radius_px * 2), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )

        painter.setPen(QPen(QColor("#6e2620"), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), radius_px, radius_px)

        # 2. Overlay Navigasi Trawl & Target Label
        painter.save()
        clip_path = QPainterPath()
        clip_path.addEllipse(QPointF(cx, cy), radius_px, radius_px)
        painter.setClipPath(clip_path)

        if self.trawl_deployed and self.show_trawl_overlay and self.warp_length <= self.max_range:
            trawl_rad = math.radians(self.trawl_bearing_world)
            mouth_wx = self.vessel_x + self.warp_length * math.sin(trawl_rad)
            mouth_wy = self.vessel_y + self.warp_length * math.cos(trawl_rad)
            perp_rad = trawl_rad + math.pi / 2.0
            half_sp = self.door_spread * 0.5

            p_port = QPointF(*self._world_to_screen(
                mouth_wx - half_sp * math.sin(perp_rad),
                mouth_wy - half_sp * math.cos(perp_rad), cx, cy, scale
            ))
            p_stbd = QPointF(*self._world_to_screen(
                mouth_wx + half_sp * math.sin(perp_rad),
                mouth_wy + half_sp * math.cos(perp_rad), cx, cy, scale
            ))
            p_center = QPointF(*self._world_to_screen(mouth_wx, mouth_wy, cx, cy, scale))

            painter.setPen(QPen(QColor(255, 190, 120, 95), 1.0, Qt.DashDotLine))
            painter.drawLine(QPointF(cx, cy), p_port)
            painter.drawLine(QPointF(cx, cy), p_stbd)
            painter.drawLine(QPointF(cx, cy), p_center)

            painter.setPen(QColor("#ffcc80"))
            painter.setFont(QFont("Consolas", 8, QFont.Bold))
            painter.drawText(QPointF(p_center.x() + 10, p_center.y() + 14), f"TRAWL ({self.trawl_depth:.0f}m)")

        for fs in self.schools:
            if not fs.is_visible:
                continue
            sx, sy = self._world_to_screen(fs.x, fs.y, cx, cy, scale)
            is_sel = (self.selected_school and self.selected_school.id == fs.id)
            if is_sel:
                r_sel = max(14.0, (fs.radius * fs.elongation) / scale)
                painter.setPen(QPen(QColor("#00f5d4"), 1.5, Qt.DashLine))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(QPointF(sx, sy), r_sel, r_sel)

            if fs.in_beam_slice or is_sel:
                painter.setPen(QColor("#ffe5d9") if fs.in_beam_slice else QColor("#9e7670"))
                painter.setFont(QFont("Consolas", 8, QFont.Bold))
                painter.drawText(QPointF(sx + 12, sy - 4), f"{fs.id} ({fs.depth:.0f}m)")

        # 3. Garis Sapuan Beam Aktif
        qt_angle = (90.0 - self.beam_angle) % 360.0
        sweep_grad = QConicalGradient(cx, cy, qt_angle)
        sweep_grad.setColorAt(0.0, QColor(255, 140, 90, 75))
        sweep_grad.setColorAt(0.08, QColor(255, 140, 90, 0))
        sweep_grad.setColorAt(1.0, QColor(255, 140, 90, 0))
        painter.setBrush(QBrush(sweep_grad))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(cx, cy), radius_px, radius_px)

        beam_rad = math.radians(self.beam_angle)
        bx = cx + radius_px * math.sin(beam_rad)
        by = cy - radius_px * math.cos(beam_rad)
        painter.setPen(QPen(QColor("#ff9e7d"), 1.5))
        painter.drawLine(QPointF(cx, cy), QPointF(bx, by))

        painter.restore()

        # 4. Cincin Jarak (Range Rings) + Kedalaman Beam
        rings = 4
        painter.setFont(QFont("Consolas", 8))
        tan_tilt = math.tan(math.radians(abs(self.tilt_angle)))
        for i in range(1, rings + 1):
            r = radius_px * (i / rings)
            ring_m = self.max_range * (i / rings)
            beam_d = ring_m * tan_tilt
            painter.setPen(QPen(QColor(180, 95, 80, 95), 1, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), r, r)

            painter.setPen(QColor("#e09f95"))
            painter.drawText(QPointF(cx + 4, cy - r + 12), f"{int(ring_m)}m (D:{beam_d:.0f}m)")

        # 5. Skala Derajat Azimuth
        for deg in range(0, 360, 10):
            disp_deg = (deg - self.vessel_heading + 360.0) % 360.0 if self.head_up else deg
            rad = math.radians(disp_deg)
            inner = radius_px - (8 if deg % 30 == 0 else 4)
            outer = radius_px
            x1, y1 = cx + inner * math.sin(rad), cy - inner * math.cos(rad)
            x2, y2 = cx + outer * math.sin(rad), cy - outer * math.cos(rad)

            painter.setPen(QPen(QColor("#b55d52") if deg % 30 == 0 else QColor("#5c2924"), 1))
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

            if deg % 30 == 0:
                tx = cx + (radius_px + 18) * math.sin(rad) - 12
                ty = cy - (radius_px + 18) * math.cos(rad) + 4
                lbl = "N" if deg == 0 else ("E" if deg == 90 else ("S" if deg == 180 else ("W" if deg == 270 else f"{deg:03d}")))
                painter.setPen(QColor("#ff595e") if deg == 0 else QColor("#d9a79c"))
                painter.drawText(QPointF(tx, ty), lbl)

        # 6. Garis Haluan & Simbol Kapal
        hdg_disp_rad = 0.0 if self.head_up else math.radians(self.vessel_heading)
        hx = cx + radius_px * math.sin(hdg_disp_rad)
        hy = cy - radius_px * math.cos(hdg_disp_rad)
        painter.setPen(QPen(QColor(255, 210, 130, 180), 1.5, Qt.DashLine))
        painter.drawLine(QPointF(cx, cy), QPointF(hx, hy))

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(0.0 if self.head_up else self.vessel_heading)
        ship_poly = QPolygonF([
            QPointF(0, -12),
            QPointF(6, 4),
            QPointF(4, 11),
            QPointF(-4, 11),
            QPointF(-6, 4),
        ])
        painter.setBrush(QColor("#fff3b0"))
        painter.setPen(QPen(QColor("#ff595e"), 1.5))
        painter.drawPolygon(ship_poly)
        painter.restore()

        # 7. HUD Overlay & Skala Warna dB
        self._draw_color_scale_bar(painter)

        painter.setPen(QColor("#f5cac3"))
        painter.setFont(QFont("Consolas", 9, QFont.Bold))
        mode_str = "HEAD-UP" if self.head_up else "NORTH-UP"
        painter.drawText(14, 22, f"MODE   : {mode_str}")
        painter.drawText(14, 38, f"HDG    : {self.vessel_heading:05.1f}°")
        painter.drawText(14, 54, f"RANGE  : {int(self.max_range)} m")
        painter.drawText(14, 70, f"TILT   : {self.tilt_angle:+.1f}°")
        painter.drawText(14, 86, f"BOTTOM : ~{self.sea_depth:.0f} m (Slope {self.seabed_slope_deg:.1f}°)")

        rng_m, brg_deg = self.mouse_range_bearing
        cursor_depth = rng_m * tan_tilt
        painter.setPen(QColor("#f28482"))
        painter.drawText(
            14, self.height() - 14,
            f"CURSOR -> BRG: {brg_deg:05.1f}° | RNG: {rng_m:05.1f}m | BEAM DEPTH: {cursor_depth:.1f}m"
        )


class OmniSonarWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Omni-Directional Scanning Sonar Simulator — Sloping Seabed & Continuous Backscatter")
        self.resize(1180, 795)
        self._apply_night_bridge_theme()

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(12)

        self.sonar_widget = SonarDisplayWidget()
        main_layout.addWidget(self.sonar_widget, stretch=3)

        side_panel = QFrame()
        side_panel.setFixedWidth(385)
        side_panel.setObjectName("SidePanel")
        side_layout = QVBoxLayout(side_panel)
        side_layout.setSpacing(7)

        # Group 1: Kontrol Sonar, Tilt & Seabed
        grp_sonar = QGroupBox("KONTROL SONAR, TILT & BATIMETRI")
        lay_sonar = QVBoxLayout(grp_sonar)

        row_rng = QHBoxLayout()
        row_rng.addWidget(QLabel("Jangkauan (Range):"))
        self.combo_range = QComboBox()
        self.combo_range.addItems(["250 m", "500 m", "1000 m", "1500 m"])
        self.combo_range.setCurrentIndex(1)
        self.combo_range.currentIndexChanged.connect(self._on_range_changed)
        row_rng.addWidget(self.combo_range)
        lay_sonar.addLayout(row_rng)

        row_mode = QHBoxLayout()
        row_mode.addWidget(QLabel("Orientasi PPI:"))
        self.combo_mode = QComboBox()
        self.combo_mode.addItems(["Head-Up (Haluan Atas)", "North-Up (Utara Atas)"])
        self.combo_mode.currentIndexChanged.connect(self._on_mode_changed)
        row_mode.addWidget(self.combo_mode)
        lay_sonar.addLayout(row_mode)

        self.lbl_tilt = QLabel("Tilt Angle Transduser: -11.0°")
        self.lbl_tilt.setStyleSheet("color: #ffb703; font-weight: bold;")
        lay_sonar.addWidget(self.lbl_tilt)
        self.slider_tilt = QSlider(Qt.Horizontal)
        self.slider_tilt.setRange(-30, 0)
        self.slider_tilt.setValue(-11)
        self.slider_tilt.valueChanged.connect(self._on_tilt_changed)
        lay_sonar.addWidget(self.slider_tilt)

        self.lbl_seadepth = QLabel("Kedalaman Dasar Laut (Seabed): 85 m")
        lay_sonar.addWidget(self.lbl_seadepth)
        self.slider_seadepth = QSlider(Qt.Horizontal)
        self.slider_seadepth.setRange(35, 220)
        self.slider_seadepth.setValue(85)
        self.slider_seadepth.valueChanged.connect(self._on_seadepth_changed)
        lay_sonar.addWidget(self.slider_seadepth)

        self.lbl_slope = QLabel("Kemiringan Dasar Laut (Slope): 5.5°")
        lay_sonar.addWidget(self.lbl_slope)
        self.slider_slope = QSlider(Qt.Horizontal)
        self.slider_slope.setRange(0, 120)  # 0.0 - 12.0 deg
        self.slider_slope.setValue(55)
        self.slider_slope.valueChanged.connect(self._on_slope_changed)
        lay_sonar.addWidget(self.slider_slope)

        self.lbl_gain = QLabel("Receiver Gain: 82%")
        lay_sonar.addWidget(self.lbl_gain)
        self.slider_gain = QSlider(Qt.Horizontal)
        self.slider_gain.setRange(20, 100)
        self.slider_gain.setValue(82)
        self.slider_gain.valueChanged.connect(self._on_gain_changed)
        lay_sonar.addWidget(self.slider_gain)

        self.lbl_clutter = QLabel("Clutter / Reverberation Filter: 32%")
        lay_sonar.addWidget(self.lbl_clutter)
        self.slider_clutter = QSlider(Qt.Horizontal)
        self.slider_clutter.setRange(0, 85)
        self.slider_clutter.setValue(32)
        self.slider_clutter.valueChanged.connect(self._on_clutter_changed)
        lay_sonar.addWidget(self.slider_clutter)

        self.lbl_hdg = QLabel("Haluan Kapal (Heading): 035°")
        lay_sonar.addWidget(self.lbl_hdg)
        self.slider_hdg = QSlider(Qt.Horizontal)
        self.slider_hdg.setRange(0, 359)
        self.slider_hdg.setValue(35)
        self.slider_hdg.valueChanged.connect(self._on_hdg_changed)
        lay_sonar.addWidget(self.slider_hdg)

        row_btn = QHBoxLayout()
        self.btn_toggle = QPushButton("PAUSE SCAN")
        self.btn_toggle.clicked.connect(self._on_toggle_scan)
        self.btn_reset = QPushButton("RESET TARGET")
        self.btn_reset.clicked.connect(self._on_reset_targets)
        row_btn.addWidget(self.btn_toggle)
        row_btn.addWidget(self.btn_reset)
        lay_sonar.addLayout(row_btn)

        side_layout.addWidget(grp_sonar)

        # Group 2: Parameter Trawl Gear
        grp_trawl = QGroupBox("PARAMETER JARING TRAWL (BURITAN)")
        lay_trawl = QVBoxLayout(grp_trawl)

        row_chk = QHBoxLayout()
        self.chk_trawl = QCheckBox("Trawl Deployed")
        self.chk_trawl.setChecked(True)
        self.chk_trawl.toggled.connect(self._on_trawl_toggled)
        self.chk_overlay = QCheckBox("Trawl Vector Overlay")
        self.chk_overlay.setChecked(True)
        self.chk_overlay.toggled.connect(self._on_overlay_toggled)
        row_chk.addWidget(self.chk_trawl)
        row_chk.addWidget(self.chk_overlay)
        lay_trawl.addLayout(row_chk)

        self.lbl_warp = QLabel("Jarak Trawl (Warp Horz): 210 m")
        lay_trawl.addWidget(self.lbl_warp)
        self.slider_warp = QSlider(Qt.Horizontal)
        self.slider_warp.setRange(80, 450)
        self.slider_warp.setValue(210)
        self.slider_warp.valueChanged.connect(self._on_warp_changed)
        lay_trawl.addWidget(self.slider_warp)

        self.lbl_tdepth = QLabel("Kedalaman Mulut Jaring: 40 m")
        lay_trawl.addWidget(self.lbl_tdepth)
        self.slider_tdepth = QSlider(Qt.Horizontal)
        self.slider_tdepth.setRange(10, 120)
        self.slider_tdepth.setValue(40)
        self.slider_tdepth.valueChanged.connect(self._on_tdepth_changed)
        lay_trawl.addWidget(self.slider_tdepth)

        side_layout.addWidget(grp_trawl)

        # Group 3: Detail Target Terpilih
        grp_sel = QGroupBox("TARGET KELOMPOK IKAN TERPILIH")
        lay_sel = QVBoxLayout(grp_sel)
        self.lbl_selected_info = QLabel("Klik target ikan di layar sonar untuk detail.")
        self.lbl_selected_info.setWordWrap(True)
        self.lbl_selected_info.setStyleSheet("color: #ffccd5; font-family: Consolas;")
        lay_sel.addWidget(self.lbl_selected_info)
        side_layout.addWidget(grp_sel)

        # Group 4: Tabel Posisi Kelompok Ikan
        grp_table = QGroupBox("DAFTAR POSISI KELOMPOK IKAN (LIVE)")
        lay_table = QVBoxLayout(grp_table)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ID", "BRG (°)", "RNG (m)", "DEPTH", "BEAM"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.cellClicked.connect(self._on_table_clicked)
        lay_table.addWidget(self.table)
        side_layout.addWidget(grp_table, stretch=1)

        main_layout.addWidget(side_panel)

        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self._refresh_telemetry)
        self.ui_timer.start(250)

    def _apply_night_bridge_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #120b0a;
                color: #f2dcd8;
                font-family: "Segoe UI", sans-serif;
                font-size: 12px;
            }
            #SidePanel {
                background-color: #1a100e;
                border: 1px solid #4a231e;
                border-radius: 6px;
            }
            QGroupBox {
                border: 1px solid #4a231e;
                border-radius: 5px;
                margin-top: 8px;
                padding-top: 10px;
                font-weight: bold;
                color: #f28482;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
            QComboBox, QPushButton {
                background-color: #2b1815;
                border: 1px solid #632f28;
                border-radius: 4px;
                padding: 4px 8px;
                color: #ffe5e0;
            }
            QPushButton:hover {
                background-color: #3d211d;
                border-color: #ff758f;
            }
            QTableWidget {
                background-color: #140b0a;
                gridline-color: #3b1c18;
                border: 1px solid #4a231e;
                font-family: Consolas;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #261412;
                color: #f5cac3;
                border: 1px solid #4a231e;
                padding: 4px;
                font-weight: bold;
            }
        """)

    def _on_range_changed(self, idx: int):
        self.sonar_widget.max_range = [250.0, 500.0, 1000.0, 1500.0][idx]
        self.sonar_widget.echo_grid.fill(0.0)

    def _on_mode_changed(self, idx: int):
        self.sonar_widget.head_up = (idx == 0)
        self.sonar_widget.echo_grid.fill(0.0)

    def _on_tilt_changed(self, val: int):
        self.sonar_widget.tilt_angle = float(val)
        self.lbl_tilt.setText(f"Tilt Angle Transduser: {val:+d}.0°")

    def _on_seadepth_changed(self, val: int):
        self.sonar_widget.sea_depth = float(val)
        self.lbl_seadepth.setText(f"Kedalaman Dasar Laut (Seabed): {val} m")

    def _on_slope_changed(self, val: int):
        deg = val / 10.0
        self.sonar_widget.seabed_slope_deg = deg
        self.lbl_slope.setText(f"Kemiringan Dasar Laut (Slope): {deg:.1f}°")

    def _on_gain_changed(self, val: int):
        self.sonar_widget.gain = val
        self.lbl_gain.setText(f"Receiver Gain: {val}%")

    def _on_clutter_changed(self, val: int):
        self.sonar_widget.clutter_filter = val
        self.lbl_clutter.setText(f"Clutter / Reverberation Filter: {val}%")

    def _on_hdg_changed(self, val: int):
        self.sonar_widget.vessel_heading = float(val)
        self.lbl_hdg.setText(f"Haluan Kapal (Heading): {val:03d}°")

    def _on_trawl_toggled(self, checked: bool):
        self.sonar_widget.trawl_deployed = checked

    def _on_overlay_toggled(self, checked: bool):
        self.sonar_widget.show_trawl_overlay = checked

    def _on_warp_changed(self, val: int):
        self.sonar_widget.warp_length = float(val)
        self.lbl_warp.setText(f"Jarak Trawl (Warp Horz): {val} m")

    def _on_tdepth_changed(self, val: int):
        self.sonar_widget.trawl_depth = float(val)
        self.lbl_tdepth.setText(f"Kedalaman Mulut Jaring: {val} m")

    def _on_toggle_scan(self):
        self.sonar_widget.is_running = not self.sonar_widget.is_running
        self.btn_toggle.setText("PAUSE SCAN" if self.sonar_widget.is_running else "RESUME SCAN")

    def _on_reset_targets(self):
        self.sonar_widget._init_default_schools()
        self.sonar_widget.selected_school = None

    def _on_table_clicked(self, row: int, _col: int):
        if 0 <= row < len(self.sonar_widget.schools):
            self.sonar_widget.selected_school = self.sonar_widget.schools[row]

    def _refresh_telemetry(self):
        schools = self.sonar_widget.schools
        self.table.setRowCount(len(schools))

        for row, fs in enumerate(schools):
            if fs.is_visible and fs.in_beam_slice:
                status_color = QColor("#ffb703")
                beam_str = "HIT"
            elif fs.is_visible:
                status_color = QColor("#c97b74")
                beam_str = "MISS"
            else:
                status_color = QColor("#73534f")
                beam_str = "OUT"

            items = [
                QTableWidgetItem(fs.id),
                QTableWidgetItem(f"{fs.last_bearing:05.1f}°"),
                QTableWidgetItem(f"{fs.last_range:05.1f}"),
                QTableWidgetItem(f"{fs.depth:.0f}m"),
                QTableWidgetItem(beam_str),
            ]
            for col, item in enumerate(items):
                item.setForeground(status_color)
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, item)

        sel = self.sonar_widget.selected_school
        if sel:
            spd_kt = math.hypot(sel.vx, sel.vy) * 1.94384
            course = (math.degrees(math.atan2(sel.vx, sel.vy)) + 360.0) % 360.0
            opt_tilt = -math.degrees(math.atan2(sel.depth, max(1.0, sel.last_range)))
            est_biomass = (math.pi * (sel.radius ** 2) * 12.0) * sel.density * 0.45 / 1000.0
            self.lbl_selected_info.setText(
                f"ID Target   : {sel.id} ({'TERDETEKSI BEAM' if sel.in_beam_slice else f'ATUR TILT ~{opt_tilt:.1f}°'})\n"
                f"Posisi Rel  : Bearing {sel.last_bearing:05.1f}° | Jarak {sel.last_range:05.1f} m\n"
                f"Kedalaman   : {sel.depth:.1f} m | Ideal Tilt: {opt_tilt:+.1f}°\n"
                f"Gerak Ikan  : Haluan {course:05.1f}° | Kecepatan {spd_kt:.1f} kt\n"
                f"Estimasi    : Kepadatan {int(sel.density * 100)}% (~{est_biomass:.1f} Ton)"
            )


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = OmniSonarWindow()
    window.show()
    sys.exit(app.exec())