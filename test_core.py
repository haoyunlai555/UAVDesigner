# -*- coding: utf-8 -*-
"""核心引擎冒烟测试"""
import sys, os, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from uavdesigner.core.design import design_aircraft
from uavdesigner.core.faults import FaultKnowledgeBase
from uavdesigner.core.cad.aircraft import generate_all_parts
from uavdesigner.core.bom import build_bom, bom_to_text

KB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uavdesigner', 'data', 'fault_kb.json')

def run(cls, **kw):
    print('\n' + '#' * 78)
    print('###  量级: %s  %s' % (cls, kw))
    print('#' * 78)
    req = {'cls': cls}
    req.update(kw)
    kb = FaultKnowledgeBase(KB_PATH)
    d = design_aircraft(req, kb)
    print('MTOW %.3f kg | 翼展 %.3f m | S %.4f m2 | AR %.2f | MAC %.0f mm' %
          (d['mtow_kg'], d['wing']['span'], d['wing']['area'], d['wing']['ar'],
           d['wing']['mac']*1000))
    print('翼型 %s | CD0 %.5f | e %.3f | L/Dmax %.2f' %
          (d['wing']['airfoil']['name'], d['aero']['cd0'], d['aero']['e'], d['aero']['ld_max']))
    pf = d['performance']
    print('Vs %.2f | Vcruise %.1f | Vmax %.1f | 爬升 %.2f m/s | 续航 %.2f h | 航程 %.0f km' %
          (pf['v_stall'], pf['v_cruise'], pf['v_max'], pf['climb_rate'],
           pf['endurance_h'], pf['range_km']))
    print('电机 %s + 桨 %s | 电池 %s' %
          (d['propulsion']['motor']['id'], d['propulsion']['prop']['id'],
           d['propulsion']['battery']['id']))
    print('静稳定裕度 %.1f%% | 配平 %.1f deg | V_v %.4f | V_h %.3f' %
          (d['stability']['sm']*100, d['stability']['elevator_trim_deg'],
           d['tail']['vv'], d['tail']['vh']))
    print('主梁 %s | 挠度 %.2f%% | 应力 %.0f MPa | 颤振裕度 %.2f' %
          (d['structure']['spar']['id'], d['structure']['deflection_ratio']*100,
           d['structure']['stress_mpa'], d['structure']['flutter_margin']))
    print('舵机 %s x%d | 铰链力矩 %.3f Nm' %
          (d['servos']['servo']['id'], d['servos']['count'], d['servos']['hinge_moment']))
    v = d['fault_check']['violations']
    print('约束违反 %d 项 / 通过 %d 项' % (len(v), len(d['fault_check']['passed'])))
    for x in v:
        print('   ✖ %s: %s' % (x['name'], x['msg']))
    return d

try:
    for cls, kw in [('small', {}),
                    ('small', {'payload_kg': 0.6, 'endurance_h': 1.2, 'priority': 'endurance'}),
                    ('medium', {}),
                    ('medium', {'payload_kg': 3.0, 'endurance_h': 3.0}),
                    ('large', {})]:
        d = run(cls, **kw)
    print('\n\n=== CAD 测试 ===')
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out_test')
    res = generate_all_parts(d, out)
    s = res['summary']
    print('零件数 %d | 总质量 %.0f g | 打印时间 %.1f h | 总体积 %.0f cm3' %
          (s['part_count'], s['total_mass_g'], s['total_time_h'], s['total_volume_cm3']))
    bad = [(k, v['open_edges']) for k, v in res['info'].items() if not v['watertight']]
    print('非水密零件: %s' % (bad if bad else '无 (全部水密)'))
    over = [(k, v['size_mm']) for k, v in res['info'].items() if not v['fits_bed']]
    print('超出打印平台: %s' % (over if over else '无'))
    for k, v in sorted(res['info'].items()):
        print('  %-22s %7.0f cm3  %6.1f g  %5.1f h  %s' %
              (k, v['volume_cm3'], v['mass_g'], v['time_h'],
               '%.0fx%.0fx%.0f' % v['size_mm']))
    bom = build_bom(d, res)
    print('\nBOM 合计 %.0f 元, %d 项' % (bom['total_cost'], len(bom['items'])))
    print('\n全部测试通过 ✓')
except Exception:
    traceback.print_exc()
    sys.exit(1)
