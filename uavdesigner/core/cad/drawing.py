# -*- coding: utf-8 -*-
"""
零件工程图纸生成 (规则驱动, 无 AI)
====================================
从 3D 打印零件的水密三角网格出发, 按正交投影 + 背面剔除 + 边界边提取,
生成标准三视图工程图 (俯视 / 侧视 / 正视), 带尺寸标注、标题栏、材料与打印参数表。

输出:
  SVG  A4 横向 297×210 mm, 矢量, 浏览器可直接打开/打印/转 PDF
  DXF  R12 (AC1009, ANSI_936), 图面 1:1 mm, CAD 可直接打开编辑

投影规则 (机体坐标系 mm, x 纵向 / y 展向 / z 高度):
  俯视 top   : u=x,  v=-y, 视线 d=(0,0,-1)
  侧视 side  : u=x,  v=-z, 视线 d=(0,-1,0)
  正视 front : u=y,  v=-z, 视线 d=(1,0,0)
可见轮廓: 对每个视图取朝向相机的三角形 (n·d<0), 统计其边 (顶点索引对),
只出现 1 次的边即朝向区域的边界/棱线, 投影后按端点量化去重。
"""
import os
import time

# 图面层 -> (SVG 描边色, 线宽 mm, 是否虚线)
LAYERS = {
    'frame':  ('#9aa0a6', 0.30, ''),
    'object': ('#111111', 0.35, ''),
    'dim':    ('#444444', 0.20, ''),
    'center': ('#888888', 0.18, '2,1.2,0.6,1.2'),
    'text':   ('#111111', 0.20, ''),
}

NICE_SCALES = (0.05, 0.1, 0.2, 0.25, 0.4, 0.5, 1.0, 2.0, 5.0)
VIEWS = (
    ('top',   '俯视图 TOP',   (14, 18, 166, 82)),
    ('side',  '侧视图 SIDE',  (14, 104, 166, 62)),
    ('front', '正视图 FRONT', (184, 18, 99, 82)),
)


class Drawing:
    """二维线图元容器, 可导出 SVG / DXF, 也可供 tkinter Canvas 预览"""

    def __init__(self, title='', width=297.0, height=210.0):
        self.title = title
        self.width = width
        self.height = height
        self.lines = []     # (x1, y1, x2, y2, layer)
        self.texts = []     # (x, y, s, size, anchor, layer)
        self.rects = []     # (x, y, w, h, layer)
        self.circles = []   # (cx, cy, r, layer)

    def line(self, x1, y1, x2, y2, layer='object'):
        self.lines.append((float(x1), float(y1), float(x2), float(y2), layer))

    def rect(self, x, y, w, h, layer='frame'):
        self.rects.append((float(x), float(y), float(w), float(h), layer))

    def text(self, x, y, s, size=2.8, anchor='start', layer='text'):
        self.texts.append((float(x), float(y), str(s), float(size), anchor, layer))

    def circle(self, cx, cy, r, layer='dim'):
        self.circles.append((float(cx), float(cy), float(r), layer))

    def dim_h(self, x1, x2, y, label, layer='dim'):
        """水平尺寸线 (建筑式斜线箭头)"""
        self.line(x1, y, x2, y, layer)
        self.line(x1, y - 1.6, x1, y + 1.6, layer)
        self.line(x2, y - 1.6, x2, y + 1.6, layer)
        for xx in (x1, x2):
            self.line(xx - 1.0, y + 0.7, xx + 1.0, y - 0.7, layer)
        self.text((x1 + x2) / 2, y - 1.2, label, 2.6, 'middle', layer)

    def dim_v(self, y1, y2, x, label, layer='dim'):
        """垂直尺寸线"""
        self.line(x, y1, x, y2, layer)
        self.line(x - 1.6, y1, x + 1.6, y1, layer)
        self.line(x - 1.6, y2, x + 1.6, y2, layer)
        for yy in (y1, y2):
            self.line(x - 0.7, yy - 1.0, x + 0.7, yy + 1.0, layer)
        self.text(x - 1.4, (y1 + y2) / 2, label, 2.6, 'end', layer)

    # ------------------------------------------------------------ SVG
    def to_svg(self):
        o = []
        o.append('<?xml version="1.0" encoding="UTF-8"?>')
        o.append('<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
                 'width="%.0fmm" height="%.0fmm" viewBox="0 0 %.0f %.0f">' %
                 (self.width, self.height, self.width, self.height))
        o.append('<rect x="0" y="0" width="%.0f" height="%.0f" fill="#ffffff"/>' %
                 (self.width, self.height))
        o.append('<style>text{font-family:"Microsoft YaHe UI","Segoe UI",'
                 'Arial,sans-serif;fill:#111}</style>')
        for layer, (color, w, dash) in LAYERS.items():
            o.append('<g id="%s" stroke="%s" stroke-width="%.2f" fill="none" '
                     'stroke-linecap="round" %s>' %
                     (layer, color, w,
                      ('stroke-dasharray="%s"' % dash) if dash else ''))
            for (x, y, ww, hh, ly) in self.rects:
                if ly == layer:
                    o.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f"/>' %
                             (x, y, ww, hh))
            for (x1, y1, x2, y2, ly) in self.lines:
                if ly == layer:
                    o.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f"/>' %
                             (x1, y1, x2, y2))
            for (cx, cy, r, ly) in self.circles:
                if ly == layer:
                    o.append('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="#ffffff"/>' %
                             (cx, cy, r))
            o.append('</g>')
        for (x, y, s, size, anchor, layer) in self.texts:
            a = {'start': 'start', 'middle': 'middle', 'end': 'end'}.get(anchor, 'start')
            o.append('<text x="%.2f" y="%.2f" font-size="%.2f" text-anchor="%s">%s</text>' %
                     (x, y, size, a, _esc(s)))
        o.append('</svg>')
        return '\n'.join(o) + '\n'

    # ------------------------------------------------------------ DXF
    def to_dxf(self):
        """R12 DXF, 图面坐标 1:1 mm (SVG 的 y 向下, DXF 的 y 向上, 需翻转)"""
        H = self.height
        e = []

        def pair(code, val):
            e.append(str(code))
            e.append(str(val))

        def entity(name, layer):
            pair(0, name)
            pair(8, layer)

        pair(0, 'SECTION'); pair(2, 'HEADER')
        pair(9, '$ACADVER'); pair(1, 'AC1009')
        pair(9, '$DWGCODEPAGE'); pair(3, 'ANSI_936')
        pair(9, '$INSUNITS'); pair(70, 4)          # 毫米
        pair(0, 'ENDSEC')
        pair(0, 'SECTION'); pair(2, 'TABLES')
        pair(0, 'TABLE'); pair(2, 'LAYER'); pair(70, len(LAYERS))
        for layer, (color, w, dash) in LAYERS.items():
            pair(0, 'LAYER'); pair(2, layer); pair(70, 0)
            pair(62, {'frame': 8, 'object': 7, 'dim': 9,
                      'center': 8, 'text': 7}[layer])
            pair(6, 'CONTINUOUS' if not dash else 'DASHED')
        pair(0, 'ENDTAB'); pair(0, 'ENDSEC')
        pair(0, 'SECTION'); pair(2, 'ENTITIES')
        for (x, y, ww, hh, layer) in self.rects:
            # 用 4 条 LINE 表示矩形, 兼容性最好
            pts = [(x, y), (x + ww, y), (x + ww, y + hh), (x, y + hh)]
            for i in range(4):
                a, b = pts[i], pts[(i + 1) % 4]
                entity('LINE', layer)
                pair(10, '%.3f' % a[0]); pair(20, '%.3f' % (H - a[1]))
                pair(30, 0.0)
                pair(11, '%.3f' % b[0]); pair(21, '%.3f' % (H - b[1]))
                pair(31, 0.0)
        for (x1, y1, x2, y2, layer) in self.lines:
            entity('LINE', layer)
            pair(10, '%.3f' % x1); pair(20, '%.3f' % (H - y1)); pair(30, 0.0)
            pair(11, '%.3f' % x2); pair(21, '%.3f' % (H - y2)); pair(31, 0.0)
        for (cx, cy, r, layer) in self.circles:
            entity('CIRCLE', layer)
            pair(10, '%.3f' % cx); pair(20, '%.3f' % (H - cy)); pair(30, 0.0)
            pair(40, '%.3f' % r)
        for (x, y, s, size, anchor, layer) in self.texts:
            entity('TEXT', layer)
            pair(10, '%.3f' % x); pair(20, '%.3f' % (H - y)); pair(30, 0.0)
            pair(40, '%.3f' % size)
            pair(1, s)
            pair(72, {'start': 0, 'middle': 1, 'end': 2}.get(anchor, 0))
            if anchor != 'start':
                pair(11, '%.3f' % x); pair(21, '%.3f' % (H - y)); pair(31, 0.0)
            pair(50, 0.0)
        pair(0, 'ENDSEC'); pair(0, 'EOF')
        txt = '\n'.join(e) + '\n'
        try:
            return txt.encode('gbk')
        except UnicodeEncodeError:
            return txt.encode('latin-1', errors='replace')


def _esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


# ============================================================ 投影
_PROJ = {
    'top':   (lambda p: (p[0], -p[1]), (0.0, 0.0, -1.0)),
    'side':  (lambda p: (p[0], -p[2]), (0.0, -1.0, 0.0)),
    'front': (lambda p: (p[1], -p[2]), (1.0, 0.0, 0.0)),
}


def project_view(mesh, view, max_lines=6000):
    """提取某视图的可见轮廓/棱线 (模型 mm 坐标), 返回 (线段列表, 包围盒)"""
    proj, d = _PROJ[view]
    verts = mesh.verts
    pv = [proj(v) for v in verts]
    front_faces = []
    back_cnt = 0
    for (a, b, c) in mesh.faces:
        p, q, r = verts[a], verts[b], verts[c]
        ux, uy, uz = q[0] - p[0], q[1] - p[1], q[2] - p[2]
        vx, vy, vz = r[0] - p[0], r[1] - p[1], r[2] - p[2]
        nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        if nx * d[0] + ny * d[1] + nz * d[2] < 0:
            front_faces.append((a, b, c))
        else:
            back_cnt += 1
    # 若网格法向整体朝内, 用另一组面重试
    if len(front_faces) < max(3, len(mesh.faces) * 0.05):
        front_faces = [(a, c, b) for (a, b, c) in mesh.faces
                       if (a, b, c) not in front_faces]
    cnt = {}
    for (a, b, c) in front_faces:
        for i, j in ((a, b), (b, c), (c, a)):
            k = (i, j) if i < j else (j, i)
            cnt[k] = cnt.get(k, 0) + 1
    seen = set()
    segs = []
    for (i, j), n in cnt.items():
        if n != 1:
            continue
        u1, v1 = pv[i]
        u2, v2 = pv[j]
        if (u2 - u1) ** 2 + (v2 - v1) ** 2 < 0.0025:      # < 0.05 mm
            continue
        k = (round(u1, 2), round(v1, 2), round(u2, 2), round(v2, 2))
        kr = (round(u2, 2), round(v2, 2), round(u1, 2), round(v1, 2))
        if k in seen or kr in seen:
            continue
        seen.add(k)
        segs.append((u1, v1, u2, v2))
        if len(segs) >= max_lines:
            break
    if not segs:
        return [], (0.0, 0.0, 1.0, 1.0)
    us = [s[0] for s in segs] + [s[2] for s in segs]
    vs = [s[1] for s in segs] + [s[3] for s in segs]
    return segs, (min(us), min(vs), max(us), max(vs))


def nice_scale(need):
    s = NICE_SCALES[0]
    for x in NICE_SCALES:
        if x <= need:
            s = x
        else:
            break
    return min(s, need)


def scale_label(s):
    if s >= 1:
        return ('%.0f:1' % s) if abs(s - round(s)) < 0.02 else ('≈%.1f:1' % s)
    n = 1.0 / s
    return ('1:%.0f' % n) if abs(n - round(n)) < 0.05 else ('≈1:%.0f' % n)


# ============================================================ 图面布局
def _frame(dw, title, subtitle, scale_note, number):
    dw.rect(8, 8, dw.width - 16, dw.height - 16, 'frame')
    dw.rect(8, 8, dw.width - 16, 9, 'frame')
    dw.text(12, 14.4, title, 4.2)
    dw.text(dw.width - 12, 14.2, subtitle, 2.8, 'end')
    # 标题栏
    x0, y0, w, h = 187, 168, 100, 32
    dw.rect(x0, y0, w, h, 'frame')
    dw.line(x0, y0 + 9, x0 + w, y0 + 9, 'frame')
    dw.line(x0, y0 + 18, x0 + w, y0 + 18, 'frame')
    dw.line(x0 + 62, y0 + 9, x0 + 62, y0 + h, 'frame')
    dw.line(x0 + 62, y0 + 18, x0 + w, y0 + 18, 'frame')
    dw.text(x0 + 2, y0 + 6.4, '电动固定翼无人机 · 零件工程图', 3.2)
    dw.text(x0 + 2, y0 + 15.2, '图号 ' + number, 2.7)
    dw.text(x0 + 64, y0 + 15.2, '主视比例 ' + scale_note, 2.7)
    dw.text(x0 + 2, y0 + 24.2, '单位 mm · 规则化几何投影生成 (非 AI)', 2.6)
    dw.text(x0 + 64, y0 + 24.2, time.strftime('%Y-%m-%d'), 2.7)
    dw.text(x0 + 2, y0 + 29.6, '正交投影三视图 · 各视图比例见视图标注', 2.3)
    dw.text(x0 + 64, y0 + 29.6, '第 1 页 / 共 1 页', 2.3)


def layout_view(bbox, box):
    """返回 (比例 s, 偏移 ox, 偏移 oy): 模型投影坐标 (u,v) -> 图面 (ox+u*s, oy+v*s)"""
    x, y, w, h = box
    umin, vmin, umax, vmax = bbox
    su = max(umax - umin, 0.1)
    sv = max(vmax - vmin, 0.1)
    s = nice_scale(min((w - 24) / su, (h - 22) / sv))
    cx = (umin + umax) / 2.0
    cy = (vmin + vmax) / 2.0
    return s, x + w / 2.0 - cx * s, y + h / 2.0 + 3.0 - cy * s


def _draw_view(dw, segs, bbox, box, label):
    x, y, w, h = box
    dw.rect(x, y, w, h, 'frame')
    umin, vmin, umax, vmax = bbox
    su = max(umax - umin, 0.1)
    sv = max(vmax - vmin, 0.1)
    s, ox, oy = layout_view(bbox, box)
    cx = (umin + umax) / 2.0
    cy = (vmin + vmax) / 2.0
    for (u1, v1, u2, v2) in segs:
        dw.line(ox + u1 * s, oy + v1 * s, ox + u2 * s, oy + v2 * s, 'object')
    # 中心线
    dw.line(x + 4, oy + cy * s, x + w - 4, oy + cy * s, 'center')
    dw.text(x + 3, y + 6, '%s   比例 %s' % (label, scale_label(s)), 2.8)
    # 尺寸标注 (真实 mm 尺寸, 与绘图比例无关)
    dx1, dx2 = ox + umin * s, ox + umax * s
    dy1, dy2 = oy + vmin * s, oy + vmax * s
    dw.dim_h(dx1, dx2, min(y + h - 4, dy2 + 5), '%.1f' % su)
    dw.dim_v(dy1, dy2, max(x + 4, dx1 - 5), '%.1f' % sv)
    return s


def make_part_drawing(name, mesh, info, design, summary=None):
    """为单个零件生成一张完整 A4 工程图, 返回 (Drawing, dict 元信息)"""
    dw = Drawing('零件图纸 · ' + name)
    segs = {v: project_view(mesh, v) for v, _, _ in VIEWS}
    scales = {}
    for view, label, box in VIEWS:
        scales[view] = _draw_view(dw, segs[view][0], segs[view][1], box, label)
    s = nice_scale(min(scales.values()))
    _frame(dw, '零件图纸 · ' + name, design.get('name', ''), scale_label(s),
            'P-' + name.upper().replace('_', '-')[:28])

    # ---- 右下信息区
    x, y, w, h = 184, 104, 99, 62
    dw.rect(x, y, w, h, 'frame')
    dw.text(x + 3, y + 6, '零件信息与打印参数', 3.2)
    dw.line(x + 2, y + 8.5, x + w - 2, y + 8.5, 'frame')
    size = info.get('size_mm', (0, 0, 0))
    rows = [
        ('外形 X×Y×Z', '%.1f × %.1f × %.1f mm' % tuple(size)),
        ('体积 / 质量', '%.1f cm³ / %.1f g' % (info.get('volume_cm3', 0),
                                            info.get('mass_g', 0))),
        ('打印时间', '%.1f h (按 %.0f mm³/s)' % (info.get('time_h', 0),
                                              (summary or {}).get('print_flow_mm3_s', 20))),
        ('材料', '%s' % info.get('material', '')),
        ('结构', '%s / 壁厚 %.1f mm' % ('空心壳' if info.get('hollow') else '实心填充',
                                    (summary or {}).get('wall_mm', 0))),
        ('三角形面数', '%d' % info.get('triangles', len(mesh.faces))),
        ('水密检查', '通过' if info.get('watertight') else '✖ 非水密'),
        ('打印平台', '%s' % ('×'.join('%.0f' % b for b in
                                     (summary or {}).get('bed_mm', (0, 0, 0))))),
    ]
    for i, (k, v) in enumerate(rows):
        yy = y + 13 + i * 5.4
        dw.text(x + 3, yy, k, 2.5)
        dw.text(x + w - 3, yy, v, 2.5, 'end')
    dw.line(x + 2, y + 57.5, x + w - 2, y + 57.5, 'frame')
    dw.text(x + 3, y + 61, '摆放建议: %s' % _placement_advice(info, size), 2.4)

    meta = {
        'name': name, 'scale': s,
        'view_lines': {v: len(segs[v][0]) for v, _, _ in VIEWS},
        'size_mm': size, 'mass_g': info.get('mass_g', 0),
        'material': info.get('material', ''),
    }
    return dw, meta


def _placement_advice(info, size):
    """显式规则: 按外包尺寸比例给出打印摆放方向建议"""
    sx, sy, sz = size
    if min(sx, sy, sz) <= 0:
        return '按最大平面贴平台'
    if sz <= min(sx, sy) * 0.6:
        return '最大平面贴平台 (Z 最薄)'
    if sx >= max(sy, sz):
        return '长边沿平台对角线摆放'
    if info.get('hollow'):
        return '开口朝上, 减少内腔支撑'
    return '最大平面贴平台, 必要时加支撑'


def make_assembly_drawing(design, cad):
    """总装三视图 (含总体尺寸与稳定性/结构关键参数)"""
    mesh = cad['parts'].get('_assembly')
    if mesh is None:
        from .mesh import Mesh
        mesh = Mesh('empty')
    dw = Drawing('总装图 · ' + design['name'])
    segs = {v: project_view(mesh, v, max_lines=12000) for v, _, _ in VIEWS}
    scales = {}
    for view, label, box in VIEWS:
        scales[view] = _draw_view(dw, segs[view][0], segs[view][1],
                                  box, label.replace('图', '图(总装)'))
    s = nice_scale(min(scales.values()))
    _frame(dw, '总装图 · ' + design['name'], design.get('class_name', ''),
           scale_label(s), 'A-ASSEMBLY')

    x, y, w, h = 184, 104, 99, 62
    dw.rect(x, y, w, h, 'frame')
    dw.text(x + 3, y + 6, '总体参数', 3.2)
    dw.line(x + 2, y + 8.5, x + w - 2, y + 8.5, 'frame')
    wg = design['wing']
    fu = design['fuselage']
    pf = design['performance']
    bmin, bmax = mesh.bounds()
    rows = [
        ('起飞总重', '%.2f kg' % design['mtow_kg']),
        ('翼展 / 机翼面积', '%.2f m / %.3f m²' % (wg['span'], wg['area'])),
        ('展弦比 / MAC', '%.2f / %.0f mm' % (wg['ar'], wg['mac'] * 1000)),
        ('机身长 / 直径', '%.0f / %.0f mm' % (fu['length'] * 1000,
                                             fu['diameter'] * 1000)),
        ('总体外包', '%.0f × %.0f × %.0f mm' %
         (bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2])),
        ('巡航 / 失速', '%.1f / %.1f m/s' % (pf['v_cruise'], pf['v_stall'])),
        ('续航 / 最大升阻比', '%.2f h / %.1f' %
         (pf['endurance_h'], design['aero']['ld_max'])),
        ('静稳定裕度', '%.1f %%' % (design['stability']['sm'] * 100)),
        ('主梁', '%s x%d' % (design['structure']['spar']['id'],
                            design['structure'].get('spar_count', 1))),
    ]
    for i, (k, v) in enumerate(rows):
        yy = y + 12.5 + i * 5.2
        dw.text(x + 3, yy, k, 2.4)
        dw.text(x + w - 3, yy, v, 2.4, 'end')
    dw.text(x + 3, y + 60.5, '装配前请核对重心与舵面极性', 2.3)
    return dw, {'name': '总装图', 'scale': s,
                'view_lines': {v: len(segs[v][0]) for v, _, _ in VIEWS}}


# ============================================================ 装配定位图
from .mesh import Mesh                       # noqa: E402
from .assembly import GROUPS, GROUP_ORDER, ZONE_LETTERS   # noqa: E402

_ZONE_BOXES = {
    'top':  (10, 20, 180, 85),
    'side': (10, 108, 180, 57),
}
_TABLE_BOX = (194, 20, 93, 145)
_BUBBLE_OFFSETS = ((0, -7), (8, -5), (-8, -5), (0, 8), (8, 6), (-8, 6),
                  (14, 0), (-14, 0), (0, -13), (0, 13), (16, -8), (-16, -8))


def _merged_mesh(cad, names):
    m = Mesh('group')
    for k in names:
        if k in cad['parts']:
            m.merge(cad['parts'][k])
    return m


def _bubbles(dw, points, s, ox, oy, r=3.0, font=2.2, label=None):
    """在投影视图上画编号气泡与引线, 自动错开避免重叠。
    points: [(u, v, code)]; label 可把完整编号缩成气泡内短标签"""
    placed = []
    for (u, v, code) in points:
        txt = label(code) if label else code
        px, py = ox + u * s, oy + v * s
        bx, by = None, None
        for (dx, dy) in _BUBBLE_OFFSETS:
            cx, cy = px + dx, py + dy
            if all((cx - q[0]) ** 2 + (cy - q[1]) ** 2 >= (2 * r + 1.2) ** 2
                   for q in placed):
                bx, by = cx, cy
                break
        if bx is None:
            bx, by = px, py - 7
        placed.append((bx, by))
        dw.line(px, py, bx, by, 'dim')
        dw.circle(px, py, 0.7, 'dim')
        dw.circle(bx, by, r, 'dim')
        dw.text(bx, by + font * 0.35, txt, font, 'middle', 'dim')
    return placed


def _table_header(dw, box, title, cols):
    x, y, w, h = box
    dw.rect(x, y, w, h, 'frame')
    dw.rect(x, y, w, 8, 'frame')
    dw.text(x + 2, y + 5.6, title, 3.0)
    dw.text(x + 2, y + 12.0, cols, 2.3)
    dw.line(x + 1, y + 13.5, x + w - 1, y + 13.5, 'frame')


def make_zone_drawing(group, pl, cad, design):
    """某部件的装配定位图: 俯视/侧视轮廓 + 每个零件的编号气泡 + 编号对照表"""
    arr = pl['by_group'][group]
    gname = GROUPS[group][0]
    zone = ZONE_LETTERS[group]
    title = '%s %s · 装配定位图' % (zone, gname)
    dw = Drawing(title)
    mesh = _merged_mesh(cad, [it['name'] for it in arr])
    segs = {v: project_view(mesh, v, max_lines=12000) for v in ('top', 'side')}
    trans = {}
    for view in ('top', 'side'):
        box = _ZONE_BOXES[view]
        bbox = segs[view][1]
        s, ox, oy = layout_view(bbox, box)
        trans[view] = (s, ox, oy)
        dw.rect(*box, layer='frame')
        for (u1, v1, u2, v2) in segs[view][0]:
            dw.line(ox + u1 * s, oy + v1 * s, ox + u2 * s, oy + v2 * s, 'object')
        umin, vmin, umax, vmax = bbox
        dw.text(box[0] + 3, box[1] + 6,
                '%s  比例 %s' % ('俯视图 TOP' if view == 'top' else '侧视图 SIDE',
                                scale_label(s)), 2.8)
        dw.dim_h(ox + umin * s, ox + umax * s, box[1] + box[3] - 4,
                 '%.1f' % (umax - umin))
        # 中心线 (机身轴线)
        dw.line(box[0] + 4, oy, box[0] + box[2] - 4, oy, 'center')

    # 俯视: 每个零件中心的编号气泡
    s, ox, oy = trans['top']
    pts = []
    for it in arr:
        cx, cy, cz = it['center']
        pts.append((cx, -cy, it['code']))
    short = lambda c: c.split('-')[-1]
    _bubbles(dw, pts, s, ox, oy, label=short)
    # 侧视: 零件数不多时也标编号, 便于判断上下位置
    box = _ZONE_BOXES['side']
    if len(arr) <= 12:
        s2, ox2, oy2 = trans['side']
        pts2 = [(it['center'][0], -it['center'][2], it['code']) for it in arr]
        _bubbles(dw, pts2, s2, ox2, oy2, r=2.8, font=2.0, label=short)
    else:
        dw.text(box[0] + box[2] - 3, box[1] + 6, '零件编号见俯视图', 2.4, 'end')
    dw.text(box[0] + 3, 106.5, '气泡数字 = 编号末两位 (如 %s); 完整编号与坐标见右表'
            % arr[0]['code'], 2.4)

    # 编号对照表
    x, y, w, h = _TABLE_BOX
    _table_header(dw, _TABLE_BOX,
                  '编号对照 · %s (%d 件)' % (gname, len(arr)),
                  '编号     零件名 / STL 文件        中心 X,Y,Z (mm)')
    for i, it in enumerate(arr):
        yy = y + 17.2 + i * 5.6
        if yy > y + h - 5:
            break
        dw.text(x + 2, yy, it['code'], 2.4)
        dw.text(x + 17, yy, it['name'][:20], 2.2)
        dw.text(x + w - 2, yy, '%.0f,%.0f,%.0f' % it['center'], 2.1, 'end')
    dw.line(x + 1, y + h - 11, x + w - 1, y + h - 11, 'frame')
    dw.text(x + 2, y + h - 7.4, '装配序 %d · %s' % (GROUPS[group][1], gname), 2.3)
    dw.text(x + 2, y + h - 3.2, GROUPS[group][2][:34], 2.1)

    _frame(dw, title, design.get('name', ''),
           scale_label(min(t[0] for t in trans.values())), 'LOC-' + group)
    dw.text(12, 169.5, '坐标: 机头 -X / 机身轴线 Y=0 / 向上 +Z; 编号与 STL 文件名、'
            '装配位置表一一对应', 2.4)
    meta = {'name': title, 'scale': min(t[0] for t in trans.values()),
            'kind': '装配定位图', 'count': len(arr),
            'view_lines': {v: len(segs[v][0]) for v in ('top', 'side')}}
    return dw, meta


def make_overview_drawing(pl, cad, design):
    """全机分区总览: 整机轮廓 + 分区框 + 分区字母 + 分区对照表"""
    dw = Drawing('全机分区总览')
    mesh = cad['parts'].get('_assembly') or Mesh('empty')
    segs = {v: project_view(mesh, v, max_lines=12000) for v in ('top', 'side')}
    trans = {}
    for view in ('top', 'side'):
        box = _ZONE_BOXES[view]
        bbox = segs[view][1]
        s, ox, oy = layout_view(bbox, box)
        trans[view] = (s, ox, oy)
        dw.rect(*box, layer='frame')
        for (u1, v1, u2, v2) in segs[view][0]:
            dw.line(ox + u1 * s, oy + v1 * s, ox + u2 * s, oy + v2 * s, 'object')
        dw.text(box[0] + 3, box[1] + 6,
                '%s  比例 %s' % ('俯视图 TOP' if view == 'top' else '侧视图 SIDE',
                                scale_label(s)), 2.8)
        dw.line(box[0] + 4, oy, box[0] + box[2] - 4, oy, 'center')
    # 分区框与字母气泡 (俯视)
    s, ox, oy = trans['top']
    pts = []
    for z in pl['zones']:
        cx = (z['bbox_min'][0] + z['bbox_max'][0]) / 2
        cy = -(z['bbox_min'][1] + z['bbox_max'][1]) / 2
        u1, v1 = ox + z['bbox_min'][0] * s, oy - z['bbox_max'][1] * s
        u2, v2 = ox + z['bbox_max'][0] * s, oy - z['bbox_min'][1] * s
        dw.rect(u1, v1, u2 - u1, v2 - v1, 'center')
        pts.append((cx, cy, z['zone']))
    _bubbles(dw, pts, s, ox, oy, r=3.4, font=2.6)
    dw.text(12, 100.5, '◀ 机头 (-X)                                            机尾 (+X) ▶', 2.4)

    x, y, w, h = _TABLE_BOX
    _table_header(dw, _TABLE_BOX, '分区索引 · 详见对应定位图',
                   '区   部件        件数   装配序   定位图')
    for i, z in enumerate(pl['zones']):
        yy = y + 17.6 + i * 6.2
        dw.text(x + 2, yy, z['zone'], 2.6)
        dw.text(x + 10, yy, z['name'], 2.4)
        dw.text(x + 38, yy, '%d' % z['count'], 2.4, 'end')
        dw.text(x + 50, yy, '%d' % z['seq'], 2.4, 'end')
        dw.text(x + w - 2, yy, '%s %s' % (z['zone'], z['name']), 2.2, 'end')
    dw.line(x + 1, y + h - 13, x + w - 1, y + h - 13, 'frame')
    dw.text(x + 2, y + h - 9.4, '装配顺序: ' + ' → '.join('%s %s' %
            (z['zone'], z['name']) for z in pl['zones'][:4]), 2.2)
    dw.text(x + 2, y + h - 5.2, '编号气泡 = 零件编号; 对照「装配位置表」查坐标', 2.2)
    _frame(dw, '全机分区总览 · 装配定位', design.get('name', ''),
           scale_label(min(t[0] for t in trans.values())), 'LOC-OVERVIEW')
    dw.text(12, 169.5, pl['origin_note'][:96], 2.3)
    return dw, {'name': '全机分区总览', 'scale': min(t[0] for t in trans.values()),
                'kind': '分区总览', 'count': len(pl['zones']),
                'view_lines': {v: len(segs[v][0]) for v in ('top', 'side')}}


def generate_location_drawings(design, cad, pl):
    """生成全部分区定位图, 返回 {图纸名: 图纸数据}"""
    out = {}
    dw, meta = make_overview_drawing(pl, cad, design)
    out['00 全机分区总览'] = {'svg': dw.to_svg(), 'dxf': dw.to_dxf(),
                             'drawing': dw, 'meta': meta}
    i = 1
    for g in GROUP_ORDER:
        if not pl['by_group'][g]:
            continue
        i += 1
        z = ZONE_LETTERS[g]
        key = '%02d %s %s 定位图' % (i, z, GROUPS[g][0])
        dw, meta = make_zone_drawing(g, pl, cad, design)
        out[key] = {'svg': dw.to_svg(), 'dxf': dw.to_dxf(),
                    'drawing': dw, 'meta': meta}
    return out


# ============================================================ 批量生成与导出
def generate_drawings(design, cad, include_assembly=True, names=None):
    """生成全部图纸, 返回 {图纸名: {'svg':str, 'dxf':bytes, 'svg_file':..., 'meta':...}}"""
    out = {}
    if include_assembly:
        dw, meta = make_assembly_drawing(design, cad)
        out['总装图'] = {'svg': dw.to_svg(), 'dxf': dw.to_dxf(),
                         'drawing': dw, 'meta': meta}
    keys = names if names is not None else sorted(k for k in cad['parts']
                                                   if not k.startswith('_'))
    for k in keys:
        if k not in cad['parts']:
            continue
        dw, meta = make_part_drawing(k, cad['parts'][k], cad['info'].get(k, {}),
                                     design, cad['summary'])
        out[k] = {'svg': dw.to_svg(), 'dxf': dw.to_dxf(),
                  'drawing': dw, 'meta': meta}
    return out


def save_drawings(drawings, out_dir, formats=('svg', 'dxf'), names=None):
    """把图纸写到目录, 返回 (文件数, 路径列表)"""
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    keys = names if names is not None else list(drawings.keys())
    for k in keys:
        d = drawings.get(k)
        if not d:
            continue
        safe = _safe_name(k)
        if 'svg' in formats:
            p = os.path.join(out_dir, safe + '.svg')
            with open(p, 'w', encoding='utf-8') as f:
                f.write(d['svg'])
            paths.append(p)
        if 'dxf' in formats:
            p = os.path.join(out_dir, safe + '.dxf')
            with open(p, 'wb') as f:
                f.write(d['dxf'])
            paths.append(p)
    return len(paths), paths


def _safe_name(s):
    bad = '\\/:*?"<>|'
    return ''.join(('_' if c in bad else c) for c in s)
