# -*- coding: utf-8 -*-
"""
零件装配定位 (规则驱动, 无 AI)
================================
回答"哪个零件该装在哪": 从每个打印零件的 STL 全局坐标包围盒出发,
按显式规则分组、编号、排装配顺序、找相邻对接件、给安装说明,
供装配定位图与装配位置表使用。

坐标基准 (与 STL 文件完全一致, 单位 mm):
  X  机身纵向, 机头在 -X 方向, 机尾在 +X 方向
  Y  展向, 机身中心线 Y=0, -Y 为左翼, +Y 为右翼
  Z  高度, 向上为 +Z
"""
import csv
import io

# 部件分组: (组前缀, 中文名, 装配序, 安装说明)
GROUPS = {
    'F':  ('机身段',     1, '相邻段对接面涂 CA 胶 + 环氧; M4 定位销对齐; 预留动力/舵机线束通道'),
    'WL': ('左机翼段',   2, '碳管主梁贯穿内腔; 由翼根向翼尖按编号依次胶接; 根段用机翼插销定位'),
    'WR': ('右机翼段',   2, '碳管主梁贯穿内腔; 由翼根向翼尖按编号依次胶接; 根段用机翼插销定位'),
    'H':  ('平尾段',     3, '与机身尾部对接; 核对平尾安装角与尾力臂; 对接面涂环氧'),
    'V':  ('垂尾段',     3, '与机身尾部上表面对接; 保证垂尾垂直度; 对接面涂环氧'),
    'C':  ('控制面',     4, '用尼龙合页/铰链胶带连接; 装舵角与推拉杆; 通电后先核对舵面极性'),
    'G':  ('起落架',     5, '碳管支柱与分段滑橇拼接; 装 TPU 缓冲垫; 核对螺旋桨离地间隙'),
    'M':  ('电机座',     6, '与机身承力框连接; 核对拉力线与电机轴同心; 用骨架材料 (PETG) 打印'),
    'P':  ('螺旋桨',     7, '按电机轴旋向安装并紧固; 检查桨尖离地间隙; 超过平台时直接采购成品桨'),
}
GROUP_ORDER = ['F', 'WL', 'WR', 'H', 'V', 'C', 'G', 'M', 'P']
ZONE_LETTERS = {'F': 'A', 'WL': 'B', 'WR': 'C', 'H': 'D', 'V': 'E',
                'C': 'F', 'G': 'G', 'M': 'H', 'P': 'I'}


def group_of(name):
    """按零件名前缀判定所属部件组 (显式规则)"""
    if name == 'propeller':
        return 'P'
    if name == 'motor_mount':
        return 'M'
    if name.startswith('gear_strut') or name.startswith('skid'):
        return 'G'
    if '_ctrl_' in name or name.endswith('_ctrl') or name.startswith('htail_L_ctrl') \
            or name.startswith('htail_R_ctrl') or name.startswith('vtail_ctrl'):
        return 'C'
    if name.startswith('fuselage'):
        return 'F'
    if name.startswith('htail'):
        return 'H'
    if name.startswith('vtail'):
        return 'V'
    if name.startswith('wing_L'):
        return 'WL'
    if name.startswith('wing_R'):
        return 'WR'
    return 'F'


def _sort_key(name, center):
    """组内按安装位置排序: 机身/尾翼/起落架按 X, 机翼与控制面按离机身中心的距离"""
    g = group_of(name)
    if g in ('WL', 'WR'):
        return (abs(center[1]), center[0])
    if g == 'C':
        return (center[0], abs(center[1]))
    return (center[0], abs(center[1]))


def build_placement(cad, design=None):
    """
    生成装配定位数据。
    返回 {'items': [...], 'by_group': {...}, 'index': {name: 编号},
          'zones': [...], 'origin_note': str, 'total': int}
    每项: code/name/group/group_name/seq/center/size/bbox_min/bbox_max/
          mass_g/material/hollow/neighbors/note
    """
    items = []
    for name, m in cad['parts'].items():
        if name.startswith('_'):
            continue
        bmin, bmax = m.bounds()
        center = tuple((bmin[i] + bmax[i]) / 2 for i in range(3))
        size = tuple(bmax[i] - bmin[i] for i in range(3))
        info = cad['info'].get(name, {})
        items.append({
            'name': name, 'group': group_of(name),
            'center': center, 'size': size,
            'bbox_min': bmin, 'bbox_max': bmax,
            'mass_g': info.get('mass_g', 0),
            'material': info.get('material', ''),
            'hollow': info.get('hollow', False),
        })
    # 组内编号
    by_group = {}
    for g in GROUP_ORDER:
        arr = [it for it in items if it['group'] == g]
        arr.sort(key=lambda it: _sort_key(it['name'], it['center']))
        for i, it in enumerate(arr):
            it['code'] = '%s-%02d' % (g, i + 1)
            it['order'] = i + 1
        by_group[g] = arr

    index = {it['name']: it['code'] for it in items}

    # 相邻对接件: 两轴重叠 > 5 mm 且第三轴间隙 < 3 mm (显式几何规则)
    for it in items:
        near = []
        for other in items:
            if other is it:
                continue
            gap, overlap = [], []
            for ax in range(3):
                g = max(it['bbox_min'][ax] - other['bbox_max'][ax],
                        other['bbox_min'][ax] - it['bbox_max'][ax], 0.0)
                ov = min(it['bbox_max'][ax], other['bbox_max'][ax]) - \
                    max(it['bbox_min'][ax], other['bbox_min'][ax])
                gap.append(g)
                overlap.append(ov)
            touching = sum(1 for ax in range(3) if gap[ax] < 3.0) >= 1 and \
                sum(1 for ax in range(3) if overlap[ax] > 5.0) >= 2
            if touching:
                near.append((sum(gap), other))
        near.sort(key=lambda t: t[0])
        it['neighbors'] = [t[1]['code'] for t in near[:3]]
        g = it['group']
        it['group_name'], it['seq'], it['note'] = GROUPS[g]
        it['zone'] = ZONE_LETTERS[g]

    zones = []
    for g in GROUP_ORDER:
        arr = by_group[g]
        if not arr:
            continue
        lo = [min(it['bbox_min'][ax] for it in arr) for ax in range(3)]
        hi = [max(it['bbox_max'][ax] for it in arr) for ax in range(3)]
        zones.append({'group': g, 'zone': ZONE_LETTERS[g], 'name': GROUPS[g][0],
                      'count': len(arr), 'bbox_min': lo, 'bbox_max': hi,
                      'seq': GROUPS[g][1], 'note': GROUPS[g][2]})
    return {
        'items': items, 'by_group': by_group, 'index': index, 'zones': zones,
        'by_code': {it['code']: it for it in items},
        'origin_note': ('坐标与 STL 全局坐标系一致 (单位 mm): 机头在 -X, '
                        '机身中心线 Y=0, 向上为 +Z; 编号与 STL 文件名一一对应'),
        'total': len(items),
    }


def placement_to_csv(pl, path=None):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['编号', '零件名 (STL 文件名)', '部件', '分区', '装配序',
                 '中心 X mm', '中心 Y mm', '中心 Z mm',
                 '外形 X mm', '外形 Y mm', '外形 Z mm',
                 'X 范围 mm', 'Y 范围 mm', 'Z 范围 mm',
                 '质量 g', '材料', '相邻对接件编号', '安装说明'])
    for it in sorted(pl['items'], key=lambda x: (x['seq'], x['code'])):
        w.writerow([
            it['code'], it['name'], it['group_name'], it['zone'], it['seq'],
            '%.1f' % it['center'][0], '%.1f' % it['center'][1],
            '%.1f' % it['center'][2],
            '%.1f' % it['size'][0], '%.1f' % it['size'][1], '%.1f' % it['size'][2],
            '%.1f~%.1f' % (it['bbox_min'][0], it['bbox_max'][0]),
            '%.1f~%.1f' % (it['bbox_min'][1], it['bbox_max'][1]),
            '%.1f~%.1f' % (it['bbox_min'][2], it['bbox_max'][2]),
            '%.1f' % it['mass_g'], it['material'],
            ' / '.join(it['neighbors']), it['note']])
    txt = buf.getvalue()
    if path:
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            f.write(txt)
    return txt


def placement_to_text(pl, design=None):
    L = []
    L.append('=' * 100)
    L.append('  零 件 装 配 位 置 表 (编号 ↔ STL 文件 ↔ 安装位置)')
    L.append('=' * 100)
    if design:
        L.append('  机型: %s   量级: %s' % (design['name'], design['class_name']))
    L.append('  ' + pl['origin_note'])
    L.append('  装配顺序: ' + ' → '.join('%d %s' %
             (GROUPS[g][1], GROUPS[g][0]) for g in GROUP_ORDER
             if pl['by_group'].get(g)))
    L.append('')
    L.append('  【分区总览】')
    L.append('  %-4s %-10s %5s   %-28s %s' % ('分区', '部件', '件数', '坐标范围 (mm)', '安装要点'))
    for z in pl['zones']:
        rng = 'X %.0f~%.0f  Y %.0f~%.0f  Z %.0f~%.0f' % (
            z['bbox_min'][0], z['bbox_max'][0], z['bbox_min'][1],
            z['bbox_max'][1], z['bbox_min'][2], z['bbox_max'][2])
        L.append('  %-4s %-10s %5d   %-28s %s' %
                 (z['zone'], z['name'], z['count'], rng, z['note'][:38]))
    L.append('')
    L.append('  【逐件定位】')
    L.append('  %-8s %-22s %-9s %4s  %-27s %-8s %s' %
             ('编号', '零件名 (STL)', '部件', '顺序', '中心坐标 X / Y / Z (mm)',
              '质量 g', '相邻件'))
    L.append('  ' + '-' * 96)
    for it in sorted(pl['items'], key=lambda x: (x['seq'], x['code'])):
        L.append('  %-8s %-22s %-9s %4d  %8.1f /%8.1f /%8.1f  %7.1f  %s' %
                 (it['code'], it['name'][:22], it['group_name'], it['seq'],
                  it['center'][0], it['center'][1], it['center'][2],
                  it['mass_g'], ' / '.join(it['neighbors'])))
        L.append('  %-8s └ %s' % ('', it['note']))
    L.append('')
    L.append('=' * 100)
    L.append('  共 %d 个打印零件; 图纸上的编号气泡与表中编号、STL 文件名一一对应。' %
             pl['total'])
    L.append('=' * 100)
    return '\n'.join(L)
