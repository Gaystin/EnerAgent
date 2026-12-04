from __future__ import annotations


class BuildingModeAnalysis:
    def _has_ite_aircooled_object(self) -> bool:
        """检测当前 IDF 是否包含 ITE 设备对象。"""
        try:
            for ot in getattr(self.base_idf, 'idfobjects', {}) or {}:
                ot_u = str(ot).upper()
                if ot_u.startswith('ELECTRICEQUIPMENT:ITE') and self.base_idf.idfobjects[ot]:
                    return True
        except Exception:
            return False
        return False

    def _is_ite_return_air_fraction_locked(self, object_type: str, field_name: str) -> bool:
        """ITE 场景下锁定 Lights.Return_Air_Fraction。"""
        if not self._has_ite_aircooled_object():
            return False
        obj_u = str(object_type).upper()
        fld_u = self._normalize_field_label(field_name)
        return obj_u == 'LIGHTS' and fld_u == 'RETURNAIRFRACTION'

    def _update_building_mode_context(self, metrics):
        """基于当前基准能耗缓存建筑模式与供暖/制冷比。"""
        if getattr(self, '_building_mode_cached', False):
            return

        try:
            heating = float(metrics.get('total_heating_kwh_per_m2', metrics.get('total_heating_kwh', 0)) or 0)
        except Exception:
            heating = 0.0
        try:
            cooling = float(metrics.get('total_cooling_kwh_per_m2', metrics.get('total_cooling_kwh', 0)) or 0)
        except Exception:
            cooling = 0.0

        if heating > cooling * 1.5:
            mode = "供暖主导"
        elif cooling > heating * 1.5:
            mode = "制冷主导"
        else:
            mode = "冷热均衡"

        self.current_building_mode = mode
        self.current_heating_to_cooling_ratio = None if cooling <= 0 else round(heating / cooling, 3)
        self._building_mode_cached = True

        if not self.initial_sizing_temperature_baselines:
            self._capture_initial_sizing_temperature_baselines()

    def _capture_initial_sizing_temperature_baselines(self):
        """缓存初始 Sizing:System / Sizing:Zone 供风温度，用于累计偏移保护。"""
        baselines = {}
        try:
            for obj_type in ('SIZING:SYSTEM', 'SIZING:ZONE'):
                for obj in self.base_idf.idfobjects.get(obj_type, []):
                    obj_name = self._get_object_identifier(obj).upper()
                    if obj_type == 'SIZING:SYSTEM':
                        fields = ('Central_Cooling_Design_Supply_Air_Temperature', 'Central_Heating_Design_Supply_Air_Temperature')
                    else:
                        fields = ('Zone_Cooling_Design_Supply_Air_Temperature', 'Zone_Heating_Design_Supply_Air_Temperature')
                    for field_name in fields:
                        try:
                            field_value = getattr(obj, field_name, None)
                        except Exception:
                            field_value = None
                        if field_value is None:
                            continue
                        try:
                            baselines[(obj_type, obj_name, field_name.upper())] = float(field_value)
                        except Exception:
                            continue
        except Exception:
            baselines = {}

        self.initial_sizing_temperature_baselines = baselines

    def _get_initial_sizing_temperature_baseline(self, obj_type_u: str, obj_name_u: str, field_name: str):
        """获取初始供风温度基准值，找不到时返回 None。"""
        if not self.initial_sizing_temperature_baselines:
            self._capture_initial_sizing_temperature_baselines()
        return self.initial_sizing_temperature_baselines.get((obj_type_u, obj_name_u, field_name.upper()))
