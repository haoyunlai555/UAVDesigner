# -*- coding: utf-8 -*-
"""
三角网格基础库 + STL 导出
==========================
所有几何体都由放样 (loft) 与挤出 (extrude) 构造, 保证水密 (watertight),
可直接切片打印。

坐标约定 (飞机坐标系, 单位 mm):
    X 轴: 纵向, 机头为 0, 向后为正
    Y 轴: 展向, 右翼为正
    Z 轴: 垂向, 向上为正
"""

import math
import struct


# ============================================================ 向量工具
def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_norm(a):
    return math.sqrt(v_dot(a, a))


def v_unit(a):
    n = v_norm(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-12 else (0.0, 0.0, 1.0)


def rot_x(p, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (p[0], p[1] * c - p[2] * s, p[1] * s + p[2] * c)


def rot_y(p, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c + p[2] * s, p[1], -p[0] * s + p[2] * c)


def rot_z(p, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c, p[2])


# ============================================================ 三角剖分
def _newell_normal(pts):
    n = [0.0, 0.0, 0.0]
    m = len(pts)
    for i in range(m):
        a = pts[i]
        b = pts[(i + 1) % m]
        n[0] += (a[1] - b[1]) * (a[2] + b[2])
        n[1] += (a[2] - b[2]) * (a[0] + b[0])
        n[2] += (a[0] - b[0]) * (a[1] + b[1])
    return v_unit(tuple(n))


def _project(pts, normal):
    """把三维点投影到垂直于 normal 的二维平面"""
    n = v_unit(normal)
    # 构造正交基
    ref = (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = v_unit(v_cross(ref, n))
    w = v_cross(n, u)
    return [(v_dot(p, u), v_dot(p, w)) for p in pts]


def _polygon_area2(poly):
    a = 0.0
    m = len(poly)
    for i in range(m):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % m]
        a += x0 * y1 - x1 * y0
    return a


def _point_in_tri(p, a, b, c):
    def sign(p1, p2, p3):
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
    d1 = sign(p, a, b)
    d2 = sign(p, b, c)
    d3 = sign(p, c, a)
    has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
    has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
    return not (has_neg and has_pos)


def triangulate_loop(pts3d):
    """
    耳切法 (ear clipping) 三角剖分一个三维闭合多边形 (近似共面)。
    返回索引三元组列表。
    """
    m = len(pts3d)
    if m < 3:
        return []
    if m == 3:
        return [(0, 1, 2)]

    n = _newell_normal(pts3d)
    poly = _project(pts3d, n)
    area2 = _polygon_area2(poly)
    ccw = area2 > 0

    idx = list(range(m))
    tris = []
    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        ear_found = False
        k = len(idx)
        for i in range(k):
            i0 = idx[(i - 1) % k]
            i1 = idx[i]
            i2 = idx[(i + 1) % k]
            a, b, c = poly[i0], poly[i1], poly[i2]
            cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if ccw and cross <= 1e-12:
                continue
            if (not ccw) and cross >= -1e-12:
                continue
            ok = True
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                if _point_in_tri(poly[j], a, b, c):
                    ok = False
                    break
            if not ok:
                continue
            tris.append((i0, i1, i2))
            idx.pop(i)
            ear_found = True
            break
        if not ear_found:
            # 退化情况: 强制切一个
            tris.append((idx[0], idx[1], idx[2]))
            idx.pop(1)
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    return tris


# ============================================================ 网格
class Mesh:
    """三角网格"""

    def __init__(self, name='mesh'):
        self.name = name
        self.verts = []
        self.faces = []

    # -------------------------------------------------------- 构建
    def add_vertex(self, p):
        self.verts.append((float(p[0]), float(p[1]), float(p[2])))
        return len(self.verts) - 1

    def add_vertices(self, pts):
        base = len(self.verts)
        for p in pts:
            self.verts.append((float(p[0]), float(p[1]), float(p[2])))
        return base

    def add_tri(self, a, b, c):
        if a == b or b == c or a == c:
            return
        self.faces.append((a, b, c))

    def add_quad(self, a, b, c, d):
        self.add_tri(a, b, c)
        self.add_tri(a, c, d)

    # -------------------------------------------------------- 放样
    def loft(self, loop_a, loop_b, cap_a=True, cap_b=True, closed=True):
        """
        在两个等点数的闭合环之间放样。
        loop_a / loop_b: 三维点列表 (点数必须相同)
        cap_a / cap_b  : 是否封盖
        """
        if len(loop_a) != len(loop_b):
            raise ValueError('放样两环点数不一致: %d vs %d' % (len(loop_a), len(loop_b)))
        n = len(loop_a)
        ia = self.add_vertices(loop_a)
        ib = self.add_vertices(loop_b)
        last = n if closed else n - 1
        for i in range(last):
            j = (i + 1) % n
            self.add_quad(ia + i, ia + j, ib + j, ib + i)
        if cap_a:
            base = self.add_vertices(loop_a)
            for (a, b, c) in triangulate_loop(loop_a):
                self.add_tri(base + a, base + c, base + b)
        if cap_b:
            base = self.add_vertices(loop_b)
            for (a, b, c) in triangulate_loop(loop_b):
                self.add_tri(base + a, base + b, base + c)
        return self

    def loft_sections(self, sections, cap_start=True, cap_end=True):
        """沿一串截面连续放样"""
        for i in range(len(sections) - 1):
            self.loft(sections[i], sections[i + 1],
                      cap_a=(i == 0 and cap_start),
                      cap_b=(i == len(sections) - 2 and cap_end))
        return self

    def cap(self, loop, flip=False):
        base = self.add_vertices(loop)
        for (a, b, c) in triangulate_loop(loop):
            if flip:
                self.add_tri(base + a, base + c, base + b)
            else:
                self.add_tri(base + a, base + b, base + c)
        return self

    # -------------------------------------------------------- 组合
    def merge(self, other):
        base = len(self.verts)
        self.verts.extend(other.verts)
        for (a, b, c) in other.faces:
            self.faces.append((a + base, b + base, c + base))
        return self

    def copy(self):
        m = Mesh(self.name)
        m.verts = list(self.verts)
        m.faces = list(self.faces)
        return m

    # -------------------------------------------------------- 变换
    def translate(self, dx=0.0, dy=0.0, dz=0.0):
        self.verts = [(x + dx, y + dy, z + dz) for (x, y, z) in self.verts]
        return self

    def scale(self, sx=1.0, sy=None, sz=None):
        sy = sx if sy is None else sy
        sz = sx if sz is None else sz
        self.verts = [(x * sx, y * sy, z * sz) for (x, y, z) in self.verts]
        return self

    def rotate_x(self, deg):
        self.verts = [rot_x(p, deg) for p in self.verts]
        return self

    def rotate_y(self, deg):
        self.verts = [rot_y(p, deg) for p in self.verts]
        return self

    def rotate_z(self, deg):
        self.verts = [rot_z(p, deg) for p in self.verts]
        return self

    def mirror_y(self):
        """关于 XZ 平面镜像 (生成左翼), 并翻转面朝向"""
        self.verts = [(x, -y, z) for (x, y, z) in self.verts]
        self.faces = [(a, c, b) for (a, b, c) in self.faces]
        return self

    def flip(self):
        self.faces = [(a, c, b) for (a, b, c) in self.faces]
        return self

    # -------------------------------------------------------- 统计
    def bounds(self):
        if not self.verts:
            return (0, 0, 0), (0, 0, 0)
        xs = [p[0] for p in self.verts]
        ys = [p[1] for p in self.verts]
        zs = [p[2] for p in self.verts]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def size(self):
        lo, hi = self.bounds()
        return (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])

    def volume(self):
        """有向体积 (mm³)"""
        v = 0.0
        for (a, b, c) in self.faces:
            p1, p2, p3 = self.verts[a], self.verts[b], self.verts[c]
            v += v_dot(p1, v_cross(p2, p3)) / 6.0
        return abs(v)

    def surface_area(self):
        s = 0.0
        for (a, b, c) in self.faces:
            p1, p2, p3 = self.verts[a], self.verts[b], self.verts[c]
            s += 0.5 * v_norm(v_cross(v_sub(p2, p1), v_sub(p3, p1)))
        return s

    def is_watertight(self):
        """
        检查是否为水密流形: 每条无向边恰好被两个三角形共享,
        且两个三角形对该边的方向相反 (法向一致朝外)。
        """
        from collections import Counter
        cnt = Counter()
        for (a, b, c) in self.faces:
            for e in ((a, b), (b, c), (c, a)):
                cnt[e] += 1
        bad = 0
        for (e, k) in cnt.items():
            if k != 1 or cnt.get((e[1], e[0]), 0) != 1:
                bad += 1
        return bad == 0, bad

    def weld(self, tol=1e-4):
        """
        合并位置重合的顶点 (放样时各面独立生成顶点, 需要焊接才能成为水密流形)。
        同时移除退化三角形。
        """
        key2idx = {}
        remap = []
        new_verts = []
        inv = 1.0 / tol
        for p in self.verts:
            k = (int(round(p[0] * inv)), int(round(p[1] * inv)), int(round(p[2] * inv)))
            j = key2idx.get(k)
            if j is None:
                j = len(new_verts)
                key2idx[k] = j
                new_verts.append(p)
            remap.append(j)
        new_faces = []
        seen = set()
        for (a, b, c) in self.faces:
            ia, ib, ic = remap[a], remap[b], remap[c]
            if ia == ib or ib == ic or ia == ic:
                continue
            key = tuple(sorted((ia, ib, ic)))
            if key in seen:
                continue
            seen.add(key)
            new_faces.append((ia, ib, ic))
        self.verts = new_verts
        self.faces = new_faces
        return self

    def orient_outward(self):
        """
        让网格法向统一朝外 (基于有向体积符号)。
        对单连通闭合体, 整体翻转即可; 对含内腔的壳体, 内腔已单独反向。
        """
        v = 0.0
        for (a, b, c) in self.faces:
            p1, p2, p3 = self.verts[a], self.verts[b], self.verts[c]
            v += v_dot(p1, v_cross(p2, p3))
        if v < 0:
            self.flip()
        return self

    # -------------------------------------------------------- 导出
    def to_stl_binary(self, path, header=None):
        """导出二进制 STL"""
        hdr = (header or ('UAVDesigner %s' % self.name)).encode('utf-8')[:79]
        hdr = hdr + b' ' * (80 - len(hdr))
        with open(path, 'wb') as f:
            f.write(hdr)
            f.write(struct.pack('<I', len(self.faces)))
            for (a, b, c) in self.faces:
                p1, p2, p3 = self.verts[a], self.verts[b], self.verts[c]
                n = v_cross(v_sub(p2, p1), v_sub(p3, p1))
                ln = v_norm(n)
                n = (n[0] / ln, n[1] / ln, n[2] / ln) if ln > 1e-12 else (0.0, 0.0, 1.0)
                f.write(struct.pack('<12fH', n[0], n[1], n[2],
                                    p1[0], p1[1], p1[2],
                                    p2[0], p2[1], p2[2],
                                    p3[0], p3[1], p3[2], 0))

    def to_stl_ascii(self, path, name=None):
        nm = name or self.name
        with open(path, 'w', encoding='utf-8') as f:
            f.write('solid %s\n' % nm)
            for (a, b, c) in self.faces:
                p1, p2, p3 = self.verts[a], self.verts[b], self.verts[c]
                n = v_cross(v_sub(p2, p1), v_sub(p3, p1))
                ln = v_norm(n)
                n = (n[0] / ln, n[1] / ln, n[2] / ln) if ln > 1e-12 else (0.0, 0.0, 1.0)
                f.write('  facet normal %.6e %.6e %.6e\n' % n)
                f.write('    outer loop\n')
                for p in (p1, p2, p3):
                    f.write('      vertex %.6e %.6e %.6e\n' % p)
                f.write('    endloop\n')
                f.write('  endfacet\n')
            f.write('endsolid %s\n' % nm)

    def to_obj(self, path):
        with open(path, 'w', encoding='utf-8') as f:
            f.write('# UAVDesigner %s\n' % self.name)
            for p in self.verts:
                f.write('v %.5f %.5f %.5f\n' % p)
            for (a, b, c) in self.faces:
                f.write('f %d %d %d\n' % (a + 1, b + 1, c + 1))


# ============================================================ 基本体
def cylinder(radius, height, segments=32, axis='z', center=(0, 0, 0)):
    """圆柱体 (实心, 水密)"""
    m = Mesh('cylinder')
    lo, hi = [], []
    for i in range(segments):
        a = 2 * math.pi * i / segments
        x, y = radius * math.cos(a), radius * math.sin(a)
        lo.append((x, y, 0.0))
        hi.append((x, y, height))
    m.loft(lo, hi, True, True)
    if axis == 'x':
        m.rotate_y(90)
    elif axis == 'y':
        m.rotate_x(-90)
    m.translate(*center)
    return m


def tube(ro, ri, height, segments=32, axis='z', center=(0, 0, 0)):
    """空心圆管 (水密, 内外壁 + 两端环面)"""
    m = Mesh('tube')
    outer_lo, outer_hi, inner_lo, inner_hi = [], [], [], []
    for i in range(segments):
        a = 2 * math.pi * i / segments
        c, s = math.cos(a), math.sin(a)
        outer_lo.append((ro * c, ro * s, 0.0))
        outer_hi.append((ro * c, ro * s, height))
        inner_lo.append((ri * c, ri * s, 0.0))
        inner_hi.append((ri * c, ri * s, height))
    m.loft(outer_lo, outer_hi, False, False)
    m.loft(inner_hi, inner_lo, False, False)
    # 两端环面
    n = segments
    bo = m.add_vertices(outer_lo)
    bi = m.add_vertices(inner_lo)
    for i in range(n):
        j = (i + 1) % n
        m.add_quad(bo + j, bo + i, bi + i, bi + j)
    to = m.add_vertices(outer_hi)
    ti = m.add_vertices(inner_hi)
    for i in range(n):
        j = (i + 1) % n
        m.add_quad(to + i, to + j, ti + j, ti + i)
    if axis == 'x':
        m.rotate_y(90)
    elif axis == 'y':
        m.rotate_x(-90)
    m.translate(*center)
    return m


def box(sx, sy, sz, center=(0, 0, 0)):
    m = Mesh('box')
    hx, hy, hz = sx / 2, sy / 2, sz / 2
    a = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz)]
    b = [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]
    m.loft(a, b, True, True)
    m.translate(*center)
    return m


def plate_with_holes(width, height, thickness, holes=(), segments=20, center=(0, 0, 0)):
    """
    带圆孔的平板 (用于电机座/舵机座)。
    holes: [(cx, cy, r), ...]
    为保持水密, 孔由"内环 + 外环"缝合构成 (不做布尔运算)。
    """
    m = Mesh('plate')
    hw, hh = width / 2, height / 2
    outer = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    # 每个孔生成一圈内环点, 并与外轮廓按角度配对
    loops_outer = []
    loops_inner = []
    if not holes:
        loops_outer.append(outer)
        loops_inner.append(None)
    else:
        for (cx, cy, r) in holes:
            ring = []
            for i in range(segments):
                a = 2 * math.pi * i / segments
                ring.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            loops_outer.append(ring)
            loops_inner.append(ring)

    if not holes:
        lo = [(p[0], p[1], 0.0) for p in outer]
        hi = [(p[0], p[1], thickness) for p in outer]
        m.loft(lo, hi, True, True)
    else:
        # 用一个大矩形外框 + 孔, 通过桥接三角形缝合
        # 简化: 逐个孔做"矩形框-圆孔"环面
        rect_ring = []
        for i in range(segments):
            a = 2 * math.pi * i / segments
            # 把圆周方向映射到矩形边界
            dx, dy = math.cos(a), math.sin(a)
            tx = hw / abs(dx) if abs(dx) > 1e-9 else 1e9
            ty = hh / abs(dy) if abs(dy) > 1e-9 else 1e9
            t = min(tx, ty)
            rect_ring.append((dx * t, dy * t))

        for (cx, cy, r) in holes:
            inner = []
            for i in range(segments):
                a = 2 * math.pi * i / segments
                inner.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            # 底面
            b_o = m.add_vertices([(p[0], p[1], 0.0) for p in rect_ring])
            b_i = m.add_vertices([(p[0], p[1], 0.0) for p in inner])
            t_o = m.add_vertices([(p[0], p[1], thickness) for p in rect_ring])
            t_i = m.add_vertices([(p[0], p[1], thickness) for p in inner])
            for i in range(segments):
                j = (i + 1) % segments
                m.add_quad(b_o + j, b_o + i, b_i + i, b_i + j)      # 底面
                m.add_quad(t_o + i, t_o + j, t_i + j, t_i + i)      # 顶面
                m.add_quad(b_o + i, b_o + j, t_o + j, t_o + i)      # 外壁
                m.add_quad(b_i + j, b_i + i, t_i + i, t_i + j)      # 孔壁
    m.translate(*center)
    return m


def revolve(profile, segments=32, axis='x'):
    """
    回转体。profile: [(r, t), ...] 沿轴向的半径序列 (t 为轴向坐标)。
    """
    m = Mesh('revolve')
    rings = []
    for (r, t) in profile:
        ring = []
        for i in range(segments):
            a = 2 * math.pi * i / segments
            ring.append((r * math.cos(a), r * math.sin(a), t))
        rings.append(ring)
    for i in range(len(rings) - 1):
        m.loft(rings[i], rings[i + 1], False, False)
    m.cap(rings[0], flip=True)
    m.cap(rings[-1], flip=False)
    if axis == 'x':
        m.rotate_y(90)
    elif axis == 'y':
        m.rotate_x(-90)
    return m
