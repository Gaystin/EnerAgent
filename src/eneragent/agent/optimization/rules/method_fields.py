from __future__ import annotations




class MethodFieldRules:
    def _filter_fields_by_method(self, object_type, sample_obj, candidate_fields):
        """
        根据对象的 Calculation Method 字段过滤候选字段，避免选错计算方式。
        仅在能明确匹配时收缩字段，否则返回原候选列表。
        """
        if not candidate_fields:
            return candidate_fields

        target_field = self._get_method_target_field(object_type, sample_obj)
        if not target_field:
            return candidate_fields

        if target_field in candidate_fields:
            return [target_field]
        return candidate_fields

    def _get_active_method_fields_for_object_type(self, object_type, max_samples=200):
        """返回对象类型内按Calculation Method实际激活过的字段集合。"""
        active_fields = set()
        if not self._has_method_mapping(object_type):
            return active_fields

        objs = list(self.base_idf.idfobjects.get(object_type, []) or [])
        if not objs:
            return active_fields

        for obj in objs[:max_samples]:
            try:
                target_field = self._get_method_target_field(object_type, obj)
            except Exception:
                target_field = None
            if target_field:
                active_fields.add(target_field)

        return active_fields

    def _pick_representative_field_value(self, object_type, field_name, max_samples=200):
        """为提示词选取更可靠字段样本值：优先数值，退化到首个非空值。"""
        objs = list(self.base_idf.idfobjects.get(object_type, []) or [])
        if not objs:
            return "未设置"

        fallback = None
        for obj in objs[:max_samples]:
            try:
                val = getattr(obj, field_name, None)
            except Exception:
                continue

            if val is None:
                continue

            text = str(val).strip()
            if not text:
                continue

            if fallback is None:
                fallback = text

            if self._is_numeric_value(val):
                return text

        return fallback if fallback is not None else "未设置"

    def _get_method_field_map(self):
        """返回按对象类型定义的 Calculation Method → 有效字段映射。"""
        return {
            "LIGHTS": ("Design_Level_Calculation_Method", {
                "WATTS/AREA": "Watts_per_Floor_Area",
                "WATTS/PERSON": "Watts_per_Person",
                "LIGHTINGLEVEL": "Lighting_Level",
            }),
            "ELECTRICEQUIPMENT": ("Design_Level_Calculation_Method", {
                "WATTS/AREA": "Watts_per_Floor_Area",
                "WATTS/PERSON": "Watts_per_Person",
                "EQUIPMENTLEVEL": "Design_Level",
            }),
            "ZONEINFILTRATION:DESIGNFLOWRATE": ("Design_Flow_Rate_Calculation_Method", {
                "FLOW/EXTERIORAREA": "Flow_Rate_per_Exterior_Surface_Area",
                "FLOW/EXTERIORWALLAREA": "Flow_Rate_per_Exterior_Surface_Area",
                "FLOW/AREA": "Flow_Rate_per_Floor_Area",
                "FLOW/ZONE": "Design_Flow_Rate",
                "AIRCHANGES/HOUR": "Air_Changes_per_Hour",
            }),
            "DESIGNSPECIFICATION:OUTDOORAIR": ("Outdoor_Air_Method", {
                "FLOW/PERSON": "Outdoor_Air_Flow_per_Person",
                "FLOW/AREA": "Outdoor_Air_Flow_per_Zone_Floor_Area",
                "FLOW/ZONE": "Outdoor_Air_Flow_per_Zone",
                "AIRCHANGES/HOUR": "Outdoor_Air_Flow_Air_Changes_per_Hour",
                # Note: methods like SUM or MAXIMUM are ambiguous (may combine fields),
                # so we do not map them to a single target field here to avoid wrong
                # forced replacements. In such cases callers should treat method as
                # non-deterministic and allow LLM-specified fields to be used.
            }),
        }

    def _has_method_mapping(self, object_type):
        return object_type.upper() in self._get_method_field_map()

    def _get_method_field_name(self, object_type):
        object_type = object_type.upper()
        method_map = self._get_method_field_map()
        if object_type not in method_map:
            return None
        return method_map[object_type][0]

    def _get_method_target_field(self, object_type, sample_obj):
        """根据对象的 Calculation Method 解析当前生效字段名，无法解析时返回 None。"""
        object_type = object_type.upper()
        method_field_map = self._get_method_field_map()

        if object_type not in method_field_map:
            return None

        method_field, value_map = method_field_map[object_type]
        method_val = getattr(sample_obj, method_field, None)
        if not method_val:
            return None

        key = str(method_val).upper().replace(" ", "")
        return value_map.get(key)

    def _get_valid_fields_for_method(self, object_type, sample_obj):
        """获取某个对象当前Calculation Method对应的所有有效字段集合。"""
        object_type = object_type.upper()
        method_field_map = self._get_method_field_map()

        if object_type not in method_field_map:
            return set()

        method_field, value_map = method_field_map[object_type]
        return set(value_map.values())

    def _is_field_for_method(self, object_type, sample_obj, target_field):
        """检查target_field是否与该对象的当前Calculation Method相匹配。"""
        valid_fields = self._get_valid_fields_for_method(object_type, sample_obj)
        if not valid_fields:
            # 没有method定义则无法验证，返回True（允许修改）
            return True
        return target_field in valid_fields
