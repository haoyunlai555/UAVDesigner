# -*- coding: utf-8 -*-
"""
电动固定翼无人机设计系统 —— 图形界面
=====================================
全部设计决策由规则与公式给出 (无 AI)。界面只负责收集输入、展示推导过程、
导出模型与清单, 以及维护故障知识库。
"""

import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import ttk, filedialog, messagebox

from ..core.design import design_aircraft, normalize_requirements
from ..core.faults import (FaultKnowledgeBase, list_failure_modes,
                           get_failure_mode, CONSTRAINT_REGISTRY)
from ..core.cad.aircraft import generate_all_parts, build_preview_mesh
from ..core.cad.drawing import (generate_drawings, generate_location_drawings,
                                save_drawings)
from ..core.cad.assembly import (build_placement, placement_to_csv,
                                placement_to_text)
from ..core.bom import build_bom, bom_to_csv, bom_to_text
from ..core.examples import (REFERENCE_AIRCRAFT, CLASS_DEFS, class_statistics,
                             list_classes)
from ..core.airfoil import list_airfoils
from ..core.propulsion import (list_materials, list_motors, list_props,
                               list_batteries, SERVO_DB, ESC_DB, CARBON_TUBE_DB)
from .preview3d import Preview3D

APP_NAME = '电动固定翼无人机设计系统'
APP_VER = '1.0'

if getattr(sys, 'frozen', False):
    # PyInstaller 单文件模式: 资源解压到 _MEIPASS
    BASE_DIR = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(sys.executable)),
                            'uavdesigner')
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
KB_PATH = os.path.join(DATA_DIR, 'fault_kb.json')

FONT = ('Microsoft YaHe UI', 10)
FONT_S = ('Microsoft YaHe UI', 9)
FONT_B = ('Microsoft YaHe UI', 10, 'bold')
FONT_H = ('Microsoft YaHe UI', 13, 'bold')
FONT_M = ('Consolas', 9)

C_BG = '#f4f6f8'
C_PANEL = '#ffffff'
C_LINE = '#dfe3e8'
C_TEXT = '#1f2933'
C_SUB = '#6b7480'
C_ACCENT = '#2f6fd0'
C_OK = '#1a7f4b'
C_WARN = '#b26a00'
C_BAD = '#c0392b'


def _app_dir():
    """用户数据目录 (打包为 exe 后不能写安装目录)"""
    if getattr(sys, 'frozen', False):
        base = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')),
                            'UAVDesigner')
    else:
        base = os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), 'uavdesigner', 'data')
    os.makedirs(base, exist_ok=True)
    return base


def _kb_path():
    p = os.path.join(_app_dir(), 'fault_kb.json')
    if not os.path.exists(p):
        seed = os.path.join(DATA_DIR, 'fault_kb.json')
        if os.path.exists(seed):
            try:
                import shutil
                shutil.copyfile(seed, p)
            except Exception:
                pass
    return p


# ============================================================ 小工具
class ScrollFrame(ttk.Frame):
    """可垂直滚动的容器"""

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        self.canvas = tk.Canvas(self, bg=C_BG, highlightthickness=0)
        self.vsb = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.vsb.pack(side='right', fill='y')
        self.inner.bind('<Configure>', self._on_inner)
        self.canvas.bind('<Configure>', self._on_canvas)
        for w in (self.canvas, self.inner):
            w.bind('<MouseWheel>', self._on_wheel)

    def _on_inner(self, e):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def _on_canvas(self, e):
        self.canvas.itemconfigure(self._win, width=e.width)

    def _on_wheel(self, e):
        self.canvas.yview_scroll(int(-1 * (e.delta / 120)), 'units')


def make_tree(parent, columns, headings, widths, height=12, anchor='w'):
    fr = ttk.Frame(parent)
    tree = ttk.Treeview(fr, columns=columns, show='headings', height=height)
    for c, h, w in zip(columns, headings, widths):
        tree.heading(c, text=h)
        tree.column(c, width=w, anchor=anchor, stretch=True)
    vsb = ttk.Scrollbar(fr, orient='vertical', command=tree.yview)
    hsb = ttk.Scrollbar(fr, orient='horizontal', command=tree.xview)
    tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
    tree.grid(row=0, column=0, sticky='nsew')
    vsb.grid(row=0, column=1, sticky='ns')
    hsb.grid(row=1, column=0, sticky='ew')
    fr.rowconfigure(0, weight=1)
    fr.columnconfigure(0, weight=1)
    return fr, tree


def kv_table(parent, rows, title=None):
    """把 [(k, v), ...] 渲染成两列表格"""
    fr = ttk.Frame(parent)
    r0 = 0
    if title:
        ttk.Label(fr, text=title, font=FONT_B).grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 4))
        r0 = 1
    for i, (k, v) in enumerate(rows):
        ttk.Label(fr, text=str(k), foreground=C_SUB, font=FONT_S).grid(
            row=i + r0, column=0, sticky='w', padx=(0, 14), pady=1)
        ttk.Label(fr, text=str(v), font=FONT_S, wraplength=520,
                  justify='left').grid(row=i + r0, column=1, sticky='w', pady=1)
    fr.columnconfigure(1, weight=1)
    return fr


# ============================================================ 主窗口
class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title('%s v%s' % (APP_NAME, APP_VER))
        self.geometry('1360x860')
        self.minsize(1100, 700)
        self.configure(bg=C_BG)
        try:
            self.iconbitmap(default='')
        except Exception:
            pass

        self.kb = FaultKnowledgeBase(_kb_path())
        self.design = None
        self.cad = None
        self.bom = None
        self.drawings = None
        self.placement = None
        self.out_dir = None
        self._q = queue.Queue()
        self._busy = False

        self._style()
        self._build_header()
        self._build_status()
        self._build_notebook()
        self._load_defaults()
        self.protocol('WM_DELETE_WINDOW', self._on_close)

    # ------------------------------------------------------------ 样式
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use('clam')
        except Exception:
            pass
        st.configure('.', font=FONT, background=C_BG, foreground=C_TEXT)
        st.configure('TFrame', background=C_BG)
        st.configure('Panel.TFrame', background=C_PANEL, relief='flat')
        st.configure('TLabel', background=C_BG, foreground=C_TEXT)
        st.configure('Panel.TLabel', background=C_PANEL)
        st.configure('TCheckbutton', background=C_BG)
        st.configure('TNotebook', background=C_BG, borderwidth=0)
        st.configure('TNotebook.Tab', padding=(14, 7), font=FONT)
        st.map('TNotebook.Tab', background=[('selected', C_PANEL)],
               foreground=[('selected', C_ACCENT)])
        st.configure('Accent.TButton', font=FONT_B, padding=(18, 8),
                     background=C_ACCENT, foreground='#ffffff')
        st.map('Accent.TButton', background=[('active', '#245bb0')])
        st.configure('Treeview', font=FONT_S, rowheight=22, background=C_PANEL,
                     fieldbackground=C_PANEL)
        st.configure('Treeview.Heading', font=FONT_S)
        st.configure('TLabelframe', background=C_BG, bordercolor=C_LINE)
        st.configure('TLabelframe.Label', background=C_BG, font=FONT_B,
                     foreground=C_TEXT)

    # ------------------------------------------------------------ 顶栏
    def _build_header(self):
        hd = tk.Frame(self, bg=C_PANEL, height=62)
        hd.pack(side='top', fill='x')
        hd.pack_propagate(False)
        tk.Frame(hd, bg=C_LINE, height=1).pack(side='bottom', fill='x')

        left = tk.Frame(hd, bg=C_PANEL)
        left.pack(side='left', padx=18, pady=8)
        tk.Label(left, text=APP_NAME, bg=C_PANEL, fg=C_TEXT,
                 font=('Microsoft YaHe UI', 15, 'bold')).pack(anchor='w')
        tk.Label(left, text='规则驱动 · 非 AI · 空气动力学与工程数据库推理',
                 bg=C_PANEL, fg=C_SUB, font=FONT_S).pack(anchor='w')

        right = tk.Frame(hd, bg=C_PANEL)
        right.pack(side='right', padx=18)
        self.btn_export = ttk.Button(right, text='导出全部 (STL + 清单 + 报告)',
                                     command=self.export_all, state='disabled')
        self.btn_export.pack(side='right', padx=(8, 0))
        self.btn_gen = ttk.Button(right, text='生成设计', style='Accent.TButton',
                                  command=self.generate)
        self.btn_gen.pack(side='right')

        self.lbl_kb = tk.Label(hd, text='', bg=C_PANEL, fg=C_SUB, font=FONT_S)
        self.lbl_kb.pack(side='right', padx=18)
        self._refresh_kb_label()

    def _refresh_kb_label(self):
        s = self.kb.stats()
        self.lbl_kb.config(
            text='故障知识库: %d 条故障 · %d 条生效约束 · %d 种失效模式'
                 % (s['total_faults'], s['active_constraints'], s['failure_modes']))

    def _build_status(self):
        sb = tk.Frame(self, bg=C_PANEL, height=28)
        sb.pack(side='bottom', fill='x')
        sb.pack_propagate(False)
        tk.Frame(sb, bg=C_LINE, height=1).pack(side='top', fill='x')
        self.lbl_status = tk.Label(sb, text='就绪。请选择量级后点击"生成设计"。',
                                   bg=C_PANEL, fg=C_SUB, font=FONT_S, anchor='w')
        self.lbl_status.pack(side='left', padx=14)
        self.pbar = ttk.Progressbar(sb, length=220, mode='determinate')
        self.pbar.pack(side='right', padx=14, pady=5)

    def status(self, text, f=None):
        self.lbl_status.config(text=text)
        if f is not None:
            self.pbar['value'] = max(0.0, min(1.0, f)) * 100

    # ------------------------------------------------------------ 页签
    def _build_notebook(self):
        self.nb = ttk.Notebook(self)
        self.nb.pack(side='top', fill='both', expand=True, padx=10, pady=(10, 6))
        self.tab_input = ttk.Frame(self.nb)
        self.tab_result = ttk.Frame(self.nb)
        self.tab_trace = ttk.Frame(self.nb)
        self.tab_3d = ttk.Frame(self.nb)
        self.tab_parts = ttk.Frame(self.nb)
        self.tab_dwg = ttk.Frame(self.nb)
        self.tab_place = ttk.Frame(self.nb)
        self.tab_bom = ttk.Frame(self.nb)
        self.tab_fault = ttk.Frame(self.nb)
        self.tab_db = ttk.Frame(self.nb)
        for w, t in ((self.tab_input, '设计输入'), (self.tab_result, '设计结果'),
                     (self.tab_trace, '推理链'), (self.tab_3d, '三维预览'),
                     (self.tab_parts, '打印零件'), (self.tab_dwg, '装配图纸'),
                     (self.tab_place, '装配位置'), (self.tab_bom, '材料清单'),
                     (self.tab_fault, '故障知识库'), (self.tab_db, '数据库')):
            self.nb.add(w, text=t)
        self._build_input_tab()
        self._build_result_tab()
        self._build_trace_tab()
        self._build_3d_tab()
        self._build_parts_tab()
        self._build_dwg_tab()
        self._build_place_tab()
        self._build_bom_tab()
        self._build_fault_tab()
        self._build_db_tab()

    # ============================================================ 输入页
    def _build_input_tab(self):
        sf = ScrollFrame(self.tab_input)
        sf.pack(fill='both', expand=True)
        root = sf.inner

        # ---- 量级选择
        box = ttk.LabelFrame(root, text='① 选择量级 (必选)')
        box.pack(fill='x', padx=12, pady=(12, 8))
        self.var_cls = tk.StringVar(value='small')
        self.cls_desc = {}
        cards = tk.Frame(box, bg=C_BG)
        cards.pack(fill='x', padx=8, pady=8)
        for i, c in enumerate(list_classes()):
            f = tk.Frame(cards, bg=C_PANEL, highlightbackground=C_LINE,
                         highlightthickness=1, padx=14, pady=10)
            f.grid(row=0, column=i, sticky='nsew', padx=6)
            cards.columnconfigure(i, weight=1)
            rb = ttk.Radiobutton(f, text='%s  (%s)' % (c['name'], c['name_en']),
                                 value=c['id'], variable=self.var_cls,
                                 command=self._on_class_change)
            rb.pack(anchor='w')
            lo, hi = c['mtow_range']
            pl, ph = c['payload_range']
            tk.Label(f, text='起飞总重 %.1f ~ %.0f kg\n载荷 %.1f ~ %.0f kg\n%s' %
                     (lo, hi, pl, ph, c['description']),
                     bg=C_PANEL, fg=C_SUB, font=FONT_S, justify='left',
                     wraplength=290).pack(anchor='w', pady=(6, 0))
            self.cls_desc[c['id']] = f

        # ---- 三栏参数
        cols = tk.Frame(root, bg=C_BG)
        cols.pack(fill='x', padx=12, pady=4)
        for i in range(3):
            cols.columnconfigure(i, weight=1)

        self.v = {}
        self._build_perf_panel(cols, 0)
        self._build_config_panel(cols, 1)
        self._build_print_panel(cols, 2)

        # ---- 特别要求
        box2 = ttk.LabelFrame(root, text='④ 特别要求 (可选, 自由文本)')
        box2.pack(fill='x', padx=12, pady=8)
        self.txt_special = tk.Text(box2, height=3, font=FONT, wrap='word',
                                   relief='solid', bd=1, bg=C_PANEL)
        self.txt_special.pack(fill='x', padx=8, pady=8)
        self.txt_special.insert('1.0', '例: 需要机腹挂载 2 kg 相机; 巡航速度不低于 18 m/s; '
                                       '起降场地为草地; 希望用 220 mm 打印机分段打印。')
        self.txt_special.config(fg=C_SUB)
        self.txt_special.bind('<FocusIn>', self._special_focus_in)
        self.txt_special.bind('<FocusOut>', self._special_focus_out)
        self._special_is_hint = True

        # ---- 参考机型
        box3 = ttk.LabelFrame(root, text='本量级参考机型 (设计推理的经验锚点)')
        box3.pack(fill='both', expand=True, padx=12, pady=(4, 12))
        fr, self.tree_ref = make_tree(
            box3, ('name', 'mtow', 'span', 'ar', 'wl', 'cruise', 'stall', 'ld',
                   'endurance', 'layout'),
            ('机型', '总重 kg', '翼展 m', '展弦比', '翼载荷 N/m²', '巡航 m/s',
             '失速 m/s', 'L/D', '续航 h', '布局'),
            (190, 70, 70, 60, 90, 70, 70, 55, 60, 80), height=10, anchor='center')
        fr.pack(fill='both', expand=True, padx=8, pady=8)
        self.tree_ref.column('name', anchor='w')
        self._fill_ref()

    def _special_focus_in(self, e):
        if self._special_is_hint:
            self.txt_special.delete('1.0', 'end')
            self.txt_special.config(fg=C_TEXT)
            self._special_is_hint = False

    def _special_focus_out(self, e):
        if not self.txt_special.get('1.0', 'end').strip():
            self.txt_special.insert('1.0', '例: 需要机腹挂载 2 kg 相机; 巡航速度不低于 18 m/s; '
                                           '起降场地为草地; 希望用 220 mm 打印机分段打印。')
            self.txt_special.config(fg=C_SUB)
            self._special_is_hint = True

    def _field(self, parent, row, label, var, unit='', width=12, tip=''):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w',
                                           padx=(10, 6), pady=4)
        e = ttk.Entry(parent, textvariable=var, width=width, font=FONT)
        e.grid(row=row, column=1, sticky='we', padx=(0, 4), pady=4)
        if unit:
            ttk.Label(parent, text=unit, foreground=C_SUB,
                      font=FONT_S).grid(row=row, column=2, sticky='w', pady=4)
        if tip:
            _ToolTip(e, tip)
        return e

    def _combo(self, parent, row, label, var, values, width=14, tip=''):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w',
                                           padx=(10, 6), pady=4)
        cb = ttk.Combobox(parent, textvariable=var, values=values, width=width,
                          state='readonly', font=FONT)
        cb.grid(row=row, column=1, columnspan=2, sticky='we', padx=(0, 10), pady=4)
        if tip:
            _ToolTip(cb, tip)
        return cb

    def _build_perf_panel(self, parent, col):
        box = ttk.LabelFrame(parent, text='② 性能指标 (留空 = 由量级统计自动取值)')
        box.grid(row=0, column=col, sticky='nsew', padx=6, pady=4)
        p = ttk.Frame(box)
        p.pack(fill='both', expand=True)
        p.columnconfigure(1, weight=1)
        self.v['payload_kg'] = tk.StringVar()
        self.v['endurance_h'] = tk.StringVar()
        self.v['cruise_ms'] = tk.StringVar()
        self.v['stall_ms'] = tk.StringVar()
        self.v['altitude_m'] = tk.StringVar(value='0')
        self.v['max_span_m'] = tk.StringVar()
        self.v['max_mtow_kg'] = tk.StringVar()
        self._field(p, 0, '有效载荷', self.v['payload_kg'], 'kg',
                    tip='任务载荷 (相机/传感器等) 质量')
        self._field(p, 1, '续航时间', self.v['endurance_h'], 'h',
                    tip='留空则按量级统计中低位取值')
        self._field(p, 2, '巡航速度', self.v['cruise_ms'], 'm/s',
                    tip='留空则由翼载荷与设计升力系数反推')
        self._field(p, 3, '失速速度上限', self.v['stall_ms'], 'm/s',
                    tip='决定机翼面积下限')
        self._field(p, 4, '飞行高度', self.v['altitude_m'], 'm',
                    tip='ISA 标准大气, 影响空气密度与雷诺数')
        self._field(p, 5, '翼展上限', self.v['max_span_m'], 'm',
                    tip='受存放/运输/跑道宽度限制时填写')
        self._field(p, 6, '总重上限', self.v['max_mtow_kg'], 'kg',
                    tip='法规或起飞方式限制时填写')

    def _build_config_panel(self, parent, col):
        box = ttk.LabelFrame(parent, text='③ 构型与优先级')
        box.grid(row=0, column=col, sticky='nsew', padx=6, pady=4)
        p = ttk.Frame(box)
        p.pack(fill='both', expand=True)
        p.columnconfigure(1, weight=1)
        self.v['layout'] = tk.StringVar(value='conventional')
        self.v['prop_position'] = tk.StringVar(value='tractor')
        self.v['wing_config'] = tk.StringVar(value='high')
        self.v['priority'] = tk.StringVar(value='general')
        self.v['launch'] = tk.StringVar(value='')
        self.v['landing_gear'] = tk.StringVar(value='')
        self.v['load_factor'] = tk.StringVar(value='3.8')
        self._combo(p, 0, '气动布局', self.v['layout'],
                    ['conventional', 'flyingwing', 'canard'],
                    tip='conventional 常规尾翼 / flyingwing 飞翼 / canard 鸭式')
        self._combo(p, 1, '螺旋桨位置', self.v['prop_position'],
                    ['tractor', 'pusher'],
                    tip='tractor 拉进式 / pusher 推进式')
        self._combo(p, 2, '机翼位置', self.v['wing_config'],
                    ['high', 'mid', 'low'],
                    tip='high 上单翼 / mid 中单翼 / low 下单翼')
        self._combo(p, 3, '设计优先级', self.v['priority'],
                    ['general', 'endurance', 'speed', 'payload', 'stol'],
                    tip='决定展弦比、翼载荷、设计升力系数与静稳定裕度的取点')
        self._combo(p, 4, '起飞方式', self.v['launch'],
                    ['', '手抛', '弹射', '滑跑', '弹射/滑跑'],
                    tip='留空按量级默认')
        self._combo(p, 5, '起落架', self.v['landing_gear'],
                    ['', '无', '滑橇式', '轮式'],
                    tip='留空按量级默认; 选"无"时机腹着陆, 螺旋桨须完全落在机身直径内')
        self._field(p, 6, '设计过载 n', self.v['load_factor'], '',
                    tip='机动/阵风过载系数, 用于翼根弯矩与舵面铰链力矩')
        self.var_cost_saving = tk.BooleanVar(value=True)
        ttk.Checkbutton(p, text='节约成本 (默认开启)',
                        variable=self.var_cost_saving).grid(
            row=7, column=0, columnspan=3, sticky='w', padx=10, pady=(8, 2))
        ttk.Label(p, text='按显式成本规则: 组件选型计入价格、清单剔除备件与可选航电;\n'
                  '气动/结构/力矩/故障规避硬约束与安全底线不降低。',
                  foreground=C_SUB, font=FONT_S, justify='left').grid(
            row=8, column=0, columnspan=3, sticky='w', padx=10, pady=(0, 8))

    def _build_print_panel(self, parent, col):
        box = ttk.LabelFrame(parent, text='⑤ 材料与 3D 打印')
        box.grid(row=0, column=col, sticky='nsew', padx=6, pady=4)
        p = ttk.Frame(box)
        p.pack(fill='both', expand=True)
        p.columnconfigure(1, weight=1)
        mats = [m['id'] for m in list_materials()]
        self.v['material_id'] = tk.StringVar(value='LW-PLA')
        self.v['frame_material_id'] = tk.StringVar(value='PETG')
        self.v['structure_mode'] = tk.StringVar(value='shell')
        self.v['wall_mm'] = tk.StringVar()
        self.v['infill'] = tk.StringVar(value='0.25')
        self.v['rib_spacing_m'] = tk.StringVar()
        self.v['bed_x'] = tk.StringVar()
        self.v['bed_y'] = tk.StringVar()
        self.v['bed_z'] = tk.StringVar()
        self._combo(p, 0, '蒙皮材料', self.v['material_id'], mats,
                    tip='机翼/机身/尾翼蒙皮。LW-PLA 发泡材料最轻, 适合大展弦比')
        self._combo(p, 1, '骨架材料', self.v['frame_material_id'], mats,
                    tip='电机座/舵机座/起落架等承力件')
        self._combo(p, 2, '结构形式', self.v['structure_mode'], ['shell', 'solid'],
                    tip='shell 空心壳体+肋板 (推荐) / solid 实心填充')
        self._field(p, 3, '打印壁厚', self.v['wall_mm'], 'mm',
                    tip='留空按量级默认 (小 0.8 / 中 1.0 / 大 1.2 mm)')
        self._field(p, 4, '填充率', self.v['infill'], '',
                    tip='仅 solid 模式使用')
        self._field(p, 5, '肋板间距', self.v['rib_spacing_m'], 'm',
                    tip='留空 = 按弦长自动 (0.35 倍弦长)')
        row = ttk.Frame(p)
        row.grid(row=6, column=0, columnspan=3, sticky='we', padx=10, pady=4)
        ttk.Label(row, text='打印平台').pack(side='left', padx=(0, 6))
        for key, lab in (('bed_x', 'X'), ('bed_y', 'Y'), ('bed_z', 'Z')):
            ttk.Label(row, text=lab, foreground=C_SUB, font=FONT_S).pack(side='left')
            ttk.Entry(row, textvariable=self.v[key], width=6,
                      font=FONT).pack(side='left', padx=(2, 8))
        ttk.Label(row, text='mm', foreground=C_SUB, font=FONT_S).pack(side='left')
        ttk.Label(p, text='留空按量级默认 (小 220×220×250 / 中 300³ / 大 400³)',
                  foreground=C_SUB, font=FONT_S).grid(
            row=7, column=0, columnspan=3, sticky='w', padx=10, pady=(0, 8))

    def _load_defaults(self):
        self._on_class_change()

    def _on_class_change(self):
        cid = self.var_cls.get()
        cls = CLASS_DEFS[cid]
        for k, f in self.cls_desc.items():
            f.config(highlightbackground=C_ACCENT if k == cid else C_LINE,
                     highlightthickness=2 if k == cid else 1)
        for key in ('payload_kg', 'endurance_h', 'cruise_ms', 'stall_ms',
                    'max_span_m', 'max_mtow_kg', 'wall_mm', 'rib_spacing_m'):
            self.v[key].set('')
        bx, by, bz = cls['print_bed_mm']
        self.v['bed_x'].set(str(bx))
        self.v['bed_y'].set(str(by))
        self.v['bed_z'].set(str(bz))
        self.v['launch'].set(cls['launch_default'])
        self.v['landing_gear'].set({'small': '无', 'medium': '滑橇式',
                                    'large': '轮式'}[cid])
        self.v['layout'].set('conventional')
        self.v['prop_position'].set('tractor')
        self.v['wing_config'].set('high')
        self.v['priority'].set('general')
        self._fill_ref()

    def _fill_ref(self):
        for i in self.tree_ref.get_children():
            self.tree_ref.delete(i)
        cid = self.var_cls.get()
        for r in REFERENCE_AIRCRAFT:
            if r['cls'] != cid:
                continue
            self.tree_ref.insert('', 'end', values=(
                r['name'], '%.2f' % r['mtow_kg'], '%.2f' % r['span_m'],
                '%.1f' % r['ar'], '%.0f' % r['wing_loading'],
                '%.0f' % r['cruise_ms'], '%.1f' % r['stall_ms'],
                '%.1f' % r['ld'], '%.2f' % r['endurance_h'], r['layout']))
        st = class_statistics(cid)
        self.status('已选择「%s」量级: 参考机型 %d 架, 翼载荷中位 %.0f N/m², '
                    '展弦比中位 %.1f, 升阻比中位 %.1f'
                    % (CLASS_DEFS[cid]['name'], st.get('_count', 0),
                       st['wing_loading']['median'], st['ar']['median'],
                       st['ld']['median']))

    # ------------------------------------------------------------ 收集输入
    def collect_requirements(self):
        req = {'cls': self.var_cls.get(),
               'cost_saving': bool(self.var_cost_saving.get())}
        for key in ('payload_kg', 'endurance_h', 'cruise_ms', 'stall_ms',
                    'altitude_m', 'max_span_m', 'max_mtow_kg', 'load_factor',
                    'wall_mm', 'infill', 'rib_spacing_m'):
            s = self.v[key].get().strip()
            if s:
                try:
                    req[key] = float(s)
                except ValueError:
                    raise ValueError('「%s」需要填写数字, 当前为 "%s"' % (key, s))
        for key in ('layout', 'prop_position', 'wing_config', 'priority',
                    'launch', 'landing_gear', 'material_id', 'frame_material_id',
                    'structure_mode'):
            s = self.v[key].get().strip()
            if s:
                req[key] = s
        try:
            bx = float(self.v['bed_x'].get() or 220)
            by = float(self.v['bed_y'].get() or 220)
            bz = float(self.v['bed_z'].get() or 250)
        except ValueError:
            raise ValueError('打印平台尺寸需要填写数字')
        req['bed_mm'] = (bx, by, bz)
        if not self._special_is_hint:
            sp = self.txt_special.get('1.0', 'end').strip()
            if sp:
                req['special'] = sp
        return req

    # ============================================================ 生成
    def generate(self):
        if self._busy:
            return
        try:
            req = self.collect_requirements()
        except ValueError as e:
            messagebox.showerror('输入有误', str(e))
            return
        self._busy = True
        self.btn_gen.config(state='disabled')
        self.status('正在推导设计…', 0.0)
        t = threading.Thread(target=self._worker, args=(req,), daemon=True)
        t.start()
        self.after(80, self._poll)

    def _worker(self, req):
        try:
            self._q.put(('prog', ('需求归一化与量级统计', 0.05)))
            d = design_aircraft(req, self.kb,
                                progress=lambda n, f: self._q.put(('prog', (n, f))))
            self._q.put(('prog', ('生成三维模型', 0.86)))
            meshes = build_preview_mesh(d)
            self._q.put(('prog', ('生成可打印零件', 0.90)))
            cad = generate_all_parts(d, None)
            self._q.put(('prog', ('生成材料清单', 0.96)))
            bom = build_bom(d, cad)
            self._q.put(('done', (d, cad, bom, meshes)))
        except Exception as ex:
            import traceback
            self._q.put(('err', (str(ex), traceback.format_exc())))

    def _poll(self):
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == 'prog':
                    self.status('正在推导: %s' % payload[0], payload[1])
                elif kind == 'done':
                    self._busy = False
                    self.btn_gen.config(state='normal')
                    self._on_design_done(*payload)
                    return
                elif kind == 'err':
                    self._busy = False
                    self.btn_gen.config(state='normal')
                    self.status('设计失败: %s' % payload[0])
                    messagebox.showerror('设计失败', payload[0])
                    self.nb.select(self.tab_trace)
                    self.txt_trace.config(state='normal')
                    self.txt_trace.delete('1.0', 'end')
                    self.txt_trace.insert('1.0', payload[1])
                    self.txt_trace.config(state='disabled')
                    return
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _on_design_done(self, d, cad, bom, meshes):
        self.design, self.cad, self.bom = d, cad, bom
        self.btn_export.config(state='normal')
        self._fill_result()
        self._fill_trace()
        self.preview.set_meshes(meshes)
        self._fill_parts()
        self._fill_dwg()
        self._fill_place()
        self._fill_bom()
        v = d['fault_check']['violations']
        if v:
            self.status('设计完成: %s  MTOW %.2f kg  翼展 %.2f m  —— 有 %d 项故障规避约束未满足, '
                        '请查看"设计结果"页' % (d['name'], d['mtow_kg'],
                                              d['wing']['span'], len(v)), 1.0)
        else:
            self.status('设计完成: %s  MTOW %.2f kg  翼展 %.2f m  —— 全部 %d 项故障规避约束通过'
                        % (d['name'], d['mtow_kg'], d['wing']['span'],
                           len(d['fault_check']['passed'])), 1.0)
        self.nb.select(self.tab_result)

    # ============================================================ 结果页
    def _build_result_tab(self):
        self.res_canvas = ScrollFrame(self.tab_result)
        self.res_canvas.pack(fill='both', expand=True)
        self.res_root = self.res_canvas.inner

    def _fill_result(self):
        d = self.design
        for w in self.res_root.winfo_children():
            w.destroy()
        root = self.res_root

        # 顶部概要
        top = tk.Frame(root, bg=C_PANEL, highlightbackground=C_LINE,
                       highlightthickness=1)
        top.pack(fill='x', padx=12, pady=(12, 8))
        tk.Label(top, text=d['name'], bg=C_PANEL, fg=C_TEXT,
                 font=FONT_H).pack(anchor='w', padx=16, pady=(14, 2))
        tk.Label(top, text='%s量级 · %s 布局 · %s 螺旋桨 · 生成于 %s · 迭代 %d 次收敛 (误差 %.2f%%)'
                 % (d['class_name'],
                    {'conventional': '常规尾翼', 'flyingwing': '飞翼',
                     'canard': '鸭式'}.get(d['requirements']['layout'], ''),
                    {'tractor': '拉进式', 'pusher': '推进式'}.get(
                        d['requirements']['prop_position'], ''),
                    d['generated_at'], d['iterations'], d['elapsed_s']),
                 bg=C_PANEL, fg=C_SUB, font=FONT_S).pack(anchor='w', padx=16)
        kpi = tk.Frame(top, bg=C_PANEL)
        kpi.pack(fill='x', padx=16, pady=(12, 14))
        pf = d['performance']
        items = [('起飞总重', '%.2f kg' % d['mtow_kg']),
                 ('翼展', '%.2f m' % d['wing']['span']),
                 ('机翼面积', '%.3f m²' % d['wing']['area']),
                 ('展弦比', '%.1f' % d['wing']['ar']),
                 ('失速速度', '%.1f m/s' % pf['v_stall']),
                 ('巡航速度', '%.1f m/s' % pf['v_cruise']),
                 ('最大速度', '%.1f m/s' % pf['v_max']),
                 ('爬升率', '%.1f m/s' % pf['climb_rate']),
                 ('续航', '%.2f h' % pf['endurance_h']),
                 ('航程', '%.0f km' % pf['range_km']),
                 ('最大升阻比', '%.1f' % d['aero']['ld_max']),
                 ('静稳定裕度', '%.1f%%' % (d['stability']['sm'] * 100))]
        for i, (k, v) in enumerate(items):
            c = tk.Frame(kpi, bg=C_PANEL)
            c.grid(row=i // 6, column=i % 6, sticky='w', padx=(0, 26), pady=4)
            tk.Label(c, text=k, bg=C_PANEL, fg=C_SUB, font=FONT_S).pack(anchor='w')
            tk.Label(c, text=v, bg=C_PANEL, fg=C_TEXT,
                     font=('Microsoft YaHe UI', 13, 'bold')).pack(anchor='w')

        # 故障规避校验
        fc = d['fault_check']
        box = ttk.LabelFrame(root, text='故障知识库规避校验 (来自历史试验故障的硬约束)')
        box.pack(fill='x', padx=12, pady=6)
        if fc['violations']:
            for x in fc['violations']:
                self._check_row(box, False, x)
        for x in fc['passed']:
            self._check_row(box, True, x)

        # 分栏详情
        grid = tk.Frame(root, bg=C_BG)
        grid.pack(fill='both', expand=True, padx=12, pady=6)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        w = d['wing']
        st = d['stability']
        pr = d['propulsion']
        sc = d['structure']
        sv = d['servos']
        mt = d['materials']

        kv_table(grid, [
            ('翼型', '%s  (相对厚度 %.0f%%, 弯度 %.1f%%)' %
             (w['airfoil']['name'], w['airfoil']['thickness'] * 100,
              w['airfoil']['camber'] * 100)),
            ('根弦 / 梢弦', '%.0f / %.0f mm  (根梢比 %.2f)' %
             (w['root_chord'] * 1000, w['tip_chord'] * 1000, w['taper'])),
            ('平均气动弦长 MAC', '%.0f mm' % (w['mac'] * 1000)),
            ('后掠 / 上反', '%.1f° / %.1f°' % (w['sweep_deg'], w['dihedral_deg'])),
            ('翼载荷', '%.1f N/m²  (%.1f kg/m²)' %
             (w['wing_loading'], d['mtow_kg'] / w['area'])),
            ('雷诺数 (巡航)', '%.0f' % w['reynolds']),
            ('巡航升力系数 CL', '%.3f  (CLmax %.2f)' %
             (pf['cl_cruise'], w['cl_max_3d'])),
            ('零升阻力 CD0', '%.5f  (奥斯瓦尔德 e = %.3f)' %
             (d['aero']['cd0'], d['aero']['e'])),
            ('机身', '长 %.0f mm × 直径 %.0f mm  (长细比 %.1f)' %
             (d['fuselage']['length'] * 1000, d['fuselage']['diameter'] * 1000,
              d['fuselage']['fineness'])),
            ('平尾 / 垂尾', '面积 %.3f / %.3f m², 展长 %.2f / %.2f m' %
             (d['tail']['S_h'], d['tail']['S_v'], d['tail']['span_h'],
              d['tail']['span_v'])),
            ('尾容量 V_h / V_v', '%.3f / %.4f' % (d['tail']['vh'], d['tail']['vv'])),
            ('尾力臂 l_h / l_v', '%.0f / %.0f mm' %
             (d['tail']['l_h'] * 1000, d['tail']['l_v'] * 1000)),
        ], '气动与几何').grid(row=0, column=0, sticky='nsew', padx=6, pady=6)

        kv_table(grid, [
            ('重心 / 中性点', '%.3f / %.3f MAC' % (st['x_cg'], st['x_np'])),
            ('静稳定裕度', '%.1f%%  (目标 %.1f%%)' %
             (st['sm'] * 100, st['sm_target'] * 100)),
            ('配平升降舵偏角', '%.1f°' % st['elevator_trim_deg']),
            ('电池安装位置', '距机头 %.0f mm' % (st['battery_x'] * 1000)),
            ('方向稳定性', '满足' if st['directional_ok'] else '不满足 (V_v 偏小)'),
            ('电机', '%s  KV=%d  %.0f W / %.0f A  %.0f g' %
             (pr['motor']['id'], pr['motor']['kv'], pr['motor']['max_power_w'],
              pr['motor']['max_current_a'], pr['motor']['mass_g'])),
            ('螺旋桨', '%s  直径 %.1f in  螺距 %.1f in  %d 叶  %.0f g' %
             (pr['prop']['id'], pr['prop']['diameter_in'], pr['prop']['pitch_in'],
              pr['prop']['blades'], pr['prop']['mass_g'])),
            ('静态工作点', '%.0f rpm  推力 %.2f N  电流 %.1f A' %
             (pr['static_rpm'], pr['static_thrust'], pr['static_current'])),
            ('巡航工作点', '%.0f rpm  油门 %.0f%%  电流 %.1f A  总效率 %.0f%%' %
             (pr['cruise_rpm'], pr['cruise_throttle'] * 100, pr['cruise_current'],
              pr['cruise_eta'] * 100)),
            ('推重比 / 功率载荷', '%.2f  /  %.0f W/kg' %
             (pr['thrust_to_weight'], pr['power_loading'])),
            ('电机 / 电池估算温度', '%.0f °C  /  %.0f °C' %
             (pr['motor_temp_c'], pr['battery_temp_c'])),
            ('电调', '%s  持续 %.0f A  支持 %dS' %
             (pr['esc']['id'], pr['esc']['cont_a'], pr['esc']['cells_max'])),
            ('电池', '%s  %.0f mAh  %.0f g  %.1f Wh' %
             (pr['battery']['id'], pr['battery']['capacity_mah'],
              pr['battery']['mass_g'],
              pr['battery']['capacity_mah'] / 1000.0 * pr['cells'] * 3.7)),
        ], '稳定性与动力').grid(row=0, column=1, sticky='nsew', padx=6, pady=6)

        kv_table(grid, [
            ('设计过载 n', '%.1f' % sc['n_limit']),
            ('翼根弯矩', '%.1f N·m' % sc['root_moment']),
            ('主梁', '%s × %d  (外径 %.0f / 内径 %.0f mm)' %
             (sc['spar']['id'], sc.get('spar_count', 1), sc['spar']['od_mm'],
              sc['spar']['id_mm'])),
            ('主梁挠度 / 应力', '%.2f%%  /  %.0f MPa' %
             (sc['deflection_ratio'] * 100, sc['stress_mpa'])),
            ('估计颤振速度', '%.1f m/s  (裕度 %.2f)' %
             (sc['flutter_speed'], sc['flutter_margin'])),
            ('舵机', '%s × %d  (扭矩 %.1f kg·cm, %.0f g)' %
             (sv['servo']['id'], sv['count'], sv['servo']['torque_kgcm'],
              sv['servo']['mass_g'])),
            ('舵面铰链力矩', '%.3f N·m  (舵机裕度 %.1f 倍)' %
             (sv['hinge_moment'], sv['torque_margin'])),
            ('蒙皮 / 骨架材料', '%s  /  %s' %
             (mt['material']['name'], mt['frame_material']['name'])),
            ('结构形式', '空心壳体 + 肋板' if mt['structure_mode'] == 'shell'
             else '实心填充 %.0f%%' % (mt['infill'] * 100)),
            ('壁厚 / 肋板间距', '%.1f mm  /  %s' %
             (mt['wall_mm'], '按弦长自动' if mt['rib_spacing_m'] <= 0
              else '%.0f mm' % (mt['rib_spacing_m'] * 1000))),
            ('打印平台', '%.0f × %.0f × %.0f mm' % tuple(mt['bed_mm'])),
        ], '结构与制造').grid(row=1, column=0, sticky='nsew', padx=6, pady=6)

        # 性能表
        pfbox = ttk.LabelFrame(grid, text='飞行性能')
        pfbox.grid(row=1, column=1, sticky='nsew', padx=6, pady=6)
        rows = [
            ('失速速度 V_s', '%.2f m/s  (%.0f km/h)' % (pf['v_stall'], pf['v_stall'] * 3.6)),
            ('最小功率速度', '%.2f m/s' % pf['v_minpower']),
            ('最大升阻比速度', '%.2f m/s' % pf['v_ldmax']),
            ('巡航速度', '%.2f m/s  (%.0f km/h)' % (pf['v_cruise'], pf['v_cruise'] * 3.6)),
            ('最大平飞速度', '%.2f m/s  (%.0f km/h)' % (pf['v_max'], pf['v_max'] * 3.6)),
            ('爬升率 / 爬升角', '%.2f m/s  /  %.1f°' % (pf['climb_rate'], pf['climb_angle'])),
            ('实用升限 (估算)', '%s m' % ('≥ 8000' if pf['service_ceiling_m'] >= 8000
                                          else '%.0f' % pf['service_ceiling_m'])),
            ('滑翔比 / 下沉率', '%.1f : 1  /  %.2f m/s' % (pf['glide_ratio'], pf['sink_rate'])),
            ('续航 (巡航速度)', '%.2f h  (%.0f 分钟)' % (pf['endurance_h'], pf['endurance_h'] * 60)),
            ('续航 (最小功率速度)', '%.2f h  (%.0f 分钟)' % (pf['endurance_max_h'],
                                                        pf['endurance_max_h'] * 60)),
            ('航程', '%.0f km' % pf['range_km']),
            ('巡航所需功率', '%.1f W' % pf['power_required_cruise']),
            ('起飞滑跑距离', '%.0f m' % pf['takeoff_roll']),
            ('着陆滑跑距离', '%.0f m' % pf['landing_roll']),
            ('螺旋桨离地间隙', '%.0f mm' % pf['prop_clearance_mm']),
        ]
        kv_table(pfbox, rows).pack(fill='both', expand=True, padx=10, pady=8)

        # 质量分解
        mbox = ttk.LabelFrame(root, text='质量分解')
        mbox.pack(fill='x', padx=12, pady=6)
        mb = d['mass_breakdown']
        tot = d['mtow_kg']
        fr = ttk.Frame(mbox)
        fr.pack(fill='x', padx=10, pady=8)
        for i, (k, v) in enumerate(mb.items()):
            ttk.Label(fr, text=k, foreground=C_SUB, font=FONT_S).grid(
                row=i, column=0, sticky='w', padx=(0, 10))
            ttk.Label(fr, text='%.3f kg' % v, font=FONT_S).grid(
                row=i, column=1, sticky='e', padx=(0, 10))
            ttk.Label(fr, text='%.1f%%' % (v / tot * 100), foreground=C_SUB,
                      font=FONT_S).grid(row=i, column=2, sticky='w')
            bar = ttk.Progressbar(fr, length=260, maximum=tot, value=v)
            bar.grid(row=i, column=3, sticky='we', padx=(8, 0))
        fr.columnconfigure(3, weight=1)

        # 警告
        warns = [e for _, es in d['trace'].sections for e in es
                 if e['key'].startswith('⚠') or e['key'].startswith('✖')]
        if warns:
            n_bad = sum(1 for e in warns if e['key'].startswith('✖'))
            title = '设计警告与未满足项 (%d 条' % len(warns)
            title += ', 其中 %d 项为故障知识库硬约束未满足)' % n_bad if n_bad else ')'
            wbox = ttk.LabelFrame(root, text=title)
            wbox.pack(fill='x', padx=12, pady=(6, 12))
            for e in warns:
                is_bad = e['key'].startswith('✖')
                fr = tk.Frame(wbox, bg=C_BG)
                fr.pack(fill='x', padx=10, pady=2)
                tk.Label(fr, text='✖' if is_bad else '⚠', bg=C_BG,
                         fg=C_BAD if is_bad else C_WARN, font=FONT_B,
                         width=2).pack(side='left')
                tk.Label(fr, text=e['value'], bg=C_BG,
                         fg=C_BAD if is_bad else C_WARN, font=FONT_S,
                         justify='left', wraplength=1120,
                         anchor='w').pack(side='left', fill='x', expand=True)

    def _check_row(self, parent, ok, x):
        fr = tk.Frame(parent, bg=C_BG)
        fr.pack(fill='x', padx=10, pady=2)
        tk.Label(fr, text='✔' if ok else '✖', bg=C_BG,
                 fg=C_OK if ok else C_BAD, font=FONT_B, width=2).pack(side='left')
        tk.Label(fr, text=x['name'], bg=C_BG, fg=C_TEXT, font=FONT_S,
                 width=16, anchor='w').pack(side='left')
        tk.Label(fr, text=x['msg'], bg=C_BG, fg=C_SUB if ok else C_BAD,
                 font=FONT_S, anchor='w').pack(side='left', fill='x', expand=True)
        if x.get('source_faults'):
            tk.Label(fr, text='来自故障 %s' % ', '.join(x['source_faults']),
                     bg=C_BG, fg=C_SUB, font=('Microsoft YaHe UI', 8)).pack(side='right')

    # ============================================================ 推理链
    def _build_trace_tab(self):
        bar = ttk.Frame(self.tab_trace)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        ttk.Label(bar, text='本程序不含 AI。下表是每一步「输入 → 公式/规则 → 结论」的完整计算日志, 可逐条复核。',
                  foreground=C_SUB, font=FONT_S).pack(side='left')
        ttk.Button(bar, text='导出推理链', command=self.export_trace).pack(side='right')
        fr, self.tree_trace = make_tree(
            self.tab_trace, ('stage', 'key', 'value', 'formula'),
            ('阶段', '变量 / 决策', '结论', '依据的公式或规则'),
            (150, 170, 300, 560), height=30)
        fr.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        self.txt_trace = tk.Text(self.tab_trace, font=FONT_M, wrap='none',
                                 state='disabled', bg=C_PANEL)
        self.txt_trace.pack_forget()

    def _fill_trace(self):
        for i in self.tree_trace.get_children():
            self.tree_trace.delete(i)
        tr = self.design['trace']
        for name, entries in tr.sections:
            if not entries:
                continue
            first = True
            for e in entries:
                tag = ''
                if e['key'].startswith('⚠'):
                    tag = 'warn'
                elif e['key'].startswith('✖'):
                    tag = 'bad'
                self.tree_trace.insert('', 'end',
                                       values=(name if first else '', e['key'],
                                               e['value'], e['formula']),
                                       tags=(tag,) if tag else ())
                first = False
        self.tree_trace.tag_configure('warn', foreground=C_WARN)
        self.tree_trace.tag_configure('bad', foreground=C_BAD)

    def export_trace(self):
        if not self.design:
            return
        p = filedialog.asksaveasfilename(
            title='导出推理链', defaultextension='.txt',
            initialfile='%s_推理链.txt' % self.design['name'],
            filetypes=[('文本文件', '*.txt')])
        if not p:
            return
        with open(p, 'w', encoding='utf-8') as f:
            f.write(self.design['trace'].to_text())
        self.status('推理链已导出: %s' % p)

    # ============================================================ 三维预览
    def _build_3d_tab(self):
        bar = ttk.Frame(self.tab_3d)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        ttk.Label(bar, text='低面数装配预览 (实际打印件见"打印零件"页, 导出为 STL)',
                  foreground=C_SUB, font=FONT_S).pack(side='left')
        self.preview = Preview3D(self.tab_3d)
        ttk.Button(bar, text='复位', command=self.preview.reset_view).pack(
            side='right', padx=(8, 2))
        for name, lab in (('iso', '轴测'), ('top', '俯视'), ('side', '侧视'),
                          ('front', '正视'), ('rear', '后视'), ('bottom', '仰视')):
            ttk.Button(bar, text=lab,
                       command=lambda n=name: self.preview.set_view(n)).pack(
                side='right', padx=2)
        self.preview.pack(fill='both', expand=True, padx=10, pady=(0, 10))

    # ============================================================ 打印零件
    def _build_parts_tab(self):
        bar = ttk.Frame(self.tab_parts)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        self.lbl_parts = ttk.Label(bar, text='尚未生成零件', foreground=C_SUB,
                                   font=FONT_S)
        self.lbl_parts.pack(side='left')
        ttk.Button(bar, text='导出 STL 到文件夹…', command=self.export_stl).pack(
            side='right')
        fr, self.tree_parts = make_tree(
            self.tab_parts,
            ('name', 'size', 'vol', 'mass', 'time', 'mat', 'mode', 'ok'),
            ('零件', '外形尺寸 mm (X×Y×Z)', '体积 cm³', '质量 g', '打印时间 h',
             '材料', '结构', '校验'),
            (170, 170, 85, 85, 90, 120, 80, 110), height=28)
        fr.pack(fill='both', expand=True, padx=10, pady=(0, 10))

    def _fill_parts(self):
        for i in self.tree_parts.get_children():
            self.tree_parts.delete(i)
        cad = self.cad
        s = cad['summary']
        self.lbl_parts.config(
            text='共 %d 个零件 · 打印件总质量 %.0f g · 预计打印时间 %.1f h (按 %.0f mm³/s) · '
                 '总体积 %.0f cm³ · 平台 %.0f×%.0f×%.0f mm'
                 % (s['part_count'], s['total_mass_g'], s['total_time_h'],
                    s['print_flow_mm3_s'], s['total_volume_cm3'], *s['bed_mm']))
        for k in sorted(cad['info'].keys()):
            e = cad['info'][k]
            ok = []
            if not e['watertight']:
                ok.append('非水密(%d)' % e['open_edges'])
            if not e['fits_bed']:
                ok.append('超出平台')
            self.tree_parts.insert('', 'end', values=(
                k, '%.0f × %.0f × %.0f' % e['size_mm'], '%.0f' % e['volume_cm3'],
                '%.1f' % e['mass_g'], '%.1f' % e['time_h'], e['material'],
                '空心壳' if e['hollow'] else '实心/填充',
                '水密 ✓' if not ok else ' / '.join(ok)),
                tags=('bad',) if ok else ())

        self.tree_parts.tag_configure('bad', foreground=C_BAD)

    # ============================================================ 材料清单
    def _build_bom_tab(self):
        bar = ttk.Frame(self.tab_bom)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        self.lbl_bom = ttk.Label(bar, text='尚未生成清单', foreground=C_SUB,
                                 font=FONT_S)
        self.lbl_bom.pack(side='left')
        ttk.Button(bar, text='导出 CSV', command=lambda: self.export_bom('csv')).pack(
            side='right', padx=2)
        ttk.Button(bar, text='导出文本', command=lambda: self.export_bom('txt')).pack(
            side='right', padx=2)
        fr, self.tree_bom = make_tree(
            self.tab_bom, ('group', 'name', 'spec', 'qty', 'unit', 'price',
                           'level', 'note'),
            ('分组', '名称', '规格', '数量', '单位', '单价 元', '等级', '说明'),
            (110, 230, 230, 55, 55, 75, 60, 360), height=28)
        fr.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        self.tree_bom.tag_configure('optional', foreground=C_SUB)

    def _fill_bom(self):
        for i in self.tree_bom.get_children():
            self.tree_bom.delete(i)
        b = self.bom
        opt = b.get('optional_items', [])
        if b.get('cost_saving'):
            txt = ('节约成本模式 · 共 %d 项 · 打印耗材 %.0f g · 节约后总价 %.0f 元'
                   ' | 标准配置 %.0f 元 | 节省 %.0f 元 (%.1f%%) | 备选/升级 %d 项未计价'
                   % (len(b['items']), b['printed_mass_g'], b['total_cost'],
                      b['standard_cost'], b['saving'], b['saving_pct'], len(opt)))
        else:
            txt = ('标准配置模式 · 共 %d 项 · 打印耗材 %.0f g · 参考总价 %.0f 元'
                   ' | 备选/升级 %d 项未计价'
                   % (len(b['items']), b['printed_mass_g'], b['total_cost'], len(opt)))
        self.lbl_bom.config(text=txt)
        for grp, items in b['groups'].items():
            for it in items:
                self.tree_bom.insert('', 'end', values=(
                    grp, it.get('name', ''), it.get('spec', ''), it.get('qty', ''),
                    it.get('unit', ''), '%.0f' % it.get('unit_price', 0),
                    it.get('level', '必需'), it.get('note', '')))
        for it in opt:
            self.tree_bom.insert('', 'end', values=(
                it['group'], it.get('name', ''), it.get('spec', ''), it.get('qty', ''),
                it.get('unit', ''), '%.0f' % it.get('unit_price', 0),
                it.get('level', '可选') + '·未计价',
                '[备选/升级 未计入总价] ' + it.get('note', '')), tags=('optional',))

    # ============================================================ 零件图纸
    def _build_dwg_tab(self):
        bar = ttk.Frame(self.tab_dwg)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        self.lbl_dwg = ttk.Label(bar, text='尚未生成图纸', foreground=C_SUB,
                                 font=FONT_S)
        self.lbl_dwg.pack(side='left')
        ttk.Button(bar, text='导出全部图纸 (SVG + DXF)…',
                   command=self.export_drawings).pack(side='right', padx=2)
        ttk.Button(bar, text='导出当前图纸 (SVG)…',
                   command=lambda: self.export_drawings(one=True)).pack(side='right', padx=2)
        body = ttk.Frame(self.tab_dwg)
        body.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        fr, self.tree_dwg = make_tree(
            body, ('name', 'kind', 'scale', 'size', 'mass', 'lines'),
            ('图纸 / 零件', '类型', '主视比例', '外形 mm', '质量 g', '视图线条'),
            (200, 100, 80, 130, 70, 75), height=30)
        fr.pack(side='left', fill='y', padx=(0, 8))
        self.tree_dwg.bind('<<TreeviewSelect>>', self._on_dwg_select)
        self.dwg_canvas = tk.Canvas(body, bg='white', highlightthickness=1,
                                    highlightbackground=C_LINE)
        self.dwg_canvas.pack(side='left', fill='both', expand=True)
        self.dwg_canvas.bind('<Configure>', lambda e: self._draw_dwg_preview())
        ttk.Label(self.tab_dwg,
                  text='先看「00 全机分区总览」找分区 → 打开对应分区定位图找零件编号气泡 → '
                       '在「装配位置」页查坐标与安装说明 (编号 = STL 文件名)。',
                  foreground=C_SUB, font=FONT_S).pack(
            side='bottom', anchor='w', padx=12, pady=(0, 6))

    def _fill_dwg(self):
        for i in self.tree_dwg.get_children():
            self.tree_dwg.delete(i)
        self.placement = build_placement(self.cad, self.design)
        loc = generate_location_drawings(self.design, self.cad, self.placement)
        eng = generate_drawings(self.design, self.cad)
        for k, v in eng.items():
            v['meta']['kind'] = '总装三视图' if k == '总装图' else '单件工程图'
        self.drawings = {}
        self.drawings.update(loc)
        self.drawings.update(eng)
        nloc = len(loc)
        self.lbl_dwg.config(
            text='共 %d 张 A4 图纸: %d 张装配定位图 (含分区总览) + 1 张总装三视图 + '
                 '%d 张单件工程图 · SVG / DXF 双格式' %
                 (len(self.drawings), nloc, len(eng) - 1))
        for k in self.drawings:
            d = self.drawings[k]
            m = d['meta']
            sz = m.get('size_mm')
            nline = sum(m.get('view_lines', {}).values())
            self.tree_dwg.insert('', 'end', iid=k, values=(
                k, m.get('kind', '装配定位图'),
                '1:%.0f' % (1.0 / m['scale']) if m['scale'] < 1
                else '%.0f:1' % m['scale'],
                ('%.0f×%.0f×%.0f' % tuple(sz)) if sz else '—',
                ('%.1f' % m['mass_g']) if 'mass_g' in m else '—',
                nline))
        first = self.tree_dwg.get_children()
        if first:
            self.tree_dwg.selection_set(first[0])
            self._draw_dwg_preview()

    def _on_dwg_select(self, e=None):
        self._draw_dwg_preview()

    def _draw_dwg_preview(self):
        c = self.dwg_canvas
        c.delete('all')
        if not self.drawings:
            return
        sel = self.tree_dwg.selection()
        if not sel or sel[0] not in self.drawings:
            return
        dw = self.drawings[sel[0]]['drawing']
        W = max(c.winfo_width(), 100)
        H = max(c.winfo_height(), 100)
        k = min((W - 16) / dw.width, (H - 16) / dw.height)
        ox = (W - dw.width * k) / 2
        oy = (H - dw.height * k) / 2
        X = lambda x: ox + x * k
        Y = lambda y: oy + y * k
        colors = {'frame': '#b8bcc2', 'object': '#111111', 'dim': '#555555',
                  'center': '#a0a0a0', 'text': '#111111'}
        c.create_rectangle(X(0), Y(0), X(dw.width), Y(dw.height),
                           fill='white', outline='#dddddd')
        for (x, y, w, h, ly) in dw.rects:
            c.create_rectangle(X(x), Y(y), X(x + w), Y(y + h),
                               outline=colors.get(ly, '#888'))
        for (x1, y1, x2, y2, ly) in dw.lines:
            c.create_line(X(x1), Y(y1), X(x2), Y(y2),
                          fill=colors.get(ly, '#111'),
                          width=2 if ly == 'object' else 1,
                          dash=(4, 2) if ly == 'center' else None)
        for (cx, cy, r, ly) in dw.circles:
            c.create_oval(X(cx - r), Y(cy - r), X(cx + r), Y(cy + r),
                           fill='white', outline=colors.get(ly, '#555'))
        anc = {'start': 'w', 'middle': 'center', 'end': 'e'}
        for (x, y, s, size, anchor, ly) in dw.texts:
            fs = max(6, int(size * k))
            c.create_text(X(x), Y(y) - fs * 0.35, text=s,
                          font=('Microsoft YaHe UI', fs),
                          anchor=anc.get(anchor, 'w'), fill=colors.get(ly, '#111'))

    def export_drawings(self, one=False):
        if not self.drawings:
            return
        if one:
            sel = self.tree_dwg.selection()
            if not sel:
                return
            key = sel[0]
            p = filedialog.asksaveasfilename(
                title='导出图纸', defaultextension='.svg',
                initialfile=key + '.svg', filetypes=[('SVG 矢量图', '*.svg')])
            if not p:
                return
            try:
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(self.drawings[key]['svg'])
            except Exception as e:
                messagebox.showerror('导出失败', str(e))
                return
            self.status('图纸已导出: %s' % p)
            return
        d = filedialog.askdirectory(title='选择图纸输出文件夹 (SVG + DXF)')
        if not d:
            return
        try:
            n, _ = save_drawings(self.drawings, d)
        except Exception as e:
            messagebox.showerror('导出失败', str(e))
            return
        messagebox.showinfo('导出完成',
                            '已导出 %d 个文件 (%d 张图纸 × SVG + DXF) 到:\n%s' %
                            (n, len(self.drawings), d))
        self.status('图纸已导出 %d 个文件到 %s' % (n, d))

    # ============================================================ 装配位置
    def _build_place_tab(self):
        bar = ttk.Frame(self.tab_place)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        self.lbl_place = ttk.Label(bar, text='尚未生成装配位置表',
                                   foreground=C_SUB, font=FONT_S)
        self.lbl_place.pack(side='left')
        ttk.Button(bar, text='导出 CSV',
                   command=lambda: self.export_placement('csv')).pack(side='right', padx=2)
        ttk.Button(bar, text='导出文本',
                   command=lambda: self.export_placement('txt')).pack(side='right', padx=2)
        fr, self.tree_place = make_tree(
            self.tab_place,
            ('code', 'name', 'group', 'seq', 'center', 'size', 'mass', 'near', 'note'),
            ('编号', '零件名 (STL 文件)', '部件', '装配序', '中心 X / Y / Z mm',
             '外形 mm', '质量 g', '相邻对接件', '安装说明'),
            (80, 160, 90, 65, 165, 130, 70, 130, 420), height=28)
        fr.pack(fill='both', expand=True, padx=10, pady=(0, 6))
        ttk.Label(self.tab_place,
                  text='坐标与 STL 全局坐标系一致: 机头在 -X, 机身中心线 Y=0, 向上为 +Z; '
                       '编号 ↔ 图纸气泡 ↔ STL 文件名 ↔ 装配位置表 一一对应。',
                  foreground=C_SUB, font=FONT_S).pack(
            side='bottom', anchor='w', padx=12, pady=(0, 6))

    def _fill_place(self):
        for i in self.tree_place.get_children():
            self.tree_place.delete(i)
        pl = self.placement
        self.lbl_place.config(
            text='共 %d 个零件 · %d 个分区 · 装配顺序: %s' %
            (pl['total'], len(pl['zones']),
             ' → '.join('%s %s' % (z['zone'], z['name']) for z in pl['zones'])))
        for it in sorted(pl['items'], key=lambda x: (x['seq'], x['code'])):
            self.tree_place.insert('', 'end', values=(
                it['code'], it['name'], it['group_name'], it['seq'],
                '%.0f / %.0f / %.0f' % it['center'],
                '%.0f×%.0f×%.0f' % it['size'],
                '%.1f' % it['mass_g'],
                ' / '.join(it['neighbors']), it['note']))

    def export_placement(self, fmt):
        if not self.placement:
            return
        ext = '.csv' if fmt == 'csv' else '.txt'
        p = filedialog.asksaveasfilename(
            title='导出装配位置表', defaultextension=ext,
            initialfile='%s_装配位置表%s' % (self.design['name'], ext),
            filetypes=[('CSV', '*.csv')] if fmt == 'csv' else [('文本文件', '*.txt')])
        if not p:
            return
        try:
            if fmt == 'csv':
                placement_to_csv(self.placement, p)
            else:
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(placement_to_text(self.placement, self.design))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))
            return
        self.status('装配位置表已导出: %s' % p)

    # ============================================================ 故障知识库
    def _build_fault_tab(self):
        pw = ttk.PanedWindow(self.tab_fault, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=10, pady=10)

        # 左: 故障列表 + 约束
        left = ttk.Frame(pw)
        pw.add(left, weight=3)
        ttk.Label(left, text='已记录的试验故障', font=FONT_B).pack(anchor='w')
        fr, self.tree_fault = make_tree(
            left, ('id', 'date', 'cls', 'symptom', 'cause'),
            ('编号', '记录时间', '量级', '故障现象', '推断/确认根因'),
            (95, 140, 55, 320, 200), height=10)
        fr.pack(fill='both', expand=True, pady=(4, 8))
        self.tree_fault.bind('<<TreeviewSelect>>', self._on_fault_select)

        row = ttk.Frame(left)
        row.pack(fill='x', pady=(0, 8))
        ttk.Button(row, text='删除选中故障', command=self.delete_fault).pack(side='left')
        ttk.Button(row, text='导出故障报告', command=self.export_fault_report).pack(
            side='left', padx=6)
        ttk.Button(row, text='恢复默认知识库', command=self.reset_kb).pack(side='left')

        ttk.Label(left, text='由故障派生的设计规避约束 (自动生效, 后续设计会遵守)',
                  font=FONT_B).pack(anchor='w')
        fr2, self.tree_con = make_tree(
            left, ('id', 'name', 'params', 'src', 'on'),
            ('约束编号', '约束名称', '参数', '来源故障', '启用'),
            (130, 150, 220, 190, 55), height=8)
        fr2.pack(fill='both', expand=True, pady=(4, 0))
        self.tree_con.bind('<Double-1>', self._toggle_constraint)

        # 右: 新增故障表单
        right = ttk.Frame(pw)
        pw.add(right, weight=2)
        ttk.Label(right, text='记录一次新的试验故障', font=FONT_B).pack(anchor='w')
        tk.Label(right, text='填写现象后, 系统按规则推理根因, 并自动生成规避约束。'
                             '下次设计时这些约束会直接参与计算。',
                 bg=C_BG, fg=C_SUB, font=FONT_S, justify='left',
                 wraplength=420).pack(anchor='w', pady=(2, 8))

        form = ttk.Frame(right)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        self.fv = {}
        self.fv['symptom'] = tk.StringVar()
        self.fv['phase'] = tk.StringVar()
        self.fv['cls'] = tk.StringVar(value='small')
        self.fv['cause'] = tk.StringVar()
        self.fv['fix'] = tk.StringVar()
        self.fv['note'] = tk.StringVar()
        self.fv['param'] = tk.StringVar()

        ttk.Label(form, text='故障现象 *').grid(row=0, column=0, sticky='w', pady=3)
        ttk.Entry(form, textvariable=self.fv['symptom'], font=FONT).grid(
            row=0, column=1, sticky='we', padx=(8, 0), pady=3)
        ttk.Label(form, text='飞行阶段').grid(row=1, column=0, sticky='w', pady=3)
        ttk.Combobox(form, textvariable=self.fv['phase'], state='readonly',
                     font=FONT, values=['', '起飞', '爬升', '巡航', '转弯',
                                        '俯冲', '着陆', '地面滑跑', '地面测试']
                     ).grid(row=1, column=1, sticky='we', padx=(8, 0), pady=3)
        ttk.Label(form, text='机型量级').grid(row=2, column=0, sticky='w', pady=3)
        ttk.Combobox(form, textvariable=self.fv['cls'], state='readonly', font=FONT,
                     values=['small', 'medium', 'large']).grid(
            row=2, column=1, sticky='we', padx=(8, 0), pady=3)
        ttk.Label(form, text='实测关键参数').grid(row=3, column=0, sticky='w', pady=3)
        ttk.Entry(form, textvariable=self.fv['param'], font=FONT).grid(
            row=3, column=1, sticky='we', padx=(8, 0), pady=3)
        tk.Label(form, text='格式: 键=值, 用分号分隔。例: motor_temp_c=135; flutter_margin=1.05; '
                            'sm=0.03; thrust_to_weight=0.22',
                 bg=C_BG, fg=C_SUB, font=('Microsoft YaHe UI', 8),
                 justify='left', wraplength=380).grid(
            row=4, column=1, sticky='w', padx=(8, 0))
        ttk.Label(form, text='确认根因').grid(row=5, column=0, sticky='w', pady=3)
        self.cb_cause = ttk.Combobox(form, textvariable=self.fv['cause'],
                                     state='readonly', font=FONT,
                                     values=[''] + [m['id'] for m in list_failure_modes()])
        self.cb_cause.grid(row=5, column=1, sticky='we', padx=(8, 0), pady=3)
        ttk.Label(form, text='实际处理').grid(row=6, column=0, sticky='w', pady=3)
        ttk.Entry(form, textvariable=self.fv['fix'], font=FONT).grid(
            row=6, column=1, sticky='we', padx=(8, 0), pady=3)
        ttk.Label(form, text='备注').grid(row=7, column=0, sticky='w', pady=3)
        ttk.Entry(form, textvariable=self.fv['note'], font=FONT).grid(
            row=7, column=1, sticky='we', padx=(8, 0), pady=3)

        btns = ttk.Frame(right)
        btns.pack(fill='x', pady=8)
        ttk.Button(btns, text='仅推理根因 (不记录)', command=self.preview_infer).pack(
            side='left')
        ttk.Button(btns, text='记录故障并生成规避约束', style='Accent.TButton',
                   command=self.add_fault).pack(side='right')

        ttk.Label(right, text='推理结果 / 故障详情', font=FONT_B).pack(anchor='w',
                                                                 pady=(6, 2))
        self.txt_fault = tk.Text(right, font=FONT_S, wrap='word', height=18,
                                 relief='solid', bd=1, bg=C_PANEL)
        self.txt_fault.pack(fill='both', expand=True)
        self.txt_fault.tag_configure('h', font=FONT_B, foreground=C_ACCENT)
        self.txt_fault.tag_configure('ok', foreground=C_OK)
        self.txt_fault.tag_configure('warn', foreground=C_WARN)

        self._fill_fault_tab()

    def _fill_fault_tab(self):
        for i in self.tree_fault.get_children():
            self.tree_fault.delete(i)
        for f in sorted(self.kb.faults, key=lambda x: x.get('created_at', ''),
                        reverse=True):
            causes = f.get('inferred_causes') or []
            if f.get('confirmed_cause'):
                fm = get_failure_mode(f['confirmed_cause'])
                cause = '✔ ' + (fm['name'] if fm else f['confirmed_cause'])
            elif causes:
                cause = '%.0f%% %s' % (causes[0]['confidence'] * 100, causes[0]['name'])
            else:
                cause = '—'
            self.tree_fault.insert('', 'end', iid=f['id'], values=(
                f['id'], f.get('created_at', ''), f.get('aircraft_class', ''),
                f.get('symptom', '')[:60], cause))
        for i in self.tree_con.get_children():
            self.tree_con.delete(i)
        for cid, c in self.kb.constraints.items():
            reg = CONSTRAINT_REGISTRY.get(cid, {})
            self.tree_con.insert('', 'end', iid=cid, values=(
                cid, reg.get('name', cid),
                ', '.join('%s=%s' % (k, v) for k, v in c.get('params', {}).items()),
                ', '.join(c.get('source_faults', [])),
                '是' if c.get('enabled', True) else '否'),
                tags=() if c.get('enabled', True) else ('off',))
        self.tree_con.tag_configure('off', foreground=C_SUB)
        self._refresh_kb_label()

    def _on_fault_select(self, e):
        sel = self.tree_fault.selection()
        if not sel:
            return
        f = next((x for x in self.kb.faults if x['id'] == sel[0]), None)
        if not f:
            return
        self._show_fault(f)

    def _show_fault(self, f):
        t = self.txt_fault
        t.config(state='normal')
        t.delete('1.0', 'end')
        t.insert('end', '故障 %s\n' % f['id'], 'h')
        t.insert('end', '记录时间: %s    量级: %s    机型: %s\n\n' % (
            f.get('created_at', ''), f.get('aircraft_class', ''),
            f.get('aircraft_name', '—')))
        t.insert('end', '现象: %s\n' % f.get('symptom', ''))
        if f.get('phase'):
            t.insert('end', '飞行阶段: %s\n' % f['phase'])
        if f.get('conditions'):
            t.insert('end', '飞行条件: %s\n' % f['conditions'])
        if f.get('design_snapshot'):
            t.insert('end', '设计参数快照: %s\n' % f['design_snapshot'])
        if f.get('note'):
            t.insert('end', '备注: %s\n' % f['note'])
        if f.get('user_fix'):
            t.insert('end', '实际处理: %s\n' % f['user_fix'])
        if f.get('confirmed_cause'):
            fm = get_failure_mode(f['confirmed_cause'])
            t.insert('end', '\n已确认根因: %s\n' % (fm['name'] if fm else f['confirmed_cause']), 'ok')
        t.insert('end', '\n推断根因 (按支持度排序):\n', 'h')
        for c in (f.get('inferred_causes') or []):
            t.insert('end', '\n  %.0f%%  %s\n' % (c['confidence'] * 100, c['name']))
            for ev in c.get('evidence', []):
                t.insert('end', '        · %s\n' % ev)
            t.insert('end', '        机理: %s\n' % c.get('mechanism', ''))
            t.insert('end', '        规避: %s\n' % c.get('prevention', ''))
        if f.get('derived_constraints'):
            t.insert('end', '\n派生规避约束 (已写入知识库):\n', 'h')
            for dc in f['derived_constraints']:
                reg = CONSTRAINT_REGISTRY.get(dc['id'], {})
                t.insert('end', '  ✔ %s: %s\n' % (
                    reg.get('name', dc['id']),
                    ', '.join('%s=%s' % (k, v) for k, v in dc['params'].items())), 'ok')
        t.config(state='disabled')

    def _parse_params(self, text):
        out = {}
        for part in (text or '').replace('；', ';').split(';'):
            part = part.strip()
            if not part or '=' not in part:
                continue
            k, v = part.split('=', 1)
            k = k.strip()
            try:
                out[k] = float(v.strip())
            except ValueError:
                out[k] = v.strip()
        return out

    def _build_snapshot(self, params):
        """把扁平参数映射成设计快照结构"""
        snap = {}
        group = {'motor_temp_c': 'propulsion', 'battery_temp_c': 'propulsion',
                 'cruise_current_ratio': 'propulsion', 'thrust_to_weight': 'propulsion',
                 'power_loading': 'propulsion', 'tip_mach': 'propulsion',
                 'esc_to_peak_ratio': 'propulsion', 'battery_c_usage': 'propulsion',
                 'cruise_throttle': 'propulsion', 'bec_margin': 'propulsion',
                 'sm': 'stability', 'x_cg': 'stability', 'x_np': 'stability',
                 'flutter_margin': 'structure', 'deflection_ratio': 'structure',
                 'stress_mpa': 'structure', 'flutter_speed': 'structure',
                 'hinge_moment': 'servos', 'torque_margin': 'servos',
                 'wing_loading': 'wing', 'ar': 'wing', 'ld_max': 'aero',
                 'climb_rate': 'performance', 'stall_ms': 'performance',
                 'endurance_h': 'performance', 'v_max': 'performance',
                 'prop_clearance_mm': 'performance', 'glide_ratio': 'performance'}
        for k, v in params.items():
            g = group.get(k, 'misc')
            snap.setdefault(g, {})[k] = v
        return snap

    def preview_infer(self):
        sym = self.fv['symptom'].get().strip()
        if not sym:
            messagebox.showwarning('缺少现象', '请先填写故障现象。')
            return
        params = self._parse_params(self.fv['param'].get())
        causes = self.kb.infer(sym, self.fv['phase'].get(), {}, self._build_snapshot(params))
        t = self.txt_fault
        t.config(state='normal')
        t.delete('1.0', 'end')
        t.insert('end', '根因推理 (仅预览, 未记录)\n', 'h')
        t.insert('end', '现象: %s\n\n' % sym)
        if not causes:
            t.insert('end', '未匹配到任何已知失效模式。\n'
                            '可在"确认根因"中手工指定, 或补充更具体的现象描述与实测参数。', 'warn')
        for c in causes[:6]:
            t.insert('end', '\n  %.0f%%  %s\n' % (c['confidence'] * 100, c['name']))
            for ev in c.get('evidence', []):
                t.insert('end', '        · %s\n' % ev)
            t.insert('end', '        机理: %s\n' % c.get('mechanism', ''))
            t.insert('end', '        规避: %s\n' % c.get('prevention', ''))
        t.config(state='disabled')

    def add_fault(self):
        sym = self.fv['symptom'].get().strip()
        if not sym:
            messagebox.showwarning('缺少现象', '请填写故障现象。')
            return
        params = self._parse_params(self.fv['param'].get())
        rec = {
            'symptom': sym,
            'phase': self.fv['phase'].get(),
            'aircraft_class': self.fv['cls'].get(),
            'aircraft_name': self.design['name'] if self.design else '',
            'design': self._build_snapshot(params),
            'user_cause': self.fv['cause'].get() or '',
            'user_fix': self.fv['fix'].get().strip(),
            'note': self.fv['note'].get().strip(),
        }
        try:
            entry = self.kb.add_fault(rec)
        except Exception as e:
            messagebox.showerror('记录失败', str(e))
            return
        self._fill_fault_tab()
        self._show_fault(entry)
        self.tree_fault.selection_set(entry['id'])
        for k in ('symptom', 'param', 'fix', 'note', 'cause'):
            self.fv[k].set('')
        n = len(entry.get('derived_constraints') or [])
        self.status('已记录故障 %s, 派生 %d 条规避约束, 后续设计将自动遵守。'
                    % (entry['id'], n))

    def delete_fault(self):
        sel = self.tree_fault.selection()
        if not sel:
            messagebox.showinfo('提示', '请先在列表中选中一条故障。')
            return
        if not messagebox.askyesno('确认', '删除故障 %s？\n'
                                   '由它派生的约束不会自动删除, 请在下方约束表中检查。' % sel[0]):
            return
        self.kb.delete_fault(sel[0])
        self._fill_fault_tab()
        self.txt_fault.config(state='normal')
        self.txt_fault.delete('1.0', 'end')
        self.txt_fault.config(state='disabled')
        self.status('已删除故障 %s' % sel[0])

    def _toggle_constraint(self, e):
        sel = self.tree_con.selection()
        if not sel:
            return
        cid = sel[0]
        cur = self.kb.constraints.get(cid, {})
        self.kb.set_constraint(cid, enabled=not cur.get('enabled', True))
        self._fill_fault_tab()
        self.status('约束 %s 已%s' % (cid, '启用' if not cur.get('enabled', True) else '停用'))

    def export_fault_report(self):
        p = filedialog.asksaveasfilename(
            title='导出故障知识库报告', defaultextension='.txt',
            initialfile='故障知识库报告.txt', filetypes=[('文本文件', '*.txt')])
        if not p:
            return
        with open(p, 'w', encoding='utf-8') as f:
            f.write(self.kb.export_report())
        self.status('故障报告已导出: %s' % p)

    def reset_kb(self):
        if not messagebox.askyesno('确认', '恢复默认知识库会清空您记录的全部故障与约束, 确定继续？'):
            return
        self.kb.clear_all()
        self.kb._seed()
        self.kb.save()
        self._fill_fault_tab()
        self.status('已恢复默认故障知识库')

    # ============================================================ 数据库页
    def _build_db_tab(self):
        bar = ttk.Frame(self.tab_db)
        bar.pack(fill='x', padx=10, pady=(10, 4))
        ttk.Label(bar, text='程序内置的工程数据库 (设计推理的全部依据, 均为公开资料整理与公式计算)',
                  foreground=C_SUB, font=FONT_S).pack(side='left')
        self.var_db = tk.StringVar(value='ref')
        for val, lab in (('ref', '参考机型'), ('airfoil', '翼型'), ('motor', '电机'),
                         ('prop', '螺旋桨'), ('batt', '电池'), ('esc', '电调'),
                         ('servo', '舵机'), ('tube', '碳管'), ('mat', '打印材料'),
                         ('mode', '失效模式')):
            ttk.Radiobutton(bar, text=lab, value=val, variable=self.var_db,
                            command=self._fill_db).pack(side='left', padx=4)
        fr, self.tree_db = make_tree(self.tab_db, ('c1', 'c2', 'c3', 'c4', 'c5', 'c6'),
                                     ('1', '2', '3', '4', '5', '6'),
                                     (160, 160, 160, 160, 160, 300), height=30)
        fr.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        self._fill_db()

    def _set_db_cols(self, cols, heads, widths):
        self.tree_db['columns'] = cols
        for c, h, w in zip(cols, heads, widths):
            self.tree_db.heading(c, text=h)
            self.tree_db.column(c, width=w, anchor='w', stretch=True)

    def _fill_db(self):
        for i in self.tree_db.get_children():
            self.tree_db.delete(i)
        k = self.var_db.get()
        if k == 'ref':
            self._set_db_cols(('name', 'cls', 'mtow', 'span', 'ar', 'notes'),
                              ('机型', '量级', '总重 kg', '翼展 m', '展弦比', '说明'),
                              (200, 70, 80, 80, 70, 620))
            for r in REFERENCE_AIRCRAFT:
                self.tree_db.insert('', 'end', values=(
                    r['name'], r['cls'], '%.2f' % r['mtow_kg'], '%.2f' % r['span_m'],
                    '%.1f' % r['ar'], r['notes']))
        elif k == 'airfoil':
            self._set_db_cols(('name', 't', 'clmax', 'cdmin', 're', 'notes'),
                              ('翼型', '相对厚度', 'CLmax', 'CDmin', '适用雷诺数', '说明'),
                              (130, 90, 80, 80, 130, 620))
            for a in list_airfoils():
                self.tree_db.insert('', 'end', values=(
                    a['name'], '%.0f%%' % (a['thickness'] * 100),
                    '%.2f' % a['cl_max'], '%.4f' % a['cd_min'],
                    '%d ~ %d' % tuple(a['re_valid']), a['notes']))
        elif k == 'motor':
            self._set_db_cols(('id', 'kv', 'power', 'cur', 'mass', 'stator'),
                              ('型号', 'KV', '最大功率 W', '最大电流 A', '质量 g', '定子'),
                              (150, 80, 110, 110, 90, 90))
            for m in list_motors():
                self.tree_db.insert('', 'end', values=(
                    m['id'], m['kv'], m['max_power_w'], m['max_current_a'],
                    m['mass_g'], m.get('stator', '')))
        elif k == 'prop':
            self._set_db_cols(('id', 'd', 'p', 'b', 'mass', 'mat'),
                              ('型号', '直径 in', '螺距 in', '叶片数', '质量 g', '材料'),
                              (130, 90, 90, 80, 90, 90))
            for p in list_props():
                self.tree_db.insert('', 'end', values=(
                    p['id'], p['diameter_in'], p['pitch_in'], p['blades'],
                    p['mass_g'], p.get('material', '')))
        elif k == 'batt':
            self._set_db_cols(('id', 'cells', 'cap', 'c', 'mass', 'chem'),
                              ('型号', '节数', '容量 mAh', '放电倍率 C', '质量 g', '化学体系'),
                              (150, 70, 100, 100, 90, 100))
            for b in list_batteries():
                self.tree_db.insert('', 'end', values=(
                    b['id'], b['cells'], b['capacity_mah'], b['c_rate'],
                    b['mass_g'], b.get('chemistry', '')))
        elif k == 'esc':
            self._set_db_cols(('id', 'cont', 'burst', 'cells', 'bec', 'mass'),
                              ('型号', '持续 A', '峰值 A', '最大节数', 'BEC', '质量 g'),
                              (130, 90, 90, 90, 110, 90))
            for e in ESC_DB:
                self.tree_db.insert('', 'end', values=(
                    e['id'], e['cont_a'], e['burst_a'], e['cells_max'],
                    '%.1fV / %.1fA' % (e['bec_v'], e['bec_a']), e['mass_g']))
        elif k == 'servo':
            self._set_db_cols(('id', 'torque', 'speed', 'mass', 'size', 'v'),
                              ('型号', '扭矩 kg·cm', '速度 s/60°', '质量 g', '尺寸 mm', '电压 V'),
                              (140, 110, 110, 90, 130, 80))
            for s in SERVO_DB:
                self.tree_db.insert('', 'end', values=(
                    s['id'], s['torque_kgcm'], s['speed_s60'], s['mass_g'],
                    '×'.join(str(x) for x in s['size_mm']), s['voltage']))
        elif k == 'tube':
            self._set_db_cols(('id', 'od', 'idm', 'mass', 'mod', 'str'),
                              ('型号', '外径 mm', '内径 mm', '线密度 g/m', '弹性模量 GPa', '强度 MPa'),
                              (130, 100, 100, 110, 120, 110))
            for t in CARBON_TUBE_DB:
                self.tree_db.insert('', 'end', values=(
                    t['id'], t['od_mm'], t['id_mm'], t['mass_per_m_g'],
                    t['modulus_gpa'], t['strength_mpa']))
        elif k == 'mat':
            self._set_db_cols(('name', 'den', 'tens', 'flex', 'temp', 'notes'),
                              ('材料', '密度 kg/m³', '拉伸 MPa', '弯曲 MPa', '打印温度 °C', '说明'),
                              (170, 100, 100, 100, 110, 560))
            for m in list_materials():
                self.tree_db.insert('', 'end', values=(
                    m['name'], m['density'], m['tensile_mpa'], m['flexural_mpa'],
                    '%d ~ %d' % m['print_temp'], m['notes']))
        elif k == 'mode':
            self._set_db_cols(('name', 'id', 'kw', 'mech', 'prev', 'con'),
                              ('失效模式', '编号', '现象关键词', '发生机理', '规避措施', '派生约束'),
                              (150, 150, 240, 420, 420, 180))
            for m in list_failure_modes():
                con = m.get('constraint')
                self.tree_db.insert('', 'end', values=(
                    m['name'], m['id'], '、'.join(m['keywords'][:8]),
                    m['mechanism'], m['prevention'],
                    con[0] if con else ''))

    # ============================================================ 导出
    def export_stl(self):
        if not self.design:
            return
        d = filedialog.askdirectory(title='选择 STL 输出文件夹')
        if not d:
            return
        try:
            res = generate_all_parts(self.design, d)
        except Exception as e:
            messagebox.showerror('导出失败', str(e))
            return
        s = res['summary']
        msg = '已导出 %d 个零件到:\n%s\n\n水密: %s\n超出平台: %s' % (
            s['part_count'], d,
            '全部通过' if not s['not_watertight'] else '、'.join(s['not_watertight']),
            '无' if not s['oversize'] else '、'.join(s['oversize']))
        if s.get('notes'):
            msg += '\n\n' + '\n'.join(s['notes'])
        messagebox.showinfo('导出完成', msg)
        self.status('STL 已导出到 %s' % d)

    def export_bom(self, fmt):
        if not self.bom:
            return
        ext = '.csv' if fmt == 'csv' else '.txt'
        p = filedialog.asksaveasfilename(
            title='导出材料清单', defaultextension=ext,
            initialfile='%s_材料清单%s' % (self.design['name'], ext),
            filetypes=[('CSV', '*.csv')] if fmt == 'csv' else [('文本文件', '*.txt')])
        if not p:
            return
        try:
            if fmt == 'csv':
                bom_to_csv(self.bom, p)
            else:
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(bom_to_text(self.bom))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))
            return
        self.status('材料清单已导出: %s' % p)

    def export_all(self):
        if not self.design:
            return
        d = filedialog.askdirectory(title='选择导出目录 (将创建 STL / 图纸 / 清单 / 报告)')
        if not d:
            return
        name = self.design['name']
        try:
            stl_dir = os.path.join(d, 'STL')
            res = generate_all_parts(self.design, stl_dir)
            bom_to_csv(self.bom, os.path.join(d, '%s_材料清单.csv' % name))
            with open(os.path.join(d, '%s_材料清单.txt' % name), 'w',
                      encoding='utf-8') as f:
                f.write(bom_to_text(self.bom))
            with open(os.path.join(d, '%s_推理链.txt' % name), 'w',
                      encoding='utf-8') as f:
                f.write(self.design['trace'].to_text())
            with open(os.path.join(d, '%s_设计报告.txt' % name), 'w',
                      encoding='utf-8') as f:
                f.write(self._report_text(res))
            pl = build_placement(res, self.design)
            loc = generate_location_drawings(self.design, res, pl)
            eng = generate_drawings(self.design, res)
            drawings = dict(loc)
            drawings.update(eng)
            ndwg, _ = save_drawings(drawings, os.path.join(d, '图纸'))
            placement_to_csv(pl, os.path.join(d, '%s_装配位置表.csv' % name))
            with open(os.path.join(d, '%s_装配位置表.txt' % name), 'w',
                      encoding='utf-8') as f:
                f.write(placement_to_text(pl, self.design))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))
            return
        messagebox.showinfo('导出完成',
                           '已导出到:\n%s\n\n· STL/  %d 个零件\n'
                           '· 图纸/  %d 张装配定位图 + 三视图 (%d 个 SVG + DXF 文件)\n'
                           '· 装配位置表 CSV + TXT (编号 ↔ 坐标 ↔ STL)\n'
                           '· 材料清单 CSV + TXT\n· 推理链\n· 设计报告' %
                           (d, res['summary']['part_count'], len(drawings), ndwg))
        self.status('全部文件已导出到 %s' % d)

    def _report_text(self, cad):
        d = self.design
        L = []
        A = L.append
        A('=' * 78)
        A('  %s  设计报告' % d['name'])
        A('=' * 78)
        A('生成时间: %s    量级: %s    迭代 %d 次' %
          (d['generated_at'], d['class_name'], d['iterations']))
        A('')
        A('【总体】')
        A('  起飞总重 MTOW      %.3f kg' % d['mtow_kg'])
        A('  空机重量           %.3f kg' % d['empty_kg'])
        A('  有效载荷           %.3f kg' % d['payload_kg'])
        A('  翼展 / 机翼面积    %.3f m / %.4f m²' % (d['wing']['span'], d['wing']['area']))
        A('  展弦比 / MAC       %.2f / %.0f mm' % (d['wing']['ar'], d['wing']['mac'] * 1000))
        A('  翼型               %s' % d['wing']['airfoil']['name'])
        A('')
        A('【性能】')
        pf = d['performance']
        for k, lab in (('v_stall', '失速速度 m/s'), ('v_cruise', '巡航速度 m/s'),
                       ('v_max', '最大速度 m/s'), ('climb_rate', '爬升率 m/s'),
                       ('endurance_h', '续航 h'), ('range_km', '航程 km'),
                       ('glide_ratio', '滑翔比'), ('takeoff_roll', '起飞滑跑 m'),
                       ('landing_roll', '着陆滑跑 m'),
                       ('prop_clearance_mm', '桨离地间隙 mm')):
            A('  %-18s %.2f' % (lab, pf.get(k, 0)))
        A('')
        A('【动力】')
        pr = d['propulsion']
        A('  电机   %s  KV=%d  %.0f W' % (pr['motor']['id'], pr['motor']['kv'],
                                         pr['motor']['max_power_w']))
        A('  螺旋桨 %s' % pr['prop']['id'])
        A('  电调   %s' % pr['esc']['id'])
        A('  电池   %s' % pr['battery']['id'])
        A('  推重比 %.2f   巡航油门 %.0f%%' % (pr['thrust_to_weight'],
                                             pr['cruise_throttle'] * 100))
        A('')
        A('【稳定性与结构】')
        st, sc = d['stability'], d['structure']
        A('  重心 / 中性点      %.3f / %.3f MAC' % (st['x_cg'], st['x_np']))
        A('  静稳定裕度         %.1f%%' % (st['sm'] * 100))
        A('  主梁               %s x%d  挠度 %.2f%%  应力 %.0f MPa' %
          (sc['spar']['id'], sc.get('spar_count', 1), sc['deflection_ratio'] * 100,
           sc['stress_mpa']))
        A('  颤振裕度           %.2f' % sc['flutter_margin'])
        A('')
        A('【故障知识库规避校验】')
        for x in d['fault_check']['passed']:
            A('  ✔ %s: %s' % (x['name'], x['msg']))
        for x in d['fault_check']['violations']:
            A('  ✖ %s: %s' % (x['name'], x['msg']))
        A('')
        A('【3D 打印】')
        s = cad['summary']
        A('  零件数 %d   打印件总质量 %.0f g   预计 %.1f h' %
          (s['part_count'], s['total_mass_g'], s['total_time_h']))
        A('  材料 %s (蒙皮) / %s (骨架)   壁厚 %.1f mm   平台 %.0f×%.0f×%.0f' %
          (s['material'], s['frame_material'], s['wall_mm'], *s['bed_mm']))
        A('  水密检查: %s' % ('全部通过' if not s['not_watertight']
                             else '、'.join(s['not_watertight'])))
        for n in s.get('notes', []):
            A('  注意: %s' % n)
        A('')
        A('【装配定位与零件图纸】')
        pl = self.placement
        if pl and self.drawings:
            A('  打印零件            %d 个, 分 %d 个装配分区' % (pl['total'], len(pl['zones'])))
            A('  分区顺序            %s' %
              ' → '.join('%s %s' % (z['zone'], z['name']) for z in pl['zones']))
            A('  编号规则            部件缩写-两位序号 (如 WL-03); 气泡数字 = 编号末两位')
            A('  坐标基准            ' + pl['origin_note'])
            A('  图纸张数            %d 张 A4 (装配定位图 + 总装三视图 + 单件工程图)' %
              len(self.drawings))
            A('  图纸格式            SVG (矢量, 可打印/转 PDF) + DXF R12 (CAD 可编辑)')
            A('  生成规则            STL 网格正交投影 → 背面剔除 → 可见边界边提取; '
              '位置由包围盒与接触规则推导 (非 AI)')
            A('  查装方法            分区总览找分区 → 分区定位图找编号气泡 → '
              '装配位置表查坐标/相邻件/安装说明')
        else:
            A('  尚未生成')
        A('')
        A('【成本】')
        b = self.bom
        A('  成本模式              %s' % ('节约成本' if b.get('cost_saving') else '标准配置'))
        A('  节约后采购参考总价      %.0f 元' % b['total_cost'])
        A('  标准配置参考总价        %.0f 元' % b['standard_cost'])
        A('  全配置 (含可选升级)     %.0f 元' % b['full_cost'])
        if b.get('cost_saving'):
            A('  相对标准配置节省        %.0f 元 (%.1f%%)' %
              (b['saving'], b['saving_pct']))
        A('  备选/升级项            %d 项 (未计入总价, 可按需加回)' %
          len(b.get('optional_items', [])))
        A('  成本优化规则 (显式规则, 无 AI):')
        for r in b.get('cost_rules', []):
            A('    · %s' % r)
        A('')
        A('【材料清单】')
        A(bom_to_text(self.bom))
        A('')
        A('=' * 78)
        A('  说明: 本报告由规则化工程计算生成, 不含 AI 推理。')
        A('  首次飞行前请完成: 重心实测与配平、舵面极性检查、动力地面测试、')
        A('  结构静力与模态验证、低高度通场试飞。')
        A('=' * 78)
        return '\n'.join(L)

    # ------------------------------------------------------------ 关闭
    def _on_close(self):
        try:
            self.kb.save()
        except Exception:
            pass
        self.destroy()


class _ToolTip:
    def __init__(self, widget, text):
        self.w = widget
        self.text = text
        self.tip = None
        widget.bind('<Enter>', self._show)
        widget.bind('<Leave>', self._hide)

    def _show(self, e=None):
        if self.tip or not self.text:
            return
        x = self.w.winfo_rootx() + 20
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.tip = tk.Toplevel(self.w)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry('+%d+%d' % (x, y))
        tk.Label(self.tip, text=self.text, bg='#2b3440', fg='#ffffff',
                 font=FONT_S, justify='left', padx=8, pady=5,
                 wraplength=340).pack()

    def _hide(self, e=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


def main():
    app = App()
    app.mainloop()


if __name__ == '__main__':
    main()
