"""Keyword requirements that authorize sensitive field modifications."""


def build_field_keyword_rules() -> dict:
    return {
        "ZONEHVAC:IDEALLOADSAIRSYSTEM": {
            "MINIMUM_COOLING_SUPPLY_AIR_TEMPERATURE": [
                "阈值", "上下限", "上限", "下限", "最大", "最小", "限制", "limit", "threshold"
            ],
            "MAXIMUM_HEATING_SUPPLY_AIR_TEMPERATURE": [
                "阈值", "上下限", "上限", "下限", "最大", "最小", "限制", "limit", "threshold"
            ],
        },
        "SIZING:ZONE": {
            "ZONE_COOLING_DESIGN_SUPPLY_AIR_TEMPERATURE": [
                "供冷", "制冷", "供风温度", "送风温度", "设计供风温度", "设计温度", "供暖供冷温度"
            ],
            "ZONE_HEATING_DESIGN_SUPPLY_AIR_TEMPERATURE": [
                "供暖", "制热", "供风温度", "送风温度", "设计供风温度", "设计温度", "供暖供冷温度"
            ],
        },
    }
