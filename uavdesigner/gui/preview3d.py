# -*- coding: utf-8 -*-
"""
三维预览控件 (纯 Tkinter Canvas, 无第三方依赖)
==============================================
用画家算法 (按深度排序后逐面绘制) 渲染低面数整机模型。
支持鼠标拖拽旋转、滚轮缩放、视图预设。

坐标约定 (飞机坐标系): X 向后, Y 向右, Z 向上。
"""

import math
import tkinter as tk

# 各部件配色
PART_COLORS = {
    'wing': (74, 144, 226),
    'htail': (86, 176, 140),
    'vtail': (86, 176, 140),
    'fuselage': (150, 160, 172),
    'prop': (232, 160, 60),
    'gear': (110, 118, 130),
}


def _shade(color, k):
    k = max(0.25, min(1.25, k))
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(c * k))) for c in color)


def _group_of(name):
    for key in PART_COLORS:
        if name.startswith(key):
            return key
    return 'fuselage'


class Preview3D(tk.Canvas):
    """低面数三角网格交互式预览"""

    def __init__(self, master, **kw):
        kw.setdefault('bg', '#f4f6f8')
        kw.setdefault('highlightthickness', 0)
        super().__init__(master, **kw)
        self.meshes = {}          # name -> Mesh
        self.tris = []            # [(p0, p1, p2, group)]  已展开的三角形
        self.yaw = -140.0
        self.pitch = 22.0
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self._drag = None
        self._center = (0.0, 0.0, 0.0)
        self._radius = 1.0

        self.bind('<ButtonPress-1>', self._on_press)
        self.bind('<B1-Motion>', self._on_drag)
        self.bind('<ButtonRelease-1>', self._on_release)
        self.bind('<MouseWheel>', self._on_wheel)
        self.bind('<ButtonPress-2>', self._on_press)
        self.bind('<B2-Motion>', self._on_pan)
        self.bind('<Configure>', lambda e: self.redraw())
        self.bind('<Double-Button-1>', lambda e: self.reset_view())

    # ------------------------------------------------------------ 数据
    def set_meshes(self, meshes):
        """meshes: dict {name: Mesh}"""
        self.meshes = dict(meshes or {})
        self.tris = []
        xs, ys, zs = [], [], []
        for name, m in self.meshes.items():
            grp = _group_of(name)
            for (a, b, c) in m.faces:
                self.tris.append((m.verts[a], m.verts[b], m.verts[c], grp))
            for p in m.verts:
                xs.append(p[0]); ys.append(p[1]); zs.append(p[2])
        if xs:
            self._center = ((min(xs) + max(xs)) / 2.0,
                            (min(ys) + max(ys)) / 2.0,
                            (min(zs) + max(zs)) / 2.0)
            self._radius = max(max(xs) - min(xs), max(ys) - min(ys),
                               max(zs) - min(zs), 1.0) / 2.0
        else:
            self._center = (0.0, 0.0, 0.0)
            self._radius = 1.0
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.redraw()

    def clear(self):
        self.set_meshes({})

    # ------------------------------------------------------------ 视图
    def reset_view(self):
        self.yaw, self.pitch, self.zoom = -140.0, 22.0, 1.0
        self.pan = [0.0, 0.0]
        self.redraw()

    def set_view(self, name):
        presets = {
            'iso': (-140.0, 22.0), 'top': (-90.0, 89.9), 'bottom': (-90.0, -89.9),
            'side': (180.0, 0.0), 'front': (-90.0, 0.0), 'rear': (90.0, 0.0),
        }
        self.yaw, self.pitch = presets.get(name, presets['iso'])
        self.redraw()

    def _on_press(self, e):
        self._drag = (e.x, e.y)

    def _on_drag(self, e):
        if not self._drag:
            return
        dx, dy = e.x - self._drag[0], e.y - self._drag[1]
        self._drag = (e.x, e.y)
        self.yaw += dx * 0.5
        self.pitch = max(-89.9, min(89.9, self.pitch + dy * 0.5))
        self.redraw()

    def _on_release(self, e):
        self._drag = None

    def _on_pan(self, e):
        if not self._drag:
            return
        self.pan[0] += e.x - self._drag[0]
        self.pan[1] += e.y - self._drag[1]
        self._drag = (e.x, e.y)
        self.redraw()

    def _on_wheel(self, e):
        f = 1.12 if e.delta > 0 else 1 / 1.12
        self.zoom = max(0.2, min(12.0, self.zoom * f))
        self.redraw()

    # ------------------------------------------------------------ 渲染
    def redraw(self):
        self.delete('all')
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 2 or h <= 2:
            return
        if not self.tris:
            self.create_text(w / 2, h / 2, text='尚无模型\n请先在"设计输入"页点击"生成设计"',
                             fill='#8a93a0', font=('Microsoft YaHe UI', 11),
                             justify='center')
            return

        cy, sy = math.cos(math.radians(self.yaw)), math.sin(math.radians(self.yaw))
        cp, sp = math.cos(math.radians(self.pitch)), math.sin(math.radians(self.pitch))
        scale = min(w, h) * 0.42 / self._radius * self.zoom
        cx0, cy0, cz0 = self._center
        ox = w / 2 + self.pan[0]
        oy = h / 2 + self.pan[1]

        # 光照方向 (视图空间)
        light = (0.35, 0.45, 0.82)
        ln = math.sqrt(sum(c * c for c in light))
        light = tuple(c / ln for c in light)

        items = []
        for (p0, p1, p2, grp) in self.tris:
            pr = []
            for p in (p0, p1, p2):
                x, y, z = p[0] - cx0, p[1] - cy0, p[2] - cz0
                # 绕 Z 轴 (yaw)
                x1 = x * cy - y * sy
                y1 = x * sy + y * cy
                # 绕 X 轴 (pitch)
                y2 = y1 * cp - z * sp
                z2 = y1 * sp + z * cp
                pr.append((x1, y2, z2))
            # 面法向
            ux, uy, uz = pr[1][0] - pr[0][0], pr[1][1] - pr[0][1], pr[1][2] - pr[0][2]
            vx, vy, vz = pr[2][0] - pr[0][0], pr[2][1] - pr[0][1], pr[2][2] - pr[0][2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            nl = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nl < 1e-9:
                continue
            nx, ny, nz = nx / nl, ny / nl, nz / nl
            if nz < 0:                      # 背面
                continue
            k = 0.42 + 0.72 * max(0.0, nx * light[0] + ny * light[1] + nz * light[2])
            depth = (pr[0][2] + pr[1][2] + pr[2][2]) / 3.0
            col = _shade(PART_COLORS[grp], k)
            pts = [(ox + q[0] * scale, oy - q[1] * scale) for q in pr]
            items.append((depth, pts, col))

        items.sort(key=lambda t: t[0])
        for _, pts, col in items:
            self.create_polygon(pts[0][0], pts[0][1], pts[1][0], pts[1][1],
                                pts[2][0], pts[2][1], fill=col, outline=col)
        self.create_text(10, 8, anchor='nw',
                         text='三角形 %d  |  左键拖拽旋转  滚轮缩放  中键平移  双击复位'
                              % len(items),
                         fill='#6b7480', font=('Microsoft YaHe UI', 8))
