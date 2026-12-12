# -*- coding: utf-8 -*-
"""
参考机型数据库 (Reference Aircraft Database)
=============================================
收录电动固定翼无人机的真实/代表性机型参数与飞行数据。
这些数据是设计推理的"经验锚点": 设计引擎用它们统计出各量级的
翼载荷、展弦比、推重比、尾容量系数等取值范围, 再由公式反推具体尺寸。

数据字段说明
------------
name        机型名称
country     来源
cls         量级: 'small' | 'medium' | 'large'
span_m      翼展 (m)
area_m2     机翼参考面积 (m^2)
mtow_kg     最大起飞重量 (kg)
empty_kg    空机重量 (kg)
payload_kg  有效载荷 (kg)
motor_w     电机/动力最大功率 (W)
battery     电池规格描述
cruise_ms   巡航速度 (m/s)
stall_ms    失速速度 (m/s)
vmax_ms     最大速度 (m/s)
endurance_h 续航时间 (h)
range_km    航程 (km)
ld          最大升阻比
launch      起飞方式
layout      布局: 'conventional' | 'flyingwing' | 'canard' | 'vtol'
notes       说明
"""

REFERENCE_AIRCRAFT = [
    # ================================================== 小型 (MTOW < 3 kg)
    dict(name='E-flite UMX Habu SS', country='美国', cls='small',
         span_m=0.780, area_m2=0.072, mtow_kg=0.255, empty_kg=0.190, payload_kg=0.0,
         motor_w=60, battery='2S 300mAh', cruise_ms=22.0, stall_ms=9.5, vmax_ms=38.0,
         endurance_h=0.10, range_km=6, ld=7.5, launch='手抛', layout='conventional',
         notes='超小型涵道/常规布局电动固定翼, 室内外皆可, 展弦比低, 速度高。'),
    dict(name='E-flite UMX Timber', country='美国', cls='small',
         span_m=0.680, area_m2=0.058, mtow_kg=0.250, empty_kg=0.185, payload_kg=0.0,
         motor_w=50, battery='2S 300mAh', cruise_ms=13.0, stall_ms=6.5, vmax_ms=22.0,
         endurance_h=0.12, range_km=5, ld=9.0, launch='手抛', layout='conventional',
         notes='超轻手抛机, 翼载荷极低, 适合低速飞行与新手训练。'),
    dict(name='TBS Caipirinha 2', country='中国', cls='small',
         span_m=0.850, area_m2=0.115, mtow_kg=0.450, empty_kg=0.250, payload_kg=0.120,
         motor_w=120, battery='2S 800mAh', cruise_ms=14.0, stall_ms=7.0, vmax_ms=28.0,
         endurance_h=0.30, range_km=12, ld=11.0, launch='手抛', layout='flyingwing',
         notes='小型飞翼 FPV 机, 自稳定翼型, 展弦比中等。'),
    dict(name='Armattan Marmotte', country='加拿大', cls='small',
         span_m=1.060, area_m2=0.190, mtow_kg=1.200, empty_kg=0.720, payload_kg=0.350,
         motor_w=300, battery='3S 1300mAh', cruise_ms=18.0, stall_ms=8.0, vmax_ms=34.0,
         endurance_h=0.30, range_km=18, ld=10.0, launch='手抛', layout='conventional',
         notes='中型手抛 FPV 机, 碳纤/3D 打印混合结构, 结构强度高。'),
    dict(name='Multiplex EasyStar II', country='德国', cls='small',
         span_m=1.366, area_m2=0.270, mtow_kg=0.700, empty_kg=0.380, payload_kg=0.250,
         motor_w=120, battery='3S 1500mAh', cruise_ms=11.0, stall_ms=5.5, vmax_ms=18.0,
         endurance_h=0.50, range_km=18, ld=11.5, launch='手抛', layout='conventional',
         notes='经典入门机, 高单翼布局, 翼载荷低, 滑翔性能好。'),
    dict(name='Multiplex EasyGlider Electric', country='德国', cls='small',
         span_m=1.800, area_m2=0.400, mtow_kg=1.150, empty_kg=0.650, payload_kg=0.350,
         motor_w=350, battery='3S 2200mAh', cruise_ms=12.0, stall_ms=5.2, vmax_ms=22.0,
         endurance_h=0.80, range_km=32, ld=14.0, launch='手抛', layout='conventional',
         notes='电动滑翔机, 展弦比高, 升阻比优异, 适合长航时巡检。'),
    dict(name='ParkZone Radian', country='美国', cls='small',
         span_m=2.000, area_m2=0.360, mtow_kg=0.970, empty_kg=0.620, payload_kg=0.250,
         motor_w=280, battery='3S 1300mAh', cruise_ms=11.0, stall_ms=5.0, vmax_ms=20.0,
         endurance_h=0.75, range_km=28, ld=20.0, launch='手抛', layout='conventional',
         notes='高展弦比电动滑翔机, 升阻比可达 20, 舵面响应柔和。'),
    dict(name='3DR Techpod', country='美国', cls='small',
         span_m=0.950, area_m2=0.210, mtow_kg=1.500, empty_kg=0.900, payload_kg=0.500,
         motor_w=300, battery='3S 2200mAh', cruise_ms=14.0, stall_ms=7.0, vmax_ms=24.0,
         endurance_h=0.45, range_km=20, ld=10.5, launch='手抛', layout='conventional',
         notes='早期开源测绘无人机平台, 载荷为相机。'),
    dict(name='senseFly eBee', country='瑞士', cls='small',
         span_m=0.960, area_m2=0.200, mtow_kg=0.700, empty_kg=0.520, payload_kg=0.150,
         motor_w=110, battery='2S 4900mAh', cruise_ms=12.0, stall_ms=6.0, vmax_ms=20.0,
         endurance_h=0.75, range_km=30, ld=13.0, launch='手抛', layout='flyingwing',
         notes='专业测绘飞翼, 发泡机身, 超长续航, 可自动起飞/降落。'),
    dict(name='senseFly eBee X', country='瑞士', cls='small',
         span_m=1.160, area_m2=0.260, mtow_kg=1.400, empty_kg=0.900, payload_kg=0.400,
         motor_w=180, battery='3S 4900mAh', cruise_ms=13.0, stall_ms=6.2, vmax_ms=22.0,
         endurance_h=1.50, range_km=55, ld=14.5, launch='手抛', layout='flyingwing',
         notes='eBee 升级版, 续航 90 分钟, 支持 RTK 测绘。'),
    dict(name='Parrot Disco', country='法国', cls='small',
         span_m=1.150, area_m2=0.240, mtow_kg=0.750, empty_kg=0.560, payload_kg=0.150,
         motor_w=140, battery='2S 2700mAh', cruise_ms=15.0, stall_ms=7.0, vmax_ms=25.0,
         endurance_h=0.75, range_km=30, ld=12.0, launch='手抛', layout='flyingwing',
         notes='消费级固定翼, 飞翼布局, 自动驾驶完善。'),
    dict(name='Ritewing Drak', country='美国', cls='small',
         span_m=1.400, area_m2=0.300, mtow_kg=1.800, empty_kg=1.050, payload_kg=0.600,
         motor_w=450, battery='4S 3300mAh', cruise_ms=22.0, stall_ms=9.0, vmax_ms=45.0,
         endurance_h=0.40, range_km=30, ld=9.5, launch='手抛', layout='flyingwing',
         notes='高速 FPV 飞翼, 后掠翼布局, 速度范围宽。'),
    dict(name='RQ-11 Raven', country='美国', cls='small',
         span_m=1.370, area_m2=0.220, mtow_kg=1.900, empty_kg=1.300, payload_kg=0.350,
         motor_w=250, battery='LiIon 电池组', cruise_ms=13.0, stall_ms=6.5, vmax_ms=26.0,
         endurance_h=1.25, range_km=10, ld=13.5, launch='手抛', layout='conventional',
         notes='军用侦察无人机, 手抛起飞, 伞降回收, 续航约 75 分钟。'),
    dict(name='Skywalker X8', country='中国', cls='small',
         span_m=2.120, area_m2=0.520, mtow_kg=3.200, empty_kg=1.850, payload_kg=1.200,
         motor_w=600, battery='4S 5200mAh', cruise_ms=16.0, stall_ms=7.5, vmax_ms=28.0,
         endurance_h=0.90, range_km=45, ld=12.5, launch='手抛/弹射', layout='flyingwing',
         notes='最流行的开源飞翼平台之一, 载荷能力好, 结构简单易打印。'),
    dict(name='UAV Factory Penguin B', country='南非', cls='small',
         span_m=2.100, area_m2=0.560, mtow_kg=3.800, empty_kg=2.200, payload_kg=1.400,
         motor_w=700, battery='4S 5200mAh', cruise_ms=15.0, stall_ms=7.0, vmax_ms=27.0,
         endurance_h=1.50, range_km=60, ld=13.0, launch='弹射/滑跑', layout='conventional',
         notes='小型商用平台, 机身模块化, 可搭载测绘相机。'),
    dict(name='Tekever AR5', country='葡萄牙', cls='small',
         span_m=2.200, area_m2=0.580, mtow_kg=3.500, empty_kg=2.100, payload_kg=1.200,
         motor_w=800, battery='6S 5000mAh', cruise_ms=17.0, stall_ms=7.5, vmax_ms=30.0,
         endurance_h=2.00, range_km=80, ld=13.5, launch='滑跑/弹射', layout='conventional',
         notes='长航时小型平台, 双余度航电。'),
    dict(name='Nimbus (3D Robotics)', country='美国', cls='small',
         span_m=1.950, area_m2=0.480, mtow_kg=3.000, empty_kg=1.900, payload_kg=1.000,
         motor_w=500, battery='4S 5200mAh', cruise_ms=15.0, stall_ms=7.2, vmax_ms=26.0,
         endurance_h=1.00, range_km=45, ld=12.0, launch='手抛', layout='conventional',
         notes='开源平台, 机身可用 3D 打印件, 载荷空间大。'),

    # ================================================== 中型 (3 ~ 25 kg)
    dict(name='UAV Factory Penguin C Mk2', country='南非', cls='medium',
         span_m=2.160, area_m2=0.620, mtow_kg=5.500, empty_kg=3.200, payload_kg=2.000,
         motor_w=1000, battery='6S 8000mAh', cruise_ms=17.0, stall_ms=7.8, vmax_ms=30.0,
         endurance_h=6.50, range_km=180, ld=15.0, launch='弹射', layout='conventional',
         notes='长航时平台, 采用高能量密度电池与高效动力, 续航可达 6.5 小时。'),
    dict(name='Quantum Systems Trinity F90+', country='德国', cls='medium',
         span_m=0.949, area_m2=0.230, mtow_kg=5.000, empty_kg=3.400, payload_kg=1.000,
         motor_w=1400, battery='6S 10000mAh', cruise_ms=18.0, stall_ms=9.0, vmax_ms=30.0,
         endurance_h=1.50, range_km=100, ld=10.0, launch='垂直起降', layout='vtol',
         notes='复合翼垂直起降, 四个升力电机 + 一个推进电机, 测绘主流机型。'),
    dict(name='WingtraOne', country='瑞士', cls='medium',
         span_m=1.250, area_m2=0.320, mtow_kg=4.500, empty_kg=3.100, payload_kg=0.800,
         motor_w=1200, battery='6S 8000mAh', cruise_ms=16.0, stall_ms=8.5, vmax_ms=28.0,
         endurance_h=0.92, range_km=60, ld=11.0, launch='垂直起降', layout='vtol',
         notes='尾座式垂直起降, 巡航效率高于多旋翼。'),
    dict(name='SkyWalker Titan', country='中国', cls='medium',
         span_m=2.500, area_m2=0.850, mtow_kg=8.500, empty_kg=4.800, payload_kg=3.000,
         motor_w=1500, battery='6S 10000mAh', cruise_ms=17.0, stall_ms=8.0, vmax_ms=30.0,
         endurance_h=1.50, range_km=90, ld=13.0, launch='滑跑/弹射', layout='conventional',
         notes='中型开源平台, 机身可用大型 3D 打印机分段打印。'),
    dict(name='Mugin 2500', country='中国', cls='medium',
         span_m=2.500, area_m2=0.900, mtow_kg=6.500, empty_kg=4.000, payload_kg=2.200,
         motor_w=1200, battery='6S 8000mAh', cruise_ms=17.0, stall_ms=7.5, vmax_ms=30.0,
         endurance_h=2.00, range_km=110, ld=14.0, launch='滑跑/弹射', layout='conventional',
         notes='复合材料机身, 高展弦比, 长航时测绘平台。'),
    dict(name='Skyeton Sh-3', country='乌克兰', cls='medium',
         span_m=2.700, area_m2=1.000, mtow_kg=5.500, empty_kg=3.400, payload_kg=1.500,
         motor_w=900, battery='6S 10000mAh', cruise_ms=18.0, stall_ms=7.5, vmax_ms=32.0,
         endurance_h=4.00, range_km=220, ld=16.0, launch='弹射', layout='conventional',
         notes='4 小时续航的侦察平台, 气动效率优化到位。'),
    dict(name='AeroVironment Puma LE', country='美国', cls='medium',
         span_m=2.800, area_m2=0.900, mtow_kg=5.900, empty_kg=3.800, payload_kg=1.300,
         motor_w=1000, battery='LiIon 电池组', cruise_ms=17.0, stall_ms=7.5, vmax_ms=28.0,
         endurance_h=2.00, range_km=110, ld=15.0, launch='手抛/弹射', layout='conventional',
         notes='军用长航时小型无人机, 高升阻比设计。'),
    dict(name='RQ-20 Puma', country='美国', cls='medium',
         span_m=2.800, area_m2=0.950, mtow_kg=5.900, empty_kg=3.900, payload_kg=1.200,
         motor_w=1100, battery='6S 8000mAh', cruise_ms=17.0, stall_ms=7.5, vmax_ms=28.0,
         endurance_h=3.50, range_km=150, ld=15.5, launch='弹射', layout='conventional',
         notes='Puma 系列升级版, 续航 3.5 小时。'),
    dict(name='Feima V300', country='中国', cls='medium',
         span_m=2.400, area_m2=0.780, mtow_kg=8.500, empty_kg=5.200, payload_kg=2.500,
         motor_w=1800, battery='6S 16000mAh', cruise_ms=19.0, stall_ms=8.5, vmax_ms=32.0,
         endurance_h=1.50, range_km=100, ld=12.5, launch='垂直起降', layout='vtol',
         notes='复合翼测绘无人机, 载荷 2.5 kg。'),
    dict(name='JOUAV CW-10', country='中国', cls='medium',
         span_m=1.700, area_m2=0.500, mtow_kg=6.000, empty_kg=4.200, payload_kg=1.200,
         motor_w=1500, battery='6S 10000mAh', cruise_ms=18.0, stall_ms=8.5, vmax_ms=30.0,
         endurance_h=1.20, range_km=70, ld=11.0, launch='垂直起降', layout='vtol',
         notes='小型复合翼, 便于携带。'),
    dict(name='JOUAV CW-15', country='中国', cls='medium',
         span_m=3.800, area_m2=1.500, mtow_kg=16.000, empty_kg=10.500, payload_kg=4.500,
         motor_w=3200, battery='12S 16000mAh', cruise_ms=21.0, stall_ms=9.0, vmax_ms=35.0,
         endurance_h=3.00, range_km=180, ld=15.0, launch='垂直起降', layout='vtol',
         notes='中型复合翼, 续航 3 小时, 载荷 4.5 kg。'),
    dict(name='ALTI Vector', country='南非', cls='medium',
         span_m=2.400, area_m2=0.800, mtow_kg=9.500, empty_kg=6.000, payload_kg=2.800,
         motor_w=2200, battery='6S 16000mAh', cruise_ms=19.0, stall_ms=8.5, vmax_ms=33.0,
         endurance_h=2.50, range_km=150, ld=13.5, launch='垂直起降', layout='vtol',
         notes='长航时复合翼, 尾推布局。'),
    dict(name='Ziyan CW-25E', country='中国', cls='medium',
         span_m=2.600, area_m2=0.950, mtow_kg=12.000, empty_kg=7.800, payload_kg=3.500,
         motor_w=2600, battery='12S 16000mAh', cruise_ms=20.0, stall_ms=8.8, vmax_ms=34.0,
         endurance_h=2.50, range_km=160, ld=13.5, launch='垂直起降', layout='vtol',
         notes='中型复合翼, 12S 高压系统。'),
    dict(name='PD-1 (UkrSpecSystems)', country='乌克兰', cls='medium',
         span_m=4.000, area_m2=1.700, mtow_kg=33.000, empty_kg=22.000, payload_kg=8.000,
         motor_w=4500, battery='12S 30000mAh', cruise_ms=22.0, stall_ms=9.5, vmax_ms=38.0,
         endurance_h=8.00, range_km=450, ld=17.0, launch='滑跑', layout='conventional',
         notes='大型长航时平台, 高展弦比机翼, 续航 8 小时。'),
    dict(name='PD-2', country='乌克兰', cls='medium',
         span_m=4.500, area_m2=2.000, mtow_kg=42.000, empty_kg=27.000, payload_kg=12.000,
         motor_w=6000, battery='12S 40000mAh', cruise_ms=24.0, stall_ms=10.0, vmax_ms=40.0,
         endurance_h=10.00, range_km=600, ld=18.0, launch='滑跑', layout='conventional',
         notes='中大型长航时平台, 10 小时续航。'),
    dict(name='ScanEagle', country='美国', cls='medium',
         span_m=3.100, area_m2=1.100, mtow_kg=22.000, empty_kg=14.000, payload_kg=5.000,
         motor_w=3000, battery='燃油/电动混合', cruise_ms=22.0, stall_ms=9.5, vmax_ms=38.0,
         endurance_h=24.00, range_km=1500, ld=18.0, launch='弹射', layout='conventional',
         notes='经典长航时无人机 (原为燃油动力), 电动改型需大容量电池组。'),
    dict(name='Penguin C Mk3 (电动改型)', country='南非', cls='medium',
         span_m=2.200, area_m2=0.650, mtow_kg=6.200, empty_kg=3.600, payload_kg=2.200,
         motor_w=1100, battery='6S 10000mAh', cruise_ms=17.5, stall_ms=7.8, vmax_ms=30.0,
         endurance_h=4.50, range_km=200, ld=15.5, launch='弹射', layout='conventional',
         notes='在 Penguin C 基础上优化动力与电池。'),

    # ================================================== 大型 (> 25 kg)
    dict(name='Mugin 3600 电动版', country='中国', cls='large',
         span_m=3.600, area_m2=1.600, mtow_kg=30.000, empty_kg=19.000, payload_kg=9.000,
         motor_w=6000, battery='12S 30000mAh', cruise_ms=24.0, stall_ms=10.0, vmax_ms=40.0,
         endurance_h=3.50, range_km=260, ld=16.0, launch='滑跑', layout='conventional',
         notes='大型测绘平台, 复合材料机身, 12S 高压系统。'),
    dict(name='SkyWalker Titan 3600', country='中国', cls='large',
         span_m=3.600, area_m2=1.650, mtow_kg=28.000, empty_kg=18.000, payload_kg=8.500,
         motor_w=5500, battery='12S 30000mAh', cruise_ms=23.0, stall_ms=9.8, vmax_ms=38.0,
         endurance_h=3.00, range_km=220, ld=15.5, launch='滑跑', layout='conventional',
         notes='开源大型平台, 可用大型 3D 打印机分段制造机身。'),
    dict(name='CW-30 电动型', country='中国', cls='large',
         span_m=4.600, area_m2=2.300, mtow_kg=38.000, empty_kg=24.000, payload_kg=10.000,
         motor_w=8000, battery='12S 40000mAh', cruise_ms=25.0, stall_ms=10.5, vmax_ms=42.0,
         endurance_h=4.00, range_km=320, ld=16.5, launch='垂直起降', layout='vtol',
         notes='大型复合翼, 10 kg 载荷, 4 小时续航。'),
    dict(name='CH-3 电动改型 (验证)', country='中国', cls='large',
         span_m=6.000, area_m2=3.200, mtow_kg=75.000, empty_kg=48.000, payload_kg=18.000,
         motor_w=16000, battery='14S 50000mAh', cruise_ms=28.0, stall_ms=11.5, vmax_ms=48.0,
         endurance_h=5.00, range_km=500, ld=17.5, launch='滑跑', layout='conventional',
         notes='原燃油机型的电动化验证方案, 需大容量电池与高功率电机。'),
    dict(name='M-1 大型巡检平台 (电动)', country='中国', cls='large',
         span_m=5.200, area_m2=2.800, mtow_kg=60.000, empty_kg=38.000, payload_kg=15.000,
         motor_w=12000, battery='14S 50000mAh', cruise_ms=26.0, stall_ms=11.0, vmax_ms=45.0,
         endurance_h=4.50, range_km=420, ld=17.0, launch='滑跑', layout='conventional',
         notes='大型长航时电动巡检平台, 高展弦比机翼。'),
    dict(name='大型电动货运无人机 (概念)', country='国际', cls='large',
         span_m=8.000, area_m2=5.200, mtow_kg=120.000, empty_kg=75.000, payload_kg=30.000,
         motor_w=24000, battery='16S 40000mAh x2', cruise_ms=30.0, stall_ms=12.5, vmax_ms=50.0,
         endurance_h=3.00, range_km=320, ld=16.0, launch='滑跑', layout='conventional',
         notes='大型电动货运概念机, 需多电机分布式推进与高能量密度电池。'),
    dict(name='高空长航时电动验证机 (概念)', country='国际', cls='large',
         span_m=10.000, area_m2=6.500, mtow_kg=150.000, empty_kg=95.000, payload_kg=35.000,
         motor_w=30000, battery='16S 40000mAh x3', cruise_ms=32.0, stall_ms=13.0, vmax_ms=55.0,
         endurance_h=6.00, range_km=690, ld=19.0, launch='滑跑', layout='conventional',
         notes='极高展弦比布局, 追求最大升阻比, 结构与电池能量密度是主要瓶颈。'),
]


def _derive(rec):
    """为每条记录补算派生参数"""
    r = dict(rec)
    S = r['area_m2']
    b = r['span_m']
    m = r['mtow_kg']
    r['ar'] = b * b / S if S > 0 else 0.0
    r['mac_m'] = S / b if b > 0 else 0.0
    r['wing_loading'] = m * 9.80665 / S if S > 0 else 0.0          # N/m^2
    r['power_loading'] = r['motor_w'] / m if m > 0 else 0.0        # W/kg
    r['payload_ratio'] = r['payload_kg'] / m if m > 0 else 0.0
    r['battery_kg'] = max(0.0, m - r['empty_kg'] - r['payload_kg'])
    if r['cruise_ms'] > 0:
        r['ld_cruise'] = r['ld'] * 0.85
    return r


REFERENCE_AIRCRAFT = [_derive(r) for r in REFERENCE_AIRCRAFT]


# ============================================================ 量级定义
# 每一量级给出统计取值范围, 设计引擎在范围内取值
CLASS_DEFS = {
    'small': dict(
        id='small', name='小型', name_en='Small',
        mtow_range=(0.3, 3.0),
        span_range=(0.5, 2.3),
        payload_range=(0.0, 1.2),
        endurance_range=(0.15, 2.0),
        cruise_range=(10.0, 22.0),
        stall_range=(5.0, 9.0),
        wing_loading_range=(12.0, 45.0),      # N/m^2
        ar_range=(5.0, 12.0),
        taper_range=(0.55, 0.90),
        power_loading_range=(90.0, 320.0),   # W/kg
        thrust_to_weight=(0.35, 0.75),
        tail_volume_h=(0.35, 0.70),
        tail_volume_v=(0.020, 0.050),
        fuselage_fineness=(5.0, 9.0),
        structural_areal_density=(0.55, 1.60),   # kg/m^2 3D打印结构
        launch_default='手抛',
        n_servo_default=4,
        print_bed_mm=(220, 220, 250),
        description='手抛或弹射起飞, 载荷 0~1.2 kg, 续航 10~120 分钟, 机体可用桌面级 3D 打印机制造。',
    ),
    'medium': dict(
        id='medium', name='中型', name_en='Medium',
        mtow_range=(3.0, 25.0),
        span_range=(2.0, 4.6),
        payload_range=(1.0, 8.0),
        endurance_range=(0.8, 6.0),
        cruise_range=(14.0, 26.0),
        stall_range=(7.0, 11.0),
        wing_loading_range=(30.0, 95.0),
        ar_range=(6.0, 14.0),
        taper_range=(0.45, 0.80),
        power_loading_range=(110.0, 260.0),
        thrust_to_weight=(0.30, 0.60),
        tail_volume_h=(0.45, 0.85),
        tail_volume_v=(0.025, 0.060),
        fuselage_fineness=(6.0, 11.0),
        structural_areal_density=(0.90, 2.40),
        launch_default='弹射/滑跑',
        n_servo_default=6,
        print_bed_mm=(300, 300, 300),
        description='弹射或滑跑起飞, 载荷 1~8 kg, 续航 1~6 小时, 需大型打印机或分段打印后拼接。',
    ),
    'large': dict(
        id='large', name='大型', name_en='Large',
        mtow_range=(25.0, 150.0),
        span_range=(3.6, 10.0),
        payload_range=(5.0, 35.0),
        endurance_range=(2.0, 10.0),
        cruise_range=(20.0, 36.0),
        stall_range=(9.5, 14.0),
        wing_loading_range=(60.0, 190.0),
        ar_range=(7.0, 16.0),
        taper_range=(0.35, 0.70),
        power_loading_range=(120.0, 240.0),
        thrust_to_weight=(0.25, 0.50),
        tail_volume_h=(0.55, 1.00),
        tail_volume_v=(0.030, 0.070),
        fuselage_fineness=(7.0, 13.0),
        structural_areal_density=(1.30, 3.60),
        launch_default='滑跑',
        n_servo_default=8,
        print_bed_mm=(400, 400, 400),
        description='滑跑起飞, 载荷 5~35 kg, 续航 2~10 小时, 机体需分段打印并用碳纤维骨架加强。',
    ),
}


def get_class(cid):
    return CLASS_DEFS.get(cid)


def list_classes():
    return [CLASS_DEFS[k] for k in ('small', 'medium', 'large')]


# ============================================================ 统计
def class_statistics(cid):
    """
    从参考机型数据库统计某量级的参数分布。
    返回 dict: 每个参数的 min / max / mean / median / p10 / p90 / n
    """
    recs = [r for r in REFERENCE_AIRCRAFT if r['cls'] == cid]
    if not recs:
        return {}

    keys = ['span_m', 'area_m2', 'mtow_kg', 'payload_kg', 'ar', 'mac_m',
            'wing_loading', 'power_loading', 'cruise_ms', 'stall_ms', 'vmax_ms',
            'endurance_h', 'ld', 'payload_ratio']

    def pct(vals, q):
        vals = sorted(vals)
        if not vals:
            return 0.0
        k = (len(vals) - 1) * q
        f = int(k)
        c = min(f + 1, len(vals) - 1)
        return vals[f] + (vals[c] - vals[f]) * (k - f)

    stats = {'_count': len(recs), '_names': [r['name'] for r in recs]}
    for k in keys:
        vals = [r[k] for r in recs if k in r]
        if not vals:
            continue
        stats[k] = {
            'min': min(vals), 'max': max(vals),
            'mean': sum(vals) / len(vals), 'median': pct(vals, 0.5),
            'p10': pct(vals, 0.1), 'p90': pct(vals, 0.9), 'n': len(vals),
        }
    return stats


def find_similar(cid, target_mtow, target_span=None, n=5):
    """
    在参考数据库中找出与目标最接近的机型 (用于设计合理性校验与类比推理)。
    距离度量: 归一化后的 (MTOW, 翼展) 欧氏距离。
    """
    recs = [r for r in REFERENCE_AIRCRAFT if r['cls'] == cid]
    if not recs:
        return []
    ms = [r['mtow_kg'] for r in recs]
    bs = [r['span_m'] for r in recs]
    m_lo, m_hi = min(ms), max(ms)
    b_lo, b_hi = min(bs), max(bs)

    def norm(v, lo, hi):
        return (v - lo) / (hi - lo) if hi > lo else 0.0

    out = []
    for r in recs:
        d = (norm(r['mtow_kg'], m_lo, m_hi) - norm(target_mtow, m_lo, m_hi)) ** 2
        if target_span is not None:
            d += (norm(r['span_m'], b_lo, b_hi) - norm(target_span, b_lo, b_hi)) ** 2
        out.append((d ** 0.5, r))
    out.sort(key=lambda x: x[0])
    return [r for _, r in out[:n]]


def all_reference():
    return list(REFERENCE_AIRCRAFT)
