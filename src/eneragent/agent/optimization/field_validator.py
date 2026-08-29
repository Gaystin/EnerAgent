from __future__ import annotations




class FieldValidationRules:
    def _is_special_value(self, value):
        """检测字段值是否为EnergyPlus特殊关键字（不应修改）。"""
        return self.knowledge_base.is_special_value(value)

    def _is_numeric_value(self, value):
        """判断字段值是否为可计算的数值"""
        return self.knowledge_base.is_numeric_value(value)

    def _validate_parameter_value(self, object_type, field_name, value):
        """前置验证：检查参数值是否符合基本有效范围，防止负值或非法值。
        
        这是在修改前的第一道防线，防止明显的物理违规参数进入约束处理。
        """
        try:
            val_num = float(value)
        except (ValueError, TypeError):
            # 非数值，允许通过（后续检查会处理）
            return True
        
        obj_type_u = str(object_type or "").upper()
        field_u = str(field_name or "").upper()
        
        # Material 只保留最基础的正值保护，避免过度限制可优化空间
        if "MATERIAL" in obj_type_u:
            if any(key in field_u for key in ('THICKNESS', 'CONDUCTIVITY', 'DENSITY', 'SPECIFIC_HEAT', 'THERMAL_RESISTANCE')):
                if val_num <= 0:
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 值={val_num} <= 0，非法"
                    )
                    return False
        
        # 光学属性必须在 [0, 1] 范围
        if "GLAZING" in obj_type_u or "GLASS" in obj_type_u:
            optical_fields = [
                'SOLAR_TRANSMITTANCE', 'SOLAR_REFLECTANCE', 'VISIBLE_TRANSMITTANCE',
                'VISIBLE_REFLECTANCE', 'INFRARED_TRANSMITTANCE', 'EMISSIVITY',
                'TRANSMITTANCE', 'REFLECTANCE'
            ]
            for of in optical_fields:
                if of in field_u:
                    if val_num < 0 or val_num > 1:
                        self.logger.warning(
                            f"  [参数验证] {object_type}.{field_name}: 值={val_num}，应在 [0,1]"
                        )
                        return False
                    break
        
        # 厚度只做正值检查，不再限制上限，减少对材料优化的过度收缩
        if "THICKNESS" in field_u:
            if val_num <= 0:
                self.logger.warning(
                    f"  [参数验证] {object_type}.{field_name}: 厚度={val_num}，应大于 0"
                )
                return False
        # Fraction 类型字段（如 Fraction_Lost）必须在 [0,1]
        if 'FRACTION' in field_u:
            try:
                if val_num < 0.0 or val_num > 1.0:
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 值={val_num}，Fraction 字段应在 [0,1]"
                    )
                    return False
            except Exception:
                return False
        
        # 效率参数必须在 [0,1] 范围（包括电机效率、风机效率等）
        if 'EFFICIENCY' in field_u:
            if val_num < 0 or val_num > 1:
                self.logger.warning(
                    f"  [参数验证] {object_type}.{field_name}: 值={val_num}，效率参数应在 [0,1]"
                )
                return False

        # ========== Coil:Heating:Water / Coil:Cooling:Water 流量与容量必须为正 ==========
        if "COIL" in obj_type_u and ("HEATING" in obj_type_u or "COOLING" in obj_type_u) and "WATER" in obj_type_u:
            # 流量字段必须为正
            flow_rate_fields = [
                'MAXIMUM_WATER_FLOW_RATE', 'DESIGN_WATER_FLOW_RATE', 'DESIGN_AIR_FLOW_RATE'
            ]
            for frf in flow_rate_fields:
                if frf in field_u:
                    if val_num <= 0:
                        self.logger.warning(
                            f"  [参数验证] {object_type}.{field_name}: 流量={val_num} <= 0，非法"
                        )
                        return False
                    break
            
            # 容量必须为正
            if 'RATED_CAPACITY' in field_u:
                if val_num <= 0.1:  # 最少0.1W，避免过小的容量
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 容量={val_num} <= 0.1W，非法"
                    )
                    return False
            
            # 温差必须为正
            if 'TEMPERATURE_DIFFERENCE' in field_u:
                if val_num <= 0:
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 温差={val_num} <= 0，非法"
                    )
                    return False
            
            # UA值必须为正
            if 'UFACTOR' in field_u or 'U-FACTOR' in field_u or 'U_FACTOR' in field_u:
                if val_num <= 0.01:  # 最少0.01W/K，避免过小的UA值
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: UA值={val_num} <= 0.01W/K，非法"
                    )
                    return False

        return True

    def _check_modification_allowed(self, object_type, field_name):
        """
        检查是否允许修改指定字段（基于关键词规则）。
        
        对于某些字段，需要建议文本中包含特定关键词才能修改。
        例如：ZoneHVAC:IdealLoadsAirSystem的最大/最小供风温度阈值，
        只有建议中明确提到"阈值"时才能修改。
        
        Args:
            object_type: 对象类型（如"ZoneHVAC:IdealLoadsAirSystem"）
            field_name: 字段名（如"Minimum_Cooling_Supply_Air_Temperature"）
        
        Returns:
            bool: True表示允许修改，False表示不允许
        """
        # 标准化对象类型和字段名（不区分大小写）
        obj_type_upper = object_type.upper()
        field_upper = field_name.upper()
        
        # 检查是否有针对此对象类型的规则
        if obj_type_upper not in self.field_keyword_rules:
            return True  # 没有规则限制，允许修改
        
        obj_rules = self.field_keyword_rules[obj_type_upper]
        
        # 检查是否有针对此字段的规则
        matched_rule_keywords = None
        for rule_field, keywords in obj_rules.items():
            if rule_field.upper() == field_upper:
                matched_rule_keywords = keywords
                break
        
        # 没有针对此字段的规则，允许修改
        if matched_rule_keywords is None:
            return True
        
        # 有规则，检查上下文文本中是否包含至少一个必需关键词
        # 优先使用包含LLM建议内容的上下文，避免“建议里有阈值但仍被过滤”
        context_text = self.current_plan_context if self.current_plan_context else self.current_user_request
        context_text_lower = str(context_text).lower()
        for keyword in matched_rule_keywords:
            if str(keyword).lower() in context_text_lower:
                return True  # 找到关键词，允许修改
        
        # 没有找到任何必需关键词，不允许修改
        return False
