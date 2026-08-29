"""Climate Agent prompt text generation."""
from __future__ import annotations

from .models import ClimateSnapshot


def format_climate_directive(snapshot: ClimateSnapshot) -> str:
    def _fmt(value, digits=2, unit=""):
        if value is None:
            return "未知"
        return f"{float(value):.{digits}f}{unit}"

    hdd = snapshot.annual_hdd18_c_day
    cdd = snapshot.annual_cdd26_c_day
    ratio = hdd / cdd if hdd is not None and cdd is not None and cdd > 0 else None
    return (
        "【气候适应性上下文】\n"
        f"- 城市: {snapshot.city_name}\n"
        f"- 位置: 纬度 {_fmt(snapshot.latitude, 3)}，经度 {_fmt(snapshot.longitude, 3)}，海拔 {_fmt(snapshot.elevation_m, 1, ' m')}\n"
        f"- 年均干球温度: {_fmt(snapshot.annual_mean_db_c, 2, ' C')}\n"
        f"- 年均相对湿度: {_fmt(snapshot.annual_mean_rh_pct, 1, ' %')}\n"
        f"- 采暖度日 HDD18: {_fmt(snapshot.annual_hdd18_c_day, 1)} C-day\n"
        f"- 制冷度日 CDD26: {_fmt(snapshot.annual_cdd26_c_day, 1)} C-day\n"
        f"- HDD18/CDD26 比值: {_fmt(ratio, 3)}\n"
        f"- 冬季均温(12-2月): {_fmt(snapshot.winter_mean_db_c, 2, ' C')}\n"
        f"- 夏季均温(6-8月): {_fmt(snapshot.summer_mean_db_c, 2, ' C')}\n"
        "- 说明: 以上仅提供气候与分区判读线索，不做“采暖/制冷主导”预判，"
        " 不预设“某城市必须改某字段”。"
        " 请结合当前迭代反馈与该城市气候条件，自主判断并选择预期收益更高且工程可行的对象与字段组合。"
    )


def format_climate_error(city_name: str, error: Exception) -> str:
    return (
        "【气候适应性上下文】\n"
        f"- 城市: {city_name}\n"
        f"- 气候数据读取失败: {error}\n"
        "- 请基于可用信息自主判断该城市气候条件，不预设固定优化方向。"
    )
