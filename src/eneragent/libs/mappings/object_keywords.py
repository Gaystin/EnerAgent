from typing import Dict, List

def build_keyword_mapping() -> Dict[str, List[str]]:
    """
    构建关键词到对象类型的映射库。
    这是一个语义知识库，将常见用户描述映射到标准 EnergyPlus 对象。
    """
    return {
        # 照明相关
        "照明": ["Lights"],
        "照明功率": ["Lights"],
        "照明密度": ["Lights"],
        "灯光": ["Lights"],
        "lighting": ["Lights"],
        "light": ["Lights"],

        # 墙体材料相关
        "墙体": ["Material", "Material:NoMass", "Construction"],
        "外墙": ["Material", "Material:NoMass", "Construction"],
        "墙": ["Material", "Material:NoMass", "Construction"],
        "材料": ["Material", "Material:NoMass"],
        "导热系数": ["Material", "Material:NoMass"],
        "热阻": ["Material:NoMass"],
        "保温": ["Material", "Material:NoMass"],
        "wall": ["Material", "Material:NoMass", "Construction"],
        "material": ["Material", "Material:NoMass"],

        # 窗户相关
        "窗": ["WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing", "FenestrationSurface:Detailed"],
        "窗户": ["WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing", "FenestrationSurface:Detailed"],
        "玻璃": ["WindowMaterial:Glazing", "WindowMaterial:SimpleGlazingSystem"],
        "遮阳": ["WindowMaterial:Glazing", "Shading:Building:Detailed"],
        "遮阳系数": ["WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing"],
        "太阳辐射": ["WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing"],
        "SHGC": ["WindowMaterial:SimpleGlazingSystem"],
        "window": ["WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing"],
        "glazing": ["WindowMaterial:Glazing", "WindowMaterial:SimpleGlazingSystem"],
        "玻璃导热": ["WindowMaterial:Glazing"],
        "玻璃厚度": ["WindowMaterial:Glazing"],
        "脏污": ["WindowMaterial:Glazing"],

        # 渗透/换气相关
        "渗透": ["ZoneInfiltration:DesignFlowRate"],
        "空气渗透": ["ZoneInfiltration:DesignFlowRate"],
        "渗透率": ["ZoneInfiltration:DesignFlowRate"],
        "换气次数": ["ZoneInfiltration:DesignFlowRate", "ZoneMixing"],
        "气密": ["ZoneInfiltration:DesignFlowRate"],
        "infiltration": ["ZoneInfiltration:DesignFlowRate"],

        # 设备相关
        "设备": ["ElectricEquipment", "GasEquipment"],
        "电气设备": ["ElectricEquipment"],
        "设备功率": ["ElectricEquipment", "GasEquipment"],
        "设备密度": ["ElectricEquipment", "GasEquipment"],
        "内热": ["People", "Lights", "ElectricEquipment"],
        "内部负荷": ["People", "Lights", "ElectricEquipment"],
        "插座负荷": ["ElectricEquipment"],
        "equipment": ["ElectricEquipment", "GasEquipment"],

        # 人员相关
        "人员": ["People"],
        "人员密度": ["People"],
        "people": ["People"],

        # HVAC相关
        "空调": ["ZoneHVAC:IdealLoadsAirSystem", "AirLoopHVAC"],
        "暖通": ["ZoneHVAC:IdealLoadsAirSystem", "AirLoopHVAC"],
        "供暖": ["Heating:DesignDay", "ZoneHVAC:IdealLoadsAirSystem"],
        "制冷": ["Cooling:DesignDay", "ZoneHVAC:IdealLoadsAirSystem"],
        "hvac": ["ZoneHVAC:IdealLoadsAirSystem", "AirLoopHVAC"],
        "湿度": ["Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem"],
        "含湿比": ["Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem"],
        "风量": ["Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem", "ZoneInfiltration:DesignFlowRate"],
        "送风量": ["Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem"],

        # 温控设定点相关
        "温控": ["ThermostatSetpoint:DualSetpoint"],
        "设定点": ["ThermostatSetpoint:DualSetpoint"],
        "温度设定": ["ThermostatSetpoint:DualSetpoint"],
        "温控回差": ["ZoneControl:Thermostat"],
        "回差": ["ZoneControl:Thermostat"],
        "供暖温度": ["ThermostatSetpoint:DualSetpoint", "Sizing:Zone"],
        "制冷温度": ["ThermostatSetpoint:DualSetpoint", "Sizing:Zone"],
        "thermostat": ["ThermostatSetpoint:DualSetpoint"],
        "setpoint": ["ThermostatSetpoint:DualSetpoint"],
        "温差": ["Sizing:Zone", "ZoneMixing", "ZoneControl:Thermostat"],

        # 新风量相关
        "新风": ["DesignSpecification:OutdoorAir"],
        "新风量": ["DesignSpecification:OutdoorAir"],
        "室外空气": ["DesignSpecification:OutdoorAir"],
        "通风": ["DesignSpecification:OutdoorAir"],
        "混风": ["ZoneMixing"],
        "区域混风": ["ZoneMixing"],
        "ventilation": ["DesignSpecification:OutdoorAir"],
        "outdoor air": ["DesignSpecification:OutdoorAir"],

        # 热回收相关
        "热回收": ["ZoneHVAC:IdealLoadsAirSystem"],
        "能量回收": ["ZoneHVAC:IdealLoadsAirSystem"],
        "显热回收": ["ZoneHVAC:IdealLoadsAirSystem"],
        "潜热回收": ["ZoneHVAC:IdealLoadsAirSystem"],
        "热交换": ["ZoneHVAC:IdealLoadsAirSystem"],
        "heat recovery": ["ZoneHVAC:IdealLoadsAirSystem"],

        # 区域设计参数
        "设计参数": ["Sizing:Zone"],
        "供风温度": ["Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem"],
        "设计供风温度": ["Sizing:Zone"],
        "供冷温度": ["Sizing:Zone"],
        "供暖供冷温度": ["Sizing:Zone"],
        "sizing": ["Sizing:Zone"],

        # IdealLoads 阈值相关
        "阈值": ["ZoneHVAC:IdealLoadsAirSystem"],
        "最大温度": ["ZoneHVAC:IdealLoadsAirSystem"],
        "最小温度": ["ZoneHVAC:IdealLoadsAirSystem"],
        "上限温度": ["ZoneHVAC:IdealLoadsAirSystem"],
        "下限温度": ["ZoneHVAC:IdealLoadsAirSystem"],
        "温度上限": ["ZoneHVAC:IdealLoadsAirSystem"],
        "温度下限": ["ZoneHVAC:IdealLoadsAirSystem"],

        # 围护结构
        "围护结构": ["Construction"],
        "构造": ["Construction"],
        "construction": ["Construction"],

        # === 新增对象类型映射（基于 Case 文件夹详细分析 194 个对象） ===
        
        # 建筑表面和几何（3个）
        "建筑表面": ["BuildingSurface:Detailed", "FenestrationSurface:Detailed"],
        "表面": ["BuildingSurface:Detailed"],
        "墙面": ["BuildingSurface:Detailed"],
        "屋顶": ["BuildingSurface:Detailed"],
        "地板": ["BuildingSurface:Detailed"],
        "窗户": ["FenestrationSurface:Detailed"],
        "玻璃窗": ["FenestrationSurface:Detailed"],
        "surface": ["BuildingSurface:Detailed"],
        "fenestration": ["FenestrationSurface:Detailed"],
        "玻璃": ["FenestrationSurface:Detailed"],

        # 区域和空间（1个）
        "区域": ["Zone"],
        "房间": ["Zone"],
        "zone": ["Zone"],

        # HVAC 主干系统（6个）
        "空气主环": ["AirLoopHVAC"],
        "水主环": ["PlantLoop"],
        "主管": ["Branch"],
        "支管": ["Branch"],
        "节点": ["NodeList"],
        "分离器": ["AirLoopHVAC:ZoneSplitter"],
        "混合器": ["AirLoopHVAC:ZoneMixer"],
        "air loop": ["AirLoopHVAC"],
        "plant loop": ["PlantLoop"],
        "branch": ["Branch"],
        "nodelist": ["NodeList"],

        # 冷却和加热盘管（6个）
        "水加热": ["Coil:Heating:Water"],
        "水冷却": ["Coil:Cooling:Water"],
        "直膨冷却": ["Coil:Cooling:DX:SingleSpeed"],
        "电加热": ["Coil:Heating:Electric"],
        "燃气加热": ["Coil:Heating:Fuel"],
        "冷却系统": ["CoilSystem:Cooling:DX"],
        "heating coil": ["Coil:Heating:Water", "Coil:Heating:Electric", "Coil:Heating:Fuel"],
        "cooling coil": ["Coil:Cooling:Water", "Coil:Cooling:DX:SingleSpeed"],
        "water heating": ["Coil:Heating:Water"],

        # 风机和泵（5个）
        "恒流风机": ["Fan:ConstantVolume"],
        "变流风机": ["Fan:VariableVolume"],
        "开关风机": ["Fan:OnOff"],
        "变速泵": ["Pump:VariableSpeed"],
        "定速泵": ["Pump:ConstantSpeed"],
        "variable speed pump": ["Pump:VariableSpeed"],
        "constant speed pump": ["Pump:ConstantSpeed"],

        # 空气末端装置（3个）
        "末端装置": ["AirTerminal:SingleDuct:VAV:Reheat", "AirTerminal:SingleDuct:ConstantVolume:NoReheat"],
        "变风量末端": ["AirTerminal:SingleDuct:VAV:Reheat"],
        "恒风量末端": ["AirTerminal:SingleDuct:ConstantVolume:NoReheat"],
        "VAV": ["AirTerminal:SingleDuct:VAV:Reheat"],
        "CAV": ["AirTerminal:SingleDuct:ConstantVolume:NoReheat"],
        "air terminal": ["AirTerminal:SingleDuct:VAV:Reheat", "AirTerminal:SingleDuct:ConstantVolume:NoReheat"],

        # 设点管理器（3个）
        "混风设点": ["SetpointManager:MixedAir"],
        "时间表设点": ["SetpointManager:Scheduled"],
        "单区加热设点": ["SetpointManager:SingleZone:Reheat"],
        "setpoint manager": ["SetpointManager:MixedAir", "SetpointManager:Scheduled"],

        # 空气处理（2个）
        "室外空气混合": ["OutdoorAir:Mixer"],
        "室外空气控制": ["Controller:OutdoorAir"],
        "经济器": ["Controller:OutdoorAir"],
        "outdoor air": ["OutdoorAir:Mixer", "Controller:OutdoorAir"],
        "economizer": ["Controller:OutdoorAir"],

        # 尺寸调整（2个）
        "系统尺寸": ["Sizing:System"],
        "system sizing": ["Sizing:System"],

        # 水使用（2个）
        "用水设备": ["WaterUse:Equipment"],
        "用水连接": ["WaterUse:Connections"],
        "water use": ["WaterUse:Equipment", "WaterUse:Connections"],

        # === 通用优化相关关键词：确保LLM能广泛探索新对象 ===
        # 这些关键词在没有明确的优化方向时，帮助扩展候选对象范围
        "优化": [
            "Lights", "ElectricEquipment", "People",
            "Material", "Material:NoMass", "WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing",
            "ZoneInfiltration:DesignFlowRate", "ZoneHVAC:IdealLoadsAirSystem", "Sizing:Zone",
            "Fan:VariableVolume", "Fan:ConstantVolume", "Fan:OnOff",
            "Coil:Heating:Water", "Coil:Cooling:Water", "Coil:Cooling:DX:SingleSpeed",
            "AirTerminal:SingleDuct:VAV:Reheat", "AirTerminal:SingleDuct:ConstantVolume:NoReheat",
            "Sizing:System", "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "DesignSpecification:OutdoorAir", "ThermostatSetpoint:DualSetpoint"
        ],
        "能耗": [
            "Lights", "ElectricEquipment", "People",
            "Material", "Material:NoMass", "WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing",
            "ZoneInfiltration:DesignFlowRate", "ZoneHVAC:IdealLoadsAirSystem", "Sizing:Zone",
            "Fan:VariableVolume", "Fan:ConstantVolume", "Fan:OnOff",
            "Coil:Heating:Water", "Coil:Cooling:Water",
            "Sizing:System", "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "DesignSpecification:OutdoorAir"
        ],
        "节能": [
            "Lights", "ElectricEquipment", "People",
            "Material", "Material:NoMass", "WindowMaterial:SimpleGlazingSystem", "WindowMaterial:Glazing",
            "ZoneInfiltration:DesignFlowRate", "ZoneHVAC:IdealLoadsAirSystem", "Sizing:Zone",
            "Fan:VariableVolume", "Fan:ConstantVolume",
            "Coil:Heating:Water", "Coil:Cooling:Water",
            "Sizing:System", "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "DesignSpecification:OutdoorAir", "ThermostatSetpoint:DualSetpoint"
        ],
        "效率": [
            "Fan:VariableVolume", "Fan:ConstantVolume", "Fan:OnOff",
            "Coil:Heating:Water", "Coil:Cooling:Water", "Coil:Cooling:DX:SingleSpeed",
            "AirTerminal:SingleDuct:VAV:Reheat",
            "Sizing:System", "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "ZoneHVAC:IdealLoadsAirSystem"
        ],
        "系统": [
            "AirLoopHVAC", "PlantLoop", "Sizing:System",
            "Fan:VariableVolume", "Fan:ConstantVolume",
            "Coil:Heating:Water", "Coil:Cooling:Water",
            "AirTerminal:SingleDuct:VAV:Reheat", "AirTerminal:SingleDuct:ConstantVolume:NoReheat",
            "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "Branch", "NodeList"
        ],
        "hvac": [
            "AirLoopHVAC", "PlantLoop", "Sizing:System",
            "Fan:VariableVolume", "Fan:ConstantVolume", "Fan:OnOff",
            "Coil:Heating:Water", "Coil:Cooling:Water", "Coil:Cooling:DX:SingleSpeed",
            "AirTerminal:SingleDuct:VAV:Reheat", "AirTerminal:SingleDuct:ConstantVolume:NoReheat",
            "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "ZoneHVAC:IdealLoadsAirSystem", "Sizing:Zone"
        ],
        "空调": [
            "AirLoopHVAC", "PlantLoop", "Sizing:System",
            "Fan:VariableVolume", "Fan:ConstantVolume",
            "Coil:Heating:Water", "Coil:Cooling:Water",
            "AirTerminal:SingleDuct:VAV:Reheat",
            "Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem"
        ],
        "降低": [
            "Lights", "ElectricEquipment", "People",
            "Material", "WindowMaterial:SimpleGlazingSystem",
            "ZoneInfiltration:DesignFlowRate",
            "Fan:VariableVolume", "Pump:ConstantSpeed", "Pump:VariableSpeed",
            "Sizing:System", "Sizing:Zone"
        ],

        # 区域设备（3个）
        "设备列表": ["ZoneHVAC:EquipmentList"],
        "设备连接": ["ZoneHVAC:EquipmentConnections"],
        "空气分配单元": ["ZoneHVAC:AirDistributionUnit"],
        "equipment list": ["ZoneHVAC:EquipmentList"],
        "equipment connections": ["ZoneHVAC:EquipmentConnections"],

        # 管道和配件（1个）
        "绝热管": ["Pipe:Adiabatic"],
        "adiabatic pipe": ["Pipe:Adiabatic"],

        # 输出和计量（2个）
        "输出变量": ["Output:Variable"],
        "计量表": ["Output:Meter"],
        "output variable": ["Output:Variable"],
        "meter": ["Output:Meter"],

        # 性能曲线（3个）
        "二次曲线": ["Curve:Quadratic"],
        "三次曲线": ["Curve:Cubic"],
        "二元二次曲线": ["Curve:Biquadratic"],
        "curve": ["Curve:Quadratic", "Curve:Cubic", "Curve:Biquadratic"],

        # 时间表（1个）
        "紧凑时间表": ["Schedule:Compact"],
        "schedule": ["Schedule:Compact"],

        # 冷热源与换热系统（Case对象补充）
        "冷机": ["Chiller:Electric", "Chiller:Electric:EIR", "Chiller:Electric:ReformulatedEIR"],
        "冷水机": ["Chiller:Electric", "Chiller:Electric:EIR", "Chiller:Electric:ReformulatedEIR"],
        "chiller": ["Chiller:Electric", "Chiller:Electric:EIR", "Chiller:Electric:ReformulatedEIR"],
        "锅炉": ["Boiler:HotWater"],
        "boiler": ["Boiler:HotWater"],
        "冷却塔": ["CoolingTower:SingleSpeed", "CoolingTower:VariableSpeed"],
        "cooling tower": ["CoolingTower:SingleSpeed", "CoolingTower:VariableSpeed"],
        "热交换器": ["HeatExchanger:AirToAir:SensibleAndLatent"],
        "全热交换": ["HeatExchanger:AirToAir:SensibleAndLatent"],
        "heat exchanger": ["HeatExchanger:AirToAir:SensibleAndLatent"],

        # 末端与区域设备（Case对象补充）
        "风机盘管": ["ZoneHVAC:FourPipeFanCoil"],
        "fan coil": ["ZoneHVAC:FourPipeFanCoil"],
        "四管制": ["ZoneHVAC:FourPipeFanCoil"],
        "ptac": ["ZoneHVAC:PackagedTerminalAirConditioner"],
        "单风道定风量": ["AirTerminal:SingleDuct:ConstantVolume:NoReheat"],
        "无再热定风量": ["AirTerminal:SingleDuct:ConstantVolume:NoReheat"],
        "erv": ["ZoneHVAC:EnergyRecoveryVentilator", "ZoneHVAC:EnergyRecoveryVentilator:Controller"],
        "能量回收通风": ["ZoneHVAC:EnergyRecoveryVentilator", "ZoneHVAC:EnergyRecoveryVentilator:Controller"],

        # 通风与湿度控制（Case对象补充）
        "自然通风": ["ZoneVentilation:DesignFlowRate", "ZoneVentilation:WindandStackOpenArea"],
        "机械通风": ["ZoneVentilation:DesignFlowRate"],
        "通风开口": ["ZoneVentilation:WindandStackOpenArea"],
        "ventilation": ["DesignSpecification:OutdoorAir", "ZoneVentilation:DesignFlowRate", "ZoneVentilation:WindandStackOpenArea"],
        "加湿": ["Humidifier:Steam:Electric", "SetpointManager:SingleZone:Humidity:Maximum", "SetpointManager:SingleZone:Humidity:Minimum"],
        "humidifier": ["Humidifier:Steam:Electric"],

        # 生活热水与制冷展示负荷（Case对象补充）
        "热水器": ["WaterHeater:Mixed"],
        "生活热水": ["WaterHeater:Mixed", "WaterUse:Equipment", "WaterUse:Connections"],
        "water heater": ["WaterHeater:Mixed"],
        "冷藏": ["Refrigeration:Case", "Refrigeration:CompressorRack"],
        "冷柜": ["Refrigeration:Case", "Refrigeration:CompressorRack"],
        "refrigeration": ["Refrigeration:Case", "Refrigeration:CompressorRack"],

        # 高优先级新对象（补充）
        "电机效率": ["Fan:SystemModel"],
        "风机电机": ["Fan:SystemModel"],
        "system fan": ["Fan:SystemModel"],
        "燃气": ["Coil:Heating:Fuel"],
        "燃烧": ["Coil:Heating:Fuel"],
        "燃气加热": ["Coil:Heating:Fuel"],
        "fuel heating": ["Coil:Heating:Fuel"],
        "电加热": ["Coil:Heating:Electric"],
        "直接电加热": ["Coil:Heating:Electric"],
        "electric heating": ["Coil:Heating:Electric"],
        "双速冷却": ["Coil:Cooling:DX:TwoSpeed"],
        "two-speed": ["Coil:Cooling:DX:TwoSpeed"],
        "冷机EIR": ["Chiller:Electric:ReformulatedEIR"],
        "冷水机EIR": ["Chiller:Electric:ReformulatedEIR"],
        "reformulated EIR": ["Chiller:Electric:ReformulatedEIR"],
        "水源热泵": ["Coil:Cooling:WaterToAirHeatPump:EquationFit", "Coil:Heating:WaterToAirHeatPump:EquationFit"],
        "water source": ["Coil:Cooling:WaterToAirHeatPump:EquationFit", "Coil:Heating:WaterToAirHeatPump:EquationFit"],
        "wshp": ["Coil:Cooling:WaterToAirHeatPump:EquationFit", "Coil:Heating:WaterToAirHeatPump:EquationFit"],
        "热回收": ["ZoneHVAC:EnergyRecoveryVentilator"],
    }
