from __future__ import annotations

from math import isfinite


def is_numeric_idf_value(value) -> bool:
    """Check values parsed by eppy using the IDD field type or N/A field marker."""
    return type(value) in (int, float) and isfinite(value)


def is_special_value(value) -> bool:
    """检测字段值是否为EnergyPlus特殊关键字（不应修改）。"""
    if not isinstance(value, str):
        return False

    value_lower = value.lower().strip()
    if value_lower == '':
        return True

    special_keywords = [
        ('autosize', 'exact'),
        ('autocalculate', 'exact'),
        ('limitflowrateandcapacity', 'exact'),
        ('limitcapacity', 'exact'),
        ('limitflowrate', 'exact'),
        ('nocontrol', 'exact'),
        ('on', 'exact'),
        ('off', 'exact'),
        ('default', 'exact'),
        ('differencedays', 'exact'),
        ('differencescheduled', 'exact'),
        ('yes', 'exact'),
        ('no', 'exact'),
    ]

    for keyword, match_type in special_keywords:
        if match_type == 'exact' and value_lower == keyword:
            return True
        if match_type == 'contains' and keyword in value_lower:
            return True

    return False


def is_numeric_value(value) -> bool:
    """判断字段值是否为可计算的数值。"""
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return False
        try:
            float(text)
            return True
        except (ValueError, TypeError):
            return False
    return False


def build_balanced_expression_for_field(object_type: str, field_name: str) -> str:
    """为指定字段构造保守平衡的表达式（用于多样性补充）。"""
    field_upper = str(field_name).upper()
    object_type_upper = str(object_type).upper()

    # ========== Coil:Heating:Water 和 Coil:Cooling:Water 的保守处理 ==========
    # 水盘管参数必须极其保守，因为错误的参数会导致 EnergyPlus 崩溃
    if "COIL" in object_type_upper and ("HEATING" in object_type_upper or "COOLING" in object_type_upper) and "WATER" in object_type_upper:
        # 流量类参数：仅允许 ±2% 变化（非常保守）
        if any(pattern in field_upper for pattern in ["FLOW_RATE", "WATER_FLOW", "AIR_FLOW", "VOLUMETRIC"]):
            return "existing_value * 1.02" if "HEATING" in object_type_upper else "existing_value * 0.98"
        
        # 容量类参数：仅允许 -2% 变化（下降优于上升）
        if any(pattern in field_upper for pattern in ["RATED_CAPACITY", "DESIGN_CAPACITY", "CAPACITY"]):
            return "existing_value * 0.98"
        
        # 温度类参数：增加 2% （保守增幅）
        if any(pattern in field_upper for pattern in ["TEMPERATURE", "TEMP_DIFFERENCE"]):
            if "INLET" in field_upper:
                return "existing_value + 0.5"  # 绝对值微调
            elif "OUTLET" in field_upper:
                return "existing_value + 0.5"  # 绝对值微调
            else:
                return "existing_value * 1.02"  # 百分比微调
        
        # UA值：仅允许 -2% 变化
        if any(pattern in field_upper for pattern in ["UFACTOR", "U-FACTOR", "U_FACTOR"]):
            return "existing_value * 0.98"
        
        # 其他字段默认保守处理
        return "existing_value * 0.98"

    increase_patterns = ["EFFECTIVENESS", "EFFICIENCY", "COP", "EER", "HEATRECOVERY"]
    for pattern in increase_patterns:
        if pattern in field_upper:
            return "existing_value * 1.02"

    decrease_patterns = ["WATTS", "POWER", "DENSITY", "INFILTRATION", "CONDUCTIVITY", "FLOW", "PEOPLE", "SOLAR", "SHGC"]
    for pattern in decrease_patterns:
        if pattern in field_upper:
            return "existing_value * 0.97"

    if "TEMPERATURE" in field_upper:
        if "COOLING" in field_upper or "COOL" in field_upper:
            return "existing_value + 1.0"
        if "HEATING" in field_upper or "HEAT" in field_upper:
            return "existing_value - 1.0"

    return "existing_value * 0.96"
