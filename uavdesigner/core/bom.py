# -*- coding: utf-8 -*-
"""
材料清单 (BOM) 生成与成本优化
================================
根据设计结果与 3D 打印零件清单, 生成完整采购/制造清单。

【节约成本模式 —— 全部为显式规则, 无 AI】
  C1 打印件逐件计价, 耗材项只计 15% 支撑/损耗补差, 消除重复计价。
  C2 清单按「必需 / 建议 / 可选」三级分类; 节约模式只计入「必需」项。
  C3 备用件 (备用电池/备用桨/备用碳管) 与可选航电不计入采购总价。
  C4 航电采用经济版成套清单, 标准版升级项列入备选清单供人工加回。
  C5 主梁按设计给出的并联根数如实计价, 不低报材料用量。
  C6 安全底线不削减: 灭火毯、电池安全袋、电流/低压监测、舵机与
     结构设计给出的规格与数量均保持不变, 故障知识库硬约束优先于成本。
"""
import csv
import io

from .propulsion import SERVO_DB, ESC_DB, CARBON_TUBE_DB

# 采购等级
ESSENTIAL = '必需'
RECOMMENDED = '建议'
OPTIONAL = '可选'

# 参考单价 (人民币), 仅供估算
PRICE_REF = {
    'PLA': 0.09, 'LW-PLA': 0.16, 'PETG': 0.10, 'ABS': 0.09, 'ASA': 0.14,
    'PA-CF': 0.42, 'PC': 0.28, 'TPU95A': 0.14,           # 元/克
}

# 标准航电配置 (按量级给出完整/工业级成套清单)
AVIONICS_BY_CLASS = {
    'small': [
        ('飞控 (Pixhawk Mini / Matek F405 类)', '1', 650, '含 IMU/气压计, 支持定点与自动航线'),
        ('GPS/罗盘模块', '1', 180, '与飞控配套, 注意磁罗盘远离大电流线'),
        ('接收机 (ELRS 2.4G)', '1', 95, '配合遥控器'),
        ('遥控器 (6 通道以上)', '1', 420, '含摇杆与显示'),
        ('数传电台 (915M/433M)', '1', 220, '可选, 用于地面站遥测'),
        ('电流计/电压检测', '1', 45, '飞控供电与电量监测'),
        ('BB 响/低压报警器', '1', 25, '安全冗余'),
        ('螺旋桨备用桨', '2', 35, '至少备 2 只'),
    ],
    'medium': [
        ('飞控 (Pixhawk 6C / CUAV X7 类)', '1', 2200, '工业级, 三冗余 IMU'),
        ('RTK GPS 模块', '1', 1800, '测绘级定位'),
        ('接收机 (ELRS 868M/2.4G)', '1', 150, '长距离链路'),
        ('遥控器 (8 通道以上)', '1', 900, '含遥测回传'),
        ('数传电台 (1W 以上)', '1', 680, '远距离遥测'),
        ('图传 (5.8G 1W)', '1', 420, '可选, 巡检用'),
        ('地面站软件授权', '1', 0, 'QGroundControl / Mission Planner 免费'),
        ('电流计 (100A 级)', '1', 180, '与电调配套'),
        ('备用螺旋桨', '2', 120, '至少备 2 只'),
    ],
    'large': [
        ('飞控 (Pixhawk 6X / 工业级三冗余)', '1', 6800, '双余度以上'),
        ('RTK/PPK GNSS', '1', 4500, '测绘级'),
        ('接收机 (工业级 900M)', '1', 420, '远距离'),
        ('遥控器 (工业级 12 通道)', '1', 2600, '含遥测'),
        ('数传电台 (5W)', '1', 1900, '远距离遥测'),
        ('图传 (高清 1080P)', '1', 1600, '巡检用'),
        ('ADS-B / 空中防撞', '1', 1500, '空域安全'),
        ('备用螺旋桨', '2', 380, '至少备 2 只'),
        ('应急降落伞', '1', 2400, '安全冗余'),
    ],
}

# 经济航电配置 (试制机/验证机最低可用成套清单)
# (名称, 数量, 单价, 说明)
AVIONICS_ECONOMY_BY_CLASS = {
    'small': [
        ('飞控 (Matek F405 / Pixhawk Mini 类)', '1', 260, '开源飞控, 含 IMU/气压计'),
        ('GPS/罗盘模块 (M8N)', '1', 120, '与飞控配套'),
        ('接收机 (ELRS 2.4G)', '1', 95, '配合遥控器'),
        ('遥控器 (6 通道)', '1', 220, '基础遥控链路'),
        ('电流计/电压检测', '1', 45, '飞控供电与电量监测, 安全必需'),
        ('BB 响/低压报警器', '1', 25, '安全必需'),
    ],
    'medium': [
        ('飞控 (Pixhawk 6C / 同等开源飞控)', '1', 900, '单飞控, 满足自动航线'),
        ('GPS/罗盘模块 (M8N)', '1', 260, '常规 GPS 定位'),
        ('接收机 (ELRS 868M/2.4G)', '1', 150, '长距离链路'),
        ('遥控器 (8 通道)', '1', 480, '含基础遥测'),
        ('电流计 (100A 级)', '1', 180, '与电调配套, 安全必需'),
        ('地面站软件', '1', 0, 'QGroundControl / Mission Planner 免费'),
    ],
    'large': [
        ('飞控 (Pixhawk 6X 单飞控)', '1', 2200, '满足自动航线与基本双 IMU'),
        ('GNSS/罗盘 (M9N 双模)', '1', 620, '米级定位, 非测绘级'),
        ('接收机 (工业级 900M)', '1', 420, '远距离'),
        ('遥控器 (12 通道)', '1', 1200, '含遥测'),
        ('数传电台 (1W)', '1', 680, '基础遥测链路'),
        ('电流计 (300A 级)', '1', 300, '与电调配套, 安全必需'),
        ('BB 响/低压报警器', '1', 60, '低压告警, 安全必需'),
    ],
}

# 成本优化规则说明 (进入推理链/报告, 可人工复核)
COST_RULES = [
    'C1 打印件逐件计价, 耗材项仅计 15% 支撑与损耗补差, 消除重复计价',
    'C2 清单分「必需/建议/可选」三级, 节约模式只计入「必需」项',
    'C3 备用电池、备用桨、备用碳管、可选工具与冗余航电移入备选清单 (不计价)',
    'C4 航电采用经济版成套清单, 标准版升级项在备选清单中可人工加回',
    'C5 碳管主梁按设计并联根数如实计价, 不低报材料用量',
    'C6 安全底线不削减: 舵机规格/数量、主梁规格、电流与低压监测、消防件均保留',
    'C7 故障知识库派生的硬约束 (力矩/热/挠度/电流等) 优先于成本优化',
]
ECONOMY_NOTE = ('经济航电适用于试制机与验证机; 进入量产、超视距或人口密集区'
                '作业时, 应按标准配置升级并做可靠性验证。')


def _collect_items(design, cad_result, cost_saving):
    """按指定成本模式收集全部候选清单项 (含「必需/建议/可选」等级标记)。
    本函数只做清单枚举与单价估算, 不做分级筛选。"""
    all_items = []
    p = design['propulsion']
    cls = design['cls']
    material = design['materials']['material']
    struct = design['structure']
    servo = design['servos']['servo']
    n_servo = design['servos']['count']
    req = design['requirements']

    def add(group, name, spec, qty, unit, unit_price, note='',
            level=ESSENTIAL):
        try:
            qty_f = float(qty)
        except (TypeError, ValueError):
            qty_f = 1.0
        all_items.append({
            'group': group, 'name': name, 'spec': spec,
            'qty': qty_f, 'unit': unit,
            'unit_price': round(float(unit_price), 2),
            'total': round(float(unit_price) * qty_f, 2),
            'note': note, 'level': level,
        })

    # ------------------------------------------------ 3D 打印件 (C1)
    mat_price = PRICE_REF.get(material['id'], 0.12)
    has_parts = False
    if cad_result:
        info = cad_result['info']
        for name, e in sorted(info.items()):
            if name.startswith('_'):
                continue
            has_parts = True
            add('3D 打印件', name,
                '%.0f×%.0f×%.0f mm, %s' % (e['size_mm'][0], e['size_mm'][1],
                                             e['size_mm'][2], material['name']),
                round(e['mass_g'], 1), 'g', mat_price,
                '打印时间约 %.1f h' % e['time_h'])
        total_filament = cad_result['summary']['total_mass_g']
    else:
        total_filament = 0.0

    # 逐件已按质量计价; 此处只补计 15% 支撑/损耗, 不再重复计全量耗材
    if has_parts:
        add('3D 打印件', '打印耗材 (支撑与损耗补差)',
            '%s, 壁厚 %.1f mm' % (material['name'], design['materials']['wall_mm']),
            round(total_filament * 0.15, 0), 'g', mat_price,
            'C1: 打印件已逐件计价, 此处仅补 15% 支撑/损耗, 避免重复计价')
    else:
        add('3D 打印件', '打印耗材 (总)',
            '%s, 壁厚 %.1f mm' % (material['name'], design['materials']['wall_mm']),
            round(max(total_filament * 1.15, 50.0), 0), 'g', mat_price,
            '未生成零件明细, 按估算全量计 (含 15% 支撑与损耗)')

    # ------------------------------------------------ 碳纤维骨架 (C5)
    tube = struct['spar']
    spar_n = int(struct.get('spar_count', 1) or 1)
    spar_len = design['wing']['span'] + design['fuselage']['diameter'] * 0.6
    tube_price = tube['mass_per_m_g'] * 0.38          # 元/米 (约 0.38 元/克)
    add('碳纤维骨架', '碳管主梁', '%s (外径 %.0f mm / 内径 %.0f mm), 共 %d 根' %
        (tube['id'], tube['od_mm'], tube['id_mm'], spar_n),
        round(spar_len * spar_n * 1000, 0), 'mm', tube_price / 1000.0,
        '贯通翼展并伸入机身; C5 按设计并联根数如实计价')
    add('碳纤维骨架', '碳管主梁 (备用)', '%s x%d' % (tube['id'], spar_n), 1, '套',
        tube_price * spar_len * spar_n, 'C3 备用件, 试制阶段可暂不采购',
        level=RECOMMENDED)
    # 机身纵向碳管
    fus_tube = CARBON_TUBE_DB[min(2, len(CARBON_TUBE_DB) - 1)]
    add('碳纤维骨架', '机身纵向碳管', fus_tube['id'],
        round(design['fuselage']['length'] * 1.0, 0), 'mm',
        fus_tube['mass_per_m_g'] * 0.38 / 1000.0,
        'C3 可选, 提高机身抗弯刚度', level=OPTIONAL)

    # ------------------------------------------------ 动力系统 (C3)
    add('动力系统', '无刷电机', '%s (KV=%d, %.0f W, %.0f A)' %
        (p['motor']['id'], p['motor']['kv'], p['motor']['max_power_w'],
         p['motor']['max_current_a']),
        1, '个', _motor_price(p['motor']['max_power_w']))
    add('动力系统', '螺旋桨 (装机)', p['prop']['id'] + ' (%d 叶)' % p['prop']['blades'],
        1, '只', _prop_price(p['prop']['diameter_in']), '装机必需')
    add('动力系统', '螺旋桨 (备用)', p['prop']['id'], 1, '只',
        _prop_price(p['prop']['diameter_in']), 'C3 易损备件, 可后续补购',
        level=RECOMMENDED)
    add('动力系统', '电调 (ESC)', '%s (持续 %.0f A, 支持 %dS, BEC %.0f V/%.0f A)' %
        (p['esc']['id'], p['esc']['cont_a'], p['esc']['cells_max'],
         p['esc']['bec_v'], p['esc']['bec_a']),
        1, '个', p['esc'].get('price_cny', 200))
    batt_price = _battery_price(p['battery']['capacity_mah'], p['battery']['cells'])
    add('动力系统', '电池 (装机)', '%s (%dS %.0f mAh %dC, %.0f g, %.1f Wh)' %
        (p['battery']['id'], p['battery']['cells'], p['battery']['capacity_mah'],
         p['battery']['c_rate'], p['battery']['mass_g'],
         p['battery']['capacity_mah'] / 1000.0 * p['battery']['cells'] * 3.7),
        1, '块', batt_price, '装机必需, 规格由续航能量需求确定')
    add('动力系统', '电池 (备用)', p['battery']['id'], 1, '块', batt_price,
        'C3 备用电池单价高, 试制阶段可暂不采购', level=RECOMMENDED)
    add('动力系统', '平衡充电器', '支持 %dS 锂电' % p['battery']['cells'],
        1, '台', 180 + 30 * p['battery']['cells'])
    add('动力系统', '电池固定绑带/魔术贴', '25 mm 宽', 2, '条', 8)
    add('动力系统', 'XT60/XT90 插头', '与电池匹配', 2, '对', 12,
        '节约模式按 1 装机 + 1 备用计')
    add('动力系统', '硅胶线', '12AWG 硅胶线 (红黑各 1 m)', 2, 'm', 9)

    # ------------------------------------------------ 舵机与舵面连接 (C6 不削减)
    add('舵面与舵机', '舵机', '%s (%.1f kg·cm, %.0f g)' %
        (servo['id'], servo['torque_kgcm'], servo['mass_g']),
        n_servo, '个', servo.get('price_cny', 60),
        'C6 规格与数量由铰链力矩及故障知识库约束确定, 不得降级')
    add('舵面与舵机', '舵机延长线', '20 cm', n_servo, '根', 6)
    add('舵面与舵机', '舵角 (控制摇臂)', '与舵机配套', n_servo, '个', 8)
    add('舵面与舵机', '推拉杆', '碳杆 %.0f mm' % (design['wing']['mac'] * 1000 * 0.5),
        n_servo, '根', 10)
    add('舵面与舵机', '推拉杆球头/卡扣', 'M2', n_servo * 2, '个', 2)
    add('舵面与舵机', '合页 (铰链)', '尼龙合页 20 mm',
        max(4, n_servo * 2), '片', 3)
    add('舵面与舵机', '舵面胶带 (铰链加强)', '透明强力胶带 50 mm', 1, '卷', 15)

    # ------------------------------------------------ 航电 (C4)
    if cost_saving:
        for (name, qty, price, note) in AVIONICS_ECONOMY_BY_CLASS.get(cls, []):
            add('航电系统', name, '', qty, '套', price, note)
        # 标准配置中未采用的项目列为可人工加回的升级项
        # (只跳过与经济清单完全同名同规格的项, 高端版本仍作为升级项列出)
        eco_names = set(n for n, _, _, _ in
                         AVIONICS_ECONOMY_BY_CLASS.get(cls, []))
        for (name, qty, price, note) in AVIONICS_BY_CLASS.get(cls, []):
            if name in eco_names or price <= 0:
                continue
            add('航电系统', name, '', qty, '套', price,
                'C4 标准配置升级项 (节约模式未计入); ' + note,
                level=OPTIONAL)
    else:
        for (name, qty, price, note) in AVIONICS_BY_CLASS.get(cls, []):
            add('航电系统', name, '', qty, '套', price, note,
                level=OPTIONAL if ('可选' in note or '备用' in name) else ESSENTIAL)

    # ------------------------------------------------ 结构连接
    fus_d = design['fuselage']['diameter'] * 1000
    add('结构连接', '环氧树脂胶', 'AB 环氧 (30 分钟固化)', 1, '组', 45,
        '碳管/打印件结构粘接必需')
    add('结构连接', '瞬间胶 (CA)', '中粘度 + 催干剂', 1, '套', 28)
    add('结构连接', '尼龙螺丝', 'M3 螺丝螺母套装', 1, '盒', 35)
    add('结构连接', '热缩管', '多规格套装', 1, '套', 15)
    add('结构连接', '玻璃纤维布', '50 mm 宽 (局部加强)', 1, 'm', 18,
        'C3 局部加强件, 首飞验证后可再补', level=RECOMMENDED)
    add('结构连接', '3M 结构胶带', '用于蒙皮/加强', 1, '卷', 45,
        'C3 可选, 可用胶带替代品', level=OPTIONAL)
    add('结构连接', '机翼插销/定位销', 'M4 圆柱销 %.0f mm' % (fus_d * 0.8),
        4, '根', 6)

    # ------------------------------------------------ 起落架
    if req.get('landing_gear') not in ('无', 'none', False, None):
        add('起落架', '碳管起落架', '或使用打印滑橇', 1, '套',
            {'small': 60, 'medium': 160, 'large': 480}[cls])
        add('起落架', 'TPU 缓冲垫', '打印件, 吸收着陆冲击', 4, '个', 0)

    # ------------------------------------------------ 安全与工具 (C6 保留安全底线)
    add('安全与工具', '灭火毯/灭火器', '锂电火灾应急', 1, '件', 120,
        'C6 锂电安全底线, 不削减')
    add('安全与工具', '电池安全袋', '充电/存放用', 1, '个', 45,
        'C6 锂电安全底线, 不削减')
    add('安全与工具', '内六角扳手套装', '1.5~5 mm', 1, '套', 35,
        'C3 通用工具, 有则无需重复采购', level=OPTIONAL)
    add('安全与工具', '电子秤', '称重核对 CG', 1, '台', 60,
        'C3 建议共用现有工具', level=RECOMMENDED)

    return all_items, total_filament


def build_bom(design, cad_result=None, cost_saving=None):
    """
    生成 BOM 并按成本规则筛选。

    cost_saving: 是否启用节约成本模式; None = 读 design['requirements'] 中的设定,
                 缺省为 True (默认尽量节约成本)。
    返回 dict:
      items          计入采购总价的项
      groups          按分组归类的 items
      optional_items  备选/升级项 (不计入总价)
      total_cost      当前模式采购参考总价
      standard_cost   关闭节约模式、按标准配置采购的参考总价 (对照基准)
      full_cost       当前清单 + 全部备选/升级项的参考总价
      saving / saving_pct / cost_rules / cost_saving / printed_mass_g
    每项: {group, name, spec, qty, unit, unit_price, total, note, level}
    """
    if cost_saving is None:
        cost_saving = bool(design.get('requirements', {}).get('cost_saving', True))
    cost_saving = bool(cost_saving)

    all_items, total_filament = _collect_items(design, cad_result, cost_saving)
    # 对照基准: 同一设计、关闭节约模式时的完整标准配置清单
    std_items = (_collect_items(design, cad_result, False)[0]
                 if cost_saving else all_items)

    # ------------------------------------------------ 分级汇总
    if cost_saving:
        keep = {ESSENTIAL}
    else:
        keep = {ESSENTIAL, RECOMMENDED}
    items = [i for i in all_items if i['level'] in keep]
    optional_items = [i for i in all_items if i['level'] not in keep]

    total = sum(i['total'] for i in items)
    standard = sum(i['total'] for i in std_items
                   if i['level'] in (ESSENTIAL, RECOMMENDED))
    full = sum(i['total'] for i in all_items)

    groups = {}
    for i in items:
        groups.setdefault(i['group'], []).append(i)
    optional_groups = {}
    for i in optional_items:
        optional_groups.setdefault(i['group'], []).append(i)

    return {
        'items': items,
        'groups': groups,
        'optional_items': optional_items,
        'optional_groups': optional_groups,
        'total_cost': round(total, 2),
        'standard_cost': round(standard, 2),
        'full_cost': round(full, 2),
        'saving': round(standard - total, 2),
        'saving_pct': round((standard - total) / standard * 100, 1) if standard else 0.0,
        'cost_saving': cost_saving,
        'cost_rules': list(COST_RULES),
        'economy_note': ECONOMY_NOTE,
        'printed_mass_g': round(total_filament, 1),
    }


def _motor_price(power_w):
    if power_w <= 150:
        return 75
    if power_w <= 350:
        return 120
    if power_w <= 700:
        return 220
    if power_w <= 1500:
        return 420
    if power_w <= 3000:
        return 780
    if power_w <= 6000:
        return 1500
    if power_w <= 12000:
        return 3200
    return 6500


def _prop_price(d_in):
    if d_in <= 6:
        return 12
    if d_in <= 10:
        return 22
    if d_in <= 15:
        return 45
    if d_in <= 22:
        return 110
    if d_in <= 30:
        return 260
    return 520


def _battery_price(cap_mah, cells):
    return round(0.035 * cap_mah * cells / 100.0 * 10, 0)


# ============================================================ 导出
def bom_to_csv(bom, path=None):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['分组', '名称', '规格', '数量', '单位', '单价(元)', '小计(元)',
                '备注', '等级'])
    for i in bom['items']:
        w.writerow([i['group'], i['name'], i['spec'], i['qty'], i['unit'],
                    i['unit_price'], i['total'], i['note'],
                    i.get('level', ESSENTIAL)])
    w.writerow([])
    w.writerow(['', '采购清单合计 (节约后)' if bom.get('cost_saving') else '采购清单合计',
                 '', '', '', '', bom['total_cost'], '', ''])
    if bom.get('cost_saving'):
        w.writerow(['', '标准配置参考总价', '', '', '', '', bom['standard_cost'], '', ''])
        w.writerow(['', '节约金额', '', '', '', '', bom['saving'],
                    '%.1f%%' % bom['saving_pct'], ''])
    w.writerow([])
    w.writerow(['【备选/升级项 (不计入总价)】'])
    for i in bom.get('optional_items', []):
        w.writerow([i['group'], i['name'], i['spec'], i['qty'], i['unit'],
                    i['unit_price'], i['total'], i['note'], i.get('level', OPTIONAL)])
    w.writerow([])
    w.writerow(['【成本优化规则】'])
    for r in bom.get('cost_rules', []):
        w.writerow([r])
    txt = buf.getvalue()
    if path:
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            f.write(txt)
    return txt


def bom_to_text(bom):
    lines = []
    lines.append('=' * 96)
    lines.append('  材 料 清 单 (BOM)')
    lines.append('=' * 96)
    if bom.get('cost_saving'):
        lines.append('  成本模式: 节约成本 (只计入「必需」项)')
    else:
        lines.append('  成本模式: 标准配置 (必需 + 建议)')
    lines.append('')
    lines.append('【成本摘要】')
    lines.append('  节约后采购参考总价: %.2f 元' % bom['total_cost'])
    lines.append('  标准配置参考总价:   %.2f 元' % bom['standard_cost'])
    lines.append('  全配置 (含可选升级): %.2f 元' % bom['full_cost'])
    if bom.get('cost_saving'):
        lines.append('  相对标准配置节省:   %.2f 元 (%.1f%%)' %
                     (bom['saving'], bom['saving_pct']))
    lines.append('  3D 打印件总质量: %.0f g' % bom['printed_mass_g'])
    lines.append('')
    lines.append('【成本优化规则 (显式规则, 无 AI)】')
    for r in bom.get('cost_rules', []):
        lines.append('  · %s' % r)
    if bom.get('economy_note'):
        lines.append('  注: %s' % bom['economy_note'])

    for g, arr in bom['groups'].items():
        lines.append('')
        lines.append('【%s】' % g)
        lines.append('-' * 96)
        lines.append('%-26s %-34s %8s %-5s %10s' %
                     ('名称', '规格', '数量', '单位', '小计(元)'))
        for i in arr:
            lines.append('%-26s %-34s %8s %-5s %10s' %
                         (i['name'][:26], i['spec'][:34], i['qty'], i['unit'],
                          '%.2f' % i['total']))
            if i['note']:
                lines.append('%-26s └ %s' % ('', i['note']))
    opt = bom.get('optional_items', [])
    if opt:
        lines.append('')
        lines.append('【备选/升级项 (不计入总价, 可按需加回)】')
        lines.append('-' * 96)
        for i in opt:
            lines.append('%-26s %-8s %10s 元   %-30s' %
                         (i['name'][:26], i.get('level', OPTIONAL),
                          '%.2f' % i['total'], i['note'][:30]))
    lines.append('')
    lines.append('=' * 96)
    lines.append('  合计: %.2f 元' % bom['total_cost'])
    lines.append('=' * 96)
    return '\n'.join(lines)
