# -*- coding: utf-8 -*-
"""
飞机几何构建 -> 可 3D 打印的 STL 零件
======================================
根据设计结果 (design dict) 生成全套可打印零件:
  · 机翼分段 (左右各若干段, 按打印平台尺寸自动切分)
  · 副翼 / 升降舵 / 方向舵 (独立零件, 留有铰链间隙)
  · 机身分段
  · 平尾 / 垂尾
  · 电机座 (带轴孔)
  · 螺旋桨 (可打印)
  · 起落架滑橇 (可选)
  · 整机装配预览模型

结构形式:
  shell —— 空心壳体 (外表面 + 内腔, 内腔法向朝内), 质量轻, 推荐
  solid —— 实心 (由切片软件按填充率处理)

全部几何由放样构造并做顶点焊接, 水密, 可直接切片。
"""

import math
import os

from .mesh import Mesh, cylinder, tube, box, plate_with_holes
from ..airfoil import airfoil_coords, airfoil_loop, truncate_loop


# ============================================================ 工具
def _section_points(spec, chord, x_le, y, z, incidence_deg=0.0, n=22,
                    x0=0.0, x1=1.0, axis='y'):
    """
    生成翼型截面三维点环 (飞机坐标系)。
    axis='y' : 展向沿 Y (机翼/平尾)  -> 点为 (X, Y, Z)
    axis='z' : 展向沿 Z (垂尾)      -> 点为 (X, Y, Z), 翼型在 XY 平面展开
    """
    upper, lower = airfoil_coords(
        spec['thickness'], spec['camber'], spec['camber_pos'],
        spec.get('le_factor', 1.0), spec.get('reflex', 0.0), n)

    if x0 <= 1e-9 and x1 >= 1 - 1e-9:
        loop2d = airfoil_loop(upper, lower)
    else:
        loop2d, _, _ = truncate_loop(upper, lower, x0, x1)

    th = math.radians(incidence_deg)
    c, s = math.cos(th), math.sin(th)
    pts = []
    for (xc, zc) in loop2d:
        X = xc * c + zc * s
        Z = -xc * s + zc * c
        if axis == 'y':
            pts.append((x_le + X * chord, y, z + Z * chord))
        else:
            pts.append((x_le + X * chord, Z * chord, y))
    return pts


def _inner_spec(spec, chord, wall):
    """内腔: 弦长与厚度各收缩一个壁厚"""
    c_in = chord - 2.0 * wall
    if c_in <= 4.0 * wall:
        return None, 0.0
    tc_in = spec['thickness'] - 2.0 * wall / chord
    if tc_in <= 0.015:
        return None, 0.0
    inner = dict(spec)
    inner['thickness'] = tc_in
    return inner, c_in


def _lerp(a, b, t):
    return a + (b - a) * t


def _chord_at(y, half_span, c_root, c_tip):
    t = abs(y) / half_span if half_span > 0 else 0.0
    return _lerp(c_root, c_tip, min(1.0, max(0.0, t)))


def _max_segment(c_max, tan_sw, tan_di, bed, axis='y', thick=0.0):
    """按打印平台三向尺寸计算一段的最大展向长度"""
    lim = bed[1] - 6.0 if axis == 'y' else bed[2] - 6.0
    if tan_sw > 1e-6:
        lim = min(lim, (bed[0] - 8.0 - c_max) / tan_sw)
    if tan_di > 1e-6:
        lim = min(lim, (bed[2] - 8.0 - thick) / tan_di)
    return max(lim, 40.0)


def _chord_slabs(x0, x1, chord, limit):
    """把弦向区间 [x0, x1] 按最大允许弦长切成若干段"""
    span = (x1 - x0) * chord
    if span <= limit or limit <= 0:
        return [(x0, x1)]
    n = int(math.ceil(span / limit))
    return [(x0 + (x1 - x0) * i / n, x0 + (x1 - x0) * (i + 1) / n)
            for i in range(n)]


def _slab_suffix(i, n):
    return '' if n == 1 else chr(ord('a') + i)


def _cut_points(lo, hi, max_len, extra=()):
    cuts = {round(lo, 4), round(hi, 4)}
    for e in extra:
        if lo < e < hi:
            cuts.add(round(e, 4))
    span = hi - lo
    n = int(math.ceil(span / max_len))
    for i in range(1, n):
        cuts.add(round(lo + span * i / n, 4))
    cuts = sorted(cuts)
    clean = [cuts[0]]
    for v in cuts[1:]:
        if v - clean[-1] > 6.0:
            clean.append(v)
    if clean[-1] < hi - 1e-6:
        clean[-1] = hi
    return clean


def _add_hollow(m, outer_a, outer_b, inner_a, inner_b):
    """外表面 + 内腔 (内腔法向朝内)"""
    m.loft(outer_a, outer_b, True, True)
    if inner_a and inner_b:
        cav = Mesh('cavity')
        cav.loft(inner_a, inner_b, True, True)
        cav.flip()
        m.merge(cav)
    return m


# ============================================================ 通用翼面
def build_surface(prefix, spec, half_span, c_root, c_tip, x_le, z_le,
                  sweep_deg, dihedral_deg, incidence_deg, bed,
                  hinge_x=None, gap=0.6, zones=(), hollow=False, wall=1.2,
                  axis='y', n=22, mirror=False):
    """
    生成一个翼面 (机翼/平尾/垂尾) 的分段零件。

    切分规则 (保证每个零件都能放进打印平台):
      1) 展向: 按平台展向尺寸与后掠/上反造成的 X/Z 向占用切分
      2) 弦向: 根弦超过平台 X 向尺寸时, 再沿弦向切成若干块 (a/b/c...)
      3) 舵面区: 主翼盒与舵面分开, 舵面留铰链间隙

    zones: [(y_in, y_out, kind)]  kind='control' 表示该展向区间带舵面
    返回 dict {part_name: Mesh}
    """
    tan_sw = math.tan(math.radians(sweep_deg))
    tan_di = math.tan(math.radians(dihedral_deg))
    c_max = max(c_root, c_tip)
    thick_max = spec['thickness'] * c_max * 1.10
    bed_x = bed[0] - 8.0
    # 弦向分块数: 每块弦长不超过平台 X 向尺寸 (预留后掠占用的余量)
    sweep_allow = 0.0
    n_c = max(1, int(math.ceil(c_max / max(bed_x - sweep_allow, 40.0))))
    slab_chord = c_max / n_c
    max_len = _max_segment(slab_chord, abs(tan_sw), abs(tan_di), bed, axis, thick_max)

    def section(y, x0=0.0, x1=1.0):
        chord = _chord_at(y, half_span, c_root, c_tip)
        if axis == 'y':
            xl = x_le + abs(y) * tan_sw
            zz = z_le + abs(y) * tan_di
        else:
            xl = x_le + y * tan_sw
            zz = z_le
        return _section_points(spec, chord, xl, y, zz, incidence_deg, n, x0, x1, axis)

    def inner_section(y, x0=0.0, x1=1.0):
        """与外表面 [x0,x1] 对应的内腔截面 (内腔再向内缩一个壁厚)"""
        if not hollow:
            return None
        chord = _chord_at(y, half_span, c_root, c_tip)
        ins, c_in = _inner_spec(spec, chord, wall)
        if ins is None:
            return None
        a = max(0.0, min(1.0, (x0 * chord - wall) / c_in))
        b = max(0.0, min(1.0, (x1 * chord - wall) / c_in))
        if b - a < 0.08:
            return None
        if axis == 'y':
            xl = x_le + abs(y) * tan_sw + wall
            zz = z_le + abs(y) * tan_di
        else:
            xl = x_le + y * tan_sw + wall
            zz = z_le
        return _section_points(ins, c_in, xl, y, zz, incidence_deg, n, a, b, axis)

    extra = []
    for (a, b, k) in zones:
        extra += [a, b]
    cuts = _cut_points(0.0, half_span, max_len, extra)

    parts = {}
    seg = 1
    for i in range(len(cuts) - 1):
        ya, yb = cuts[i], cuts[i + 1]
        mid = 0.5 * (ya + yb)
        chord_mid = _chord_at(mid, half_span, c_root, c_tip)
        kind = None
        for (a, b, k) in zones:
            if a - 1e-6 <= mid <= b + 1e-6:
                kind = k
                break

        if kind == 'control' and hinge_x is not None:
            ranges = [(0.0, hinge_x, 'main'),
                      (hinge_x + gap / max(chord_mid, 1.0), 1.0, 'ctrl')]
        else:
            ranges = [(0.0, 1.0, 'main')]

        for (x0, x1, tag) in ranges:
            slabs = _chord_slabs(x0, x1, chord_mid, bed_x)
            for si, (sa, sb) in enumerate(slabs):
                if tag == 'ctrl':
                    nm = '%s_ctrl_%d%s' % (prefix, i, _slab_suffix(si, len(slabs)))
                else:
                    nm = '%s_%d%s' % (prefix, seg, _slab_suffix(si, len(slabs)))
                m = Mesh(nm)
                _add_hollow(m, section(ya, sa, sb), section(yb, sa, sb),
                            inner_section(ya, sa, sb), inner_section(yb, sa, sb))
                parts[nm] = m
            if tag == 'main':
                seg += 1

    if mirror:
        for k in list(parts.keys()):
            lm = parts[k].copy()
            lm.mirror_y()
            lm.name = k.replace('_R', '_L')
            parts[lm.name] = lm
    return parts


# ============================================================ 机翼
def build_wing_parts(design, wing_g, bed, hinge_x=0.72, gap=0.6,
                     aileron_span_ratio=0.40, aileron_outer_ratio=0.94,
                     hollow=True, wall=1.2):
    half_span = wing_g['span'] / 2.0
    ail_in = half_span * (1.0 - aileron_span_ratio - (1 - aileron_outer_ratio))
    ail_in = max(ail_in, half_span * 0.10)
    ail_out = half_span * aileron_outer_ratio

    return build_surface(
        prefix='wing_R', spec=wing_g['airfoil'],
        half_span=half_span, c_root=wing_g['root_chord'],
        c_tip=wing_g['tip_chord'], x_le=wing_g['x_root_le'],
        z_le=wing_g['z_root'], sweep_deg=wing_g['sweep_deg'],
        dihedral_deg=wing_g['dihedral_deg'],
        incidence_deg=wing_g.get('incidence_deg', 2.0),
        bed=bed, hinge_x=hinge_x, gap=gap,
        zones=[(ail_in, ail_out, 'control')],
        hollow=hollow, wall=wall, axis='y', n=22, mirror=True)


# ============================================================ 尾翼
def build_tail_parts(design, tail_g, bed, hinge_x=0.65, gap=0.6,
                     hollow=True, wall=1.2):
    parts = {}
    if tail_g['span_h'] > 1.0:
        half = tail_g['span_h'] / 2.0
        parts.update(build_surface(
            prefix='htail_R', spec=tail_g['airfoil_h'],
            half_span=half, c_root=tail_g['chord_h'],
            c_tip=tail_g['chord_h'], x_le=tail_g['x_le_h'],
            z_le=tail_g.get('z_h', 0.0), sweep_deg=0.0, dihedral_deg=0.0,
            incidence_deg=0.0, bed=bed, hinge_x=hinge_x, gap=gap,
            zones=[(half * 0.05, half, 'control')],
            hollow=hollow, wall=wall, axis='y', n=16, mirror=True))
    if tail_g['span_v'] > 1.0:
        parts.update(build_surface(
            prefix='vtail', spec=tail_g['airfoil_v'],
            half_span=tail_g['span_v'], c_root=tail_g['chord_v'],
            c_tip=tail_g['chord_v'], x_le=tail_g['x_le_v'],
            z_le=0.0, sweep_deg=tail_g.get('sweep_v', 12.0), dihedral_deg=0.0,
            incidence_deg=0.0, bed=bed, hinge_x=hinge_x, gap=gap,
            zones=[(tail_g['span_v'] * 0.06, tail_g['span_v'], 'control')],
            hollow=hollow, wall=wall, axis='z', n=16, mirror=False))
    return parts


# ============================================================ 机身
def build_fuselage_parts(design, fus_g, bed, segments=28, hollow=True, wall=1.2):
    L = fus_g['length']
    D = fus_g['diameter']
    nose = fus_g['nose_len']
    tail = fus_g['tail_len']
    r = D / 2.0
    aspect = 1.10

    prof = [
        (0.0, 0.45), (nose * 0.15, 0.72), (nose * 0.45, 0.93),
        (nose * 0.80, 1.00), (nose, 1.00), (L - tail, 1.00),
        (L - tail * 0.55, 0.88), (L - tail * 0.25, 0.62), (L, 0.34),
    ]

    def ring(x, k, shrink=0.0):
        rr = max(r * k - shrink, 1.0)
        pts = []
        for i in range(segments):
            a = 2 * math.pi * i / segments
            pts.append((x, rr * math.cos(a), rr * aspect * math.sin(a)))
        return pts

    cuts = _cut_points(0.0, L, bed[0] - 6.0)
    parts = {}
    idx = 1
    for i in range(len(cuts) - 1):
        xa, xb = cuts[i], cuts[i + 1]
        xs = [p for p in prof if xa - 1e-6 <= p[0] <= xb + 1e-6]
        if not xs or xs[0][0] > xa + 1e-6:
            xs = [(xa, _interp_prof(prof, xa))] + xs
        if xs[-1][0] < xb - 1e-6:
            xs = xs + [(xb, _interp_prof(prof, xb))]
        m = Mesh('fuselage_%d' % idx)
        outer = [ring(x, k) for (x, k) in xs]
        m.loft_sections(outer, True, True)
        if hollow:
            # 内腔: 两端各缩进一个壁厚, 半径减壁厚
            xin_a, xin_b = xa + wall, xb - wall
            if xin_b - xin_a > 20.0:
                xi = [(x, k) for (x, k) in xs if xin_a <= x <= xin_b]
                if not xi or xi[0][0] > xin_a + 1e-6:
                    xi = [(xin_a, _interp_prof(prof, xin_a))] + xi
                if xi[-1][0] < xin_b - 1e-6:
                    xi = xi + [(xin_b, _interp_prof(prof, xin_b))]
                cav = Mesh('cavity')
                cav.loft_sections([ring(x, k, wall) for (x, k) in xi], True, True)
                cav.flip()
                m.merge(cav)
        parts['fuselage_%d' % idx] = m
        idx += 1
    return parts


def _interp_prof(prof, x):
    if x <= prof[0][0]:
        return prof[0][1]
    for i in range(len(prof) - 1):
        x0, k0 = prof[i]
        x1, k1 = prof[i + 1]
        if x0 <= x <= x1:
            t = (x - x0) / (x1 - x0) if x1 > x0 else 0.0
            return k0 + (k1 - k0) * t
    return prof[-1][1]


# ============================================================ 电机座
def build_motor_mount(design, fus_g):
    D = fus_g['diameter']
    prop = design['geometry_mm']['prop']
    plate_d = min(D * 0.95, max(40.0, D * 0.85))
    thick = max(3.0, min(8.0, D * 0.10))
    shaft_r = max(2.0, prop['hub'] * 0.5)
    m = plate_with_holes(plate_d, plate_d, thick,
                         holes=[(0, 0, shaft_r)], segments=28)
    m.name = 'motor_mount'
    return m, {'plate_d': plate_d, 'thick': thick, 'shaft_r': shaft_r,
               'bolt_circle': plate_d * 0.42, 'bolt_r': 2.0}


# ============================================================ 螺旋桨
def build_propeller(prop_g, n_blades=2, n_stations=14):
    """
    可打印螺旋桨。叶片几何由标准几何螺距定义:
        弦长  c(r/R) = 0.09·D·4·(r/R)·(1-r/R)^0.7
        厚度  t(r)   = 0.11·c(r)·(1-0.5·r/R)
        安装角 β(r)  = atan(P/(2πr))
    """
    D = prop_g['diameter']
    R = D / 2.0
    P = prop_g.get('pitch', D * 0.5)
    hub_r = max(prop_g.get('hub', 8.0) / 2.0, D * 0.045)
    hub_len = max(prop_g.get('hub', 8.0) * 1.4, D * 0.12)

    m = Mesh('propeller')
    m.merge(cylinder(hub_r, hub_len, 24, axis='x', center=(0, 0, -hub_len / 2)))

    for b in range(n_blades):
        ang0 = 360.0 * b / n_blades
        blade = Mesh('blade')
        sections = []
        for i in range(n_stations):
            rr = _lerp(hub_r * 0.9, R, i / (n_stations - 1))
            u = rr / R
            chord = 0.09 * D * 4.0 * u * (1.0 - u) ** 0.7 + 0.015 * D * (1 - u)
            chord = max(chord, 0.02 * D * (1 - 0.8 * u))
            thick = 0.11 * chord * (1.0 - 0.5 * u) + 0.002 * D
            beta = math.degrees(math.atan2(P, 2 * math.pi * max(rr, 1.0)))

            loop = []
            npts = 12
            cb, sb = math.cos(math.radians(beta)), math.sin(math.radians(beta))
            for k in range(npts):
                a = 2 * math.pi * k / npts
                cx = 0.5 * (1 - math.cos(a))
                cz = 0.5 * math.sin(a) * thick / chord
                lx = (cx - 0.40) * chord
                lz = cz * chord
                loop.append((lx * cb - lz * sb, rr, lx * sb + lz * cb))
            sections.append(loop)
        blade.loft_sections(sections, True, True)
        blade.rotate_x(ang0)
        m.merge(blade)
    m.name = 'propeller'
    return m


# ============================================================ 起落架
def build_landing_skid(design, fus_g, cls, bed, gear_h=None):
    """
    滑橇式起落架。支柱与滑橇分开成独立零件, 滑橇按打印平台长度分段,
    各段之间留 0.6 mm 装配间隙 (避免共面重合面破坏水密性)。
    """
    L = fus_g['length']
    D = fus_g['diameter']
    if gear_h is None or gear_h <= 0:
        gear_h = {'small': 100.0, 'medium': 180.0, 'large': 300.0}[cls]
    track = D * 1.6
    skid_len = L * 0.45
    x_mid = L * 0.28
    cuts = _cut_points(0.0, skid_len, bed[0] - 8.0)
    parts = {}
    for side, sgn in (('R', 1.0), ('L', -1.0)):
        # 支柱 + 斜撑
        m = Mesh('gear_strut_%s' % side)
        m.merge(box(14.0, 8.0, gear_h,
                    center=(x_mid, sgn * track / 2 * 0.55, -gear_h / 2)))
        brace = box(10.0, 6.0, gear_h * 1.20)
        brace.rotate_y(18)
        brace.translate(x_mid - L * 0.06, sgn * track / 2 * 0.8, -gear_h * 0.5)
        m.merge(brace)
        parts['gear_strut_%s' % side] = m
        # 滑橇分段
        for i in range(len(cuts) - 1):
            xa, xb = cuts[i], cuts[i + 1]
            ln = (xb - xa) - 0.6
            if ln < 10.0:
                continue
            seg = box(ln, 10.0, 22.0,
                      center=(x_mid - skid_len / 2 + (xa + xb) / 2,
                              sgn * track / 2, -gear_h - 5.0))
            nm = 'skid_%s_%d' % (side, i + 1)
            seg.name = nm
            parts[nm] = seg
    return parts


# ============================================================ 打印估算
# 体积流量: 0.6 mm 喷嘴 / 0.25 mm 层高 / 150 mm/s ≈ 20 mm³/s
PRINT_FLOW_MM3_S = 20.0


def print_estimate(mesh, material, wall_mm, infill, hollow=False):
    """估算打印耗材与时间"""
    vol_mm3 = mesh.volume()
    area_mm2 = mesh.surface_area()
    if hollow:
        # 网格已是空心壳体, 体积即为实体体积
        mat_mm3 = vol_mm3
    else:
        shell = min(area_mm2 * wall_mm, vol_mm3)
        core = max(0.0, vol_mm3 - shell)
        mat_mm3 = shell + core * infill
    mat_cm3 = mat_mm3 / 1000.0
    mass_g = mat_cm3 * material['density'] / 1000.0
    time_h = mat_mm3 / (PRINT_FLOW_MM3_S * 3600.0)
    return {
        'volume_cm3': vol_mm3 / 1000.0,
        'material_cm3': mat_cm3,
        'mass_g': mass_g,
        'time_h': time_h,
        'size_mm': mesh.size(),
    }


# ============================================================ 总装
def generate_all_parts(design, out_dir=None, include_prop=True,
                       include_gear=None):
    """
    生成全套零件。
    返回 dict: parts / info / summary / files
    """
    g = design['geometry_mm']
    bed = tuple(g.get('bed_mm') or (220, 220, 250))
    material = design['materials']['material']
    frame_material = design['materials'].get('frame_material') or material
    wall = design['materials']['wall_mm']
    infill = design['materials']['infill']
    mode = design['materials'].get('structure_mode', 'shell')
    hollow = (mode == 'shell')
    cls = design['cls']
    req = design['requirements']

    wing_g = g['wing']
    tail_g = {
        'span_h': g['htail']['span'], 'chord_h': g['htail']['chord'],
        'x_le_h': g['htail']['x_le'], 'z_h': g['htail'].get('z', 0.0),
        'airfoil_h': g['htail']['airfoil'],
        'span_v': g['vtail']['span'], 'chord_v': g['vtail']['chord'],
        'x_le_v': g['vtail']['x_le'], 'airfoil_v': g['vtail']['airfoil'],
    }
    fus_g = g['fuselage']

    parts = {}
    parts.update(build_wing_parts(design, wing_g, bed, hollow=hollow, wall=wall))
    parts.update(build_tail_parts(design, tail_g, bed, hollow=hollow, wall=wall))
    parts.update(build_fuselage_parts(design, fus_g, bed, hollow=hollow, wall=wall))

    mount, mount_info = build_motor_mount(design, fus_g)
    parts['motor_mount'] = mount

    notes = []
    preview_only = {}
    if include_prop:
        prop_g = dict(g['prop'])
        prop_g['pitch'] = design['propulsion']['prop']['pitch_in'] * 25.4
        pr = build_propeller(prop_g, prop_g.get('blades', 2))
        sx = pr.size()[0]
        if g['prop']['position'] == 'tractor':
            pr.translate(-sx * 0.35, 0, 0)
        else:
            pr.translate(fus_g['length'] + sx * 0.35, 0, 0)
        ps = pr.size()
        if max(ps) <= max(bed):
            parts['propeller'] = pr
        else:
            preview_only['propeller'] = pr
            notes.append('螺旋桨直径 %.0f mm 超过打印平台, 建议直接采购成品桨; '
                         '此处仅生成装配预览模型, 不导出打印件。' % prop_g['diameter'])

    if include_gear is None:
        include_gear = req.get('landing_gear') not in ('无', 'none', False, None)
    if include_gear:
        parts.update(build_landing_skid(design, fus_g, cls, bed,
                                        g.get('gear_height_mm')))

    # ---- 焊接 + 法向统一
    for k, m in list(parts.items()) + list(preview_only.items()):
        m.weld(1e-3)
        if not (k.startswith('skid') or k.startswith('gear_strut')):
            m.orient_outward()

    assembly = Mesh('assembly')
    for k, m in parts.items():
        assembly.merge(m)
    for k, m in preview_only.items():
        assembly.merge(m)
    assembly.name = 'assembly_preview'
    parts['_assembly'] = assembly

    info = {}
    total_mass = 0.0
    total_time = 0.0
    total_vol = 0.0
    for k, m in parts.items():
        if k.startswith('_'):
            continue
        is_hollow = hollow and not (k.startswith('motor_mount') or
                                    k.startswith('skid') or
                                    k.startswith('gear_strut') or
                                    k.startswith('propeller') or
                                    '_ctrl_' in k)
        mat = frame_material if (k.startswith('motor_mount') or
                                 k.startswith('skid') or
                                 k.startswith('gear_strut')) else material
        e = print_estimate(m, mat, wall, infill, is_hollow)
        ok, bad = m.is_watertight()
        e['watertight'] = ok
        e['open_edges'] = bad
        e['fits_bed'] = (e['size_mm'][0] <= bed[0] and e['size_mm'][1] <= bed[1]
                         and e['size_mm'][2] <= bed[2])
        e['triangles'] = len(m.faces)
        e['material'] = mat['name']
        e['hollow'] = is_hollow
        info[k] = e
        total_mass += e['mass_g']
        total_time += e['time_h']
        total_vol += e['volume_cm3']

    summary = {
        'part_count': len([k for k in parts if not k.startswith('_')]),
        'total_mass_g': total_mass,
        'total_time_h': total_time,
        'total_volume_cm3': total_vol,
        'material': material['name'],
        'frame_material': frame_material['name'],
        'structure_mode': mode,
        'bed_mm': bed,
        'wall_mm': wall,
        'infill': infill,
        'motor_mount': mount_info,
        'notes': notes,
        'print_flow_mm3_s': PRINT_FLOW_MM3_S,
        'not_watertight': [k for k, v in info.items() if not v['watertight']],
        'oversize': [k for k, v in info.items() if not v['fits_bed']],
    }

    files = {}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        for k, m in parts.items():
            fn = '%s.stl' % k.replace('_assembly', 'assembly_preview')
            p = os.path.join(out_dir, fn)
            m.to_stl_binary(p)
            files[k] = p

    return {'parts': parts, 'info': info, 'summary': summary, 'files': files,
            'preview_only': preview_only}


# ============================================================ 低面数预览模型
def build_preview_mesh(design, n_airfoil=10, fus_segments=12):
    """
    生成用于界面三维预览的低面数整机模型 (不分段、不挖空)。
    返回 dict {name: Mesh}, 其中 name 用于着色分组:
      wing / htail / vtail / fuselage / prop / gear / ctrl
    """
    g = design['geometry_mm']
    wing_g = g['wing']
    tail_g = {
        'span_h': g['htail']['span'], 'chord_h': g['htail']['chord'],
        'x_le_h': g['htail']['x_le'], 'z_h': g['htail'].get('z', 0.0),
        'airfoil_h': g['htail']['airfoil'],
        'span_v': g['vtail']['span'], 'chord_v': g['vtail']['chord'],
        'x_le_v': g['vtail']['x_le'], 'airfoil_v': g['vtail']['airfoil'],
    }
    fus_g = g['fuselage']
    out = {}

    def solid_surface(spec, half_span, c_root, c_tip, x_le, z_le, sweep, dihedral,
                      inc, axis, n_st=8, hinge=None, ctrl_from=None):
        """不分段的整块翼面 (可带舵面分色)"""
        tan_sw = math.tan(math.radians(sweep))
        tan_di = math.tan(math.radians(dihedral))
        ys = [half_span * i / n_st for i in range(n_st + 1)]
        secs = []
        for y in ys:
            ch = _chord_at(y, half_span, c_root, c_tip)
            if axis == 'y':
                xl = x_le + abs(y) * tan_sw
                zz = z_le + abs(y) * tan_di
            else:
                xl = x_le + y * tan_sw
                zz = z_le
            secs.append(_section_points(spec, ch, xl, y, zz, inc, n_airfoil,
                                        0.0, 1.0, axis))
        m = Mesh('surf')
        m.loft_sections(secs, True, True)
        return m

    # 机翼 (整块, 不分左右)
    half = wing_g['span'] / 2.0
    for sgn, nm in ((1.0, 'wing_R'), (-1.0, 'wing_L')):
        tan_sw = math.tan(math.radians(wing_g['sweep_deg']))
        tan_di = math.tan(math.radians(wing_g['dihedral_deg']))
        n_st = 8
        secs = []
        for i in range(n_st + 1):
            y = half * i / n_st
            ch = _chord_at(y, half, wing_g['root_chord'], wing_g['tip_chord'])
            secs.append(_section_points(wing_g['airfoil'], ch,
                                        wing_g['x_root_le'] + y * tan_sw,
                                        sgn * y, wing_g['z_root'] + y * tan_di,
                                        wing_g.get('incidence_deg', 2.0),
                                        n_airfoil, 0.0, 1.0, 'y'))
        m = Mesh(nm)
        m.loft_sections(secs, True, True)
        if sgn < 0:
            m.flip()
        out[nm] = m

    # 平尾
    if tail_g['span_h'] > 1.0:
        hh = tail_g['span_h'] / 2.0
        for sgn, nm in ((1.0, 'htail_R'), (-1.0, 'htail_L')):
            n_st = 4
            secs = []
            for i in range(n_st + 1):
                y = hh * i / n_st
                secs.append(_section_points(tail_g['airfoil_h'], tail_g['chord_h'],
                                            tail_g['x_le_h'], sgn * y,
                                            tail_g['z_h'], 0.0, n_airfoil,
                                            0.0, 1.0, 'y'))
            m = Mesh(nm)
            m.loft_sections(secs, True, True)
            if sgn < 0:
                m.flip()
            out[nm] = m

    # 垂尾
    if tail_g['span_v'] > 1.0:
        sv = tail_g['span_v']
        sw = math.tan(math.radians(tail_g.get('sweep_v', 12.0)))
        n_st = 4
        secs = []
        for i in range(n_st + 1):
            y = sv * i / n_st
            secs.append(_section_points(tail_g['airfoil_v'], tail_g['chord_v'],
                                        tail_g['x_le_v'] + y * sw, y, 0.0,
                                        0.0, n_airfoil, 0.0, 1.0, 'z'))
        m = Mesh('vtail')
        m.loft_sections(secs, True, True)
        out['vtail'] = m

    # 机身
    L = fus_g['length']
    D = fus_g['diameter']
    r = D / 2.0
    nose = fus_g['nose_len']
    tl = fus_g['tail_len']
    prof = [(0.0, 0.45), (nose * 0.15, 0.72), (nose * 0.45, 0.93),
            (nose * 0.80, 1.00), (nose, 1.00), (L - tl, 1.00),
            (L - tl * 0.55, 0.88), (L - tl * 0.25, 0.62), (L, 0.34)]
    rings = []
    for (x, k) in prof:
        rr = max(r * k, 1.0)
        ring = []
        for i in range(fus_segments):
            a = 2 * math.pi * i / fus_segments
            ring.append((x, rr * math.cos(a), rr * 1.10 * math.sin(a)))
        rings.append(ring)
    fm = Mesh('fuselage')
    fm.loft_sections(rings, True, True)
    out['fuselage'] = fm

    # 螺旋桨 (简化为桨盘 + 桨毂)
    prop_g = dict(g['prop'])
    prop_g['pitch'] = design['propulsion']['prop']['pitch_in'] * 25.4
    pm = build_propeller(prop_g, prop_g.get('blades', 2), n_stations=6)
    sx = pm.size()[0]
    if g['prop']['position'] == 'tractor':
        pm.translate(-sx * 0.35, 0, 0)
    else:
        pm.translate(fus_g['length'] + sx * 0.35, 0, 0)
    out['prop'] = pm

    # 起落架
    gh = g.get('gear_height_mm') or 0.0
    if gh > 1.0:
        track = D * 1.6
        skid_len = L * 0.45
        for side, sgn in (('R', 1.0), ('L', -1.0)):
            m = Mesh('gear_%s' % side)
            m.merge(box(14.0, 8.0, gh, center=(L * 0.28, sgn * track / 2 * 0.55, -gh / 2)))
            m.merge(box(skid_len, 10.0, 22.0,
                        center=(L * 0.28, sgn * track / 2, -gh - 5.0)))
            out['gear_%s' % side] = m

    for k, m in out.items():
        m.weld(1e-3)
        m.orient_outward()
    return out
