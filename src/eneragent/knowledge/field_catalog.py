from __future__ import annotations

from typing import Dict, List

from eneragent.libs.mappings.registry import (
    analyze_user_intent,
    build_field_keyword_mapping,
    build_field_semantics,
    build_keyword_mapping,
)


class FieldCatalog:
    def _build_keyword_mapping(self) -> Dict[str, List[str]]:
        """
        构建关键词到对象类型的映射库
        这是一个语义知识库，将常见用户描述映射到标准 EnergyPlus 对象
        """
        return build_keyword_mapping()

    def _build_field_keyword_mapping(self) -> Dict[str, Dict[str, List[str]]]:
        """
        构建粗粒度的关键词到字段的映射（仅用于初步过滤，最终由LLM推理）
        格式: {object_type: {keyword: [field_names]}}
        注意：这不是硬编码的参数映射，而是帮助过滤候选字段的工具
        """
        return build_field_keyword_mapping()

    def _build_field_semantics(self) -> Dict[str, Dict[str, Dict]]:
        """
        构建字段语义库：为每个对象的字段提供物理含义、数据范围、修改建议等
        这样LLM可以理解字段的实际含义，而不是靠硬编码的映射
        格式: {object_type: {field_name: {description, unit, range, semantic}}}
        """
        return build_field_semantics()

    @staticmethod
    def _normalize_object_type(obj_type: str) -> str:
        """将对象类型转换为标准格式（大写），用于比较"""
        if not obj_type:
            return obj_type
        return obj_type.upper()

    def _get_all_mapped_objects(self) -> dict:
        """
        获取所有映射的对象，使用标准化键（大写）
        返回: {UPPERCASE_OBJ_TYPE: "CamelCase_original_name"}
        """
        if not hasattr(self, '_normalized_objects_cache'):
            self._normalized_objects_cache = {}
            for keyword_list in self.keyword_mapping.values():
                if isinstance(keyword_list, list):
                    for obj_type in keyword_list:
                        normalized = self._normalize_object_type(obj_type)
                        self._normalized_objects_cache[normalized] = obj_type
        return self._normalized_objects_cache

    def _get_all_mapped_field_objects(self) -> dict:
        """
        获取所有有字段映射的对象，使用标准化键（大写）
        返回: {UPPERCASE_OBJ_TYPE: "CamelCase_original_name"}
        """
        if not hasattr(self, '_normalized_field_objects_cache'):
            self._normalized_field_objects_cache = {}
            field_mapping = self._build_field_keyword_mapping()
            for obj_type in field_mapping.keys():
                normalized = self._normalize_object_type(obj_type)
                self._normalized_field_objects_cache[normalized] = obj_type
        return self._normalized_field_objects_cache

    def get_field_mapping_for_object(self, obj_type: str) -> dict:
        """
        获取对象的字段映射（支持大小写不敏感查询）
        """
        field_mapping = self._build_field_keyword_mapping()
        normalized_targets = self._get_all_mapped_field_objects()
        normalized_input = self._normalize_object_type(obj_type)
        
        if normalized_input in normalized_targets:
            original_type = normalized_targets[normalized_input]
            return field_mapping.get(original_type, {})
        return {}

    def is_object_supported(self, obj_type: str) -> bool:
        """检查对象是否在知识库中（支持大小写不敏感）"""
        normalized = self._normalize_object_type(obj_type)
        return normalized in self._get_all_mapped_objects()

    def is_object_has_field_mapping(self, obj_type: str) -> bool:
        """检查对象是否有字段映射（支持大小写不敏感）"""
        normalized = self._normalize_object_type(obj_type)
        return normalized in self._get_all_mapped_field_objects()

    def match_objects_by_keywords(self, user_request: str) -> List[str]:
        """
        根据用户请求中的关键词匹配对象类型
        返回匹配的对象类型列表（按优先级排序）
        
        ✅ 改进策略：
        - 不删除任何匹配的对象，保证匹配成功率
        - 根据关键词调整对象的优先级（排序）
        - Sizing:Zone 在无阈值意图时优先级更高
        """
        user_request_lower = user_request.lower()
        matched_objects = set()
        
        # 遍历关键词映射
        for keyword, obj_types in self.keyword_mapping.items():
            if keyword.lower() in user_request_lower:
                matched_objects.update(obj_types)
        
        # 如果没有匹配到，返回空列表
        if not matched_objects:
            return []
        
        # 验证对象是否在元数据中存在
        valid_objects = [obj for obj in matched_objects if obj in self.objects_metadata]
        
        # ✅ 根据用户意图调整优先级（排序）而不是删除
        threshold_keywords = ["阈值", "最大", "最小", "上限", "下限", "限制", "极值", "范围", "threshold", "limit", "max", "min"]
        has_threshold_intent = any(kw in user_request_lower for kw in threshold_keywords)
        
        # 如果用户提到了供风温度相关的词
        temperature_keywords = ["供风温度", "供暖", "供冷", "制冷", "空调", "hvac"]
        has_temperature_intent = any(kw in user_request_lower for kw in temperature_keywords)
        
        # ✅ 优先级排序：根据意图调整对象顺序
        if has_temperature_intent:
            if has_threshold_intent:
                # 有阈值意图：IdealLoads 优先，Sizing:Zone 次之
                priority_order = ["ZoneHVAC:IdealLoadsAirSystem", "Sizing:Zone"]
                print("  ✓ 检测到阈值关键词，优先推荐 ZoneHVAC:IdealLoadsAirSystem")
            else:
                # 无阈值意图：Sizing:Zone 优先，IdealLoads 次之
                priority_order = ["Sizing:Zone", "ZoneHVAC:IdealLoadsAirSystem"]
                print("  ✓ 未检测到阈值关键词，优先推荐 Sizing:Zone")
            
            # 按优先级排序（优先级高的对象排在前面）
            sorted_objects = []
            for obj in priority_order:
                if obj in valid_objects:
                    sorted_objects.append(obj)
            # 添加其他未排序的对象
            for obj in valid_objects:
                if obj not in sorted_objects:
                    sorted_objects.append(obj)
            valid_objects = sorted_objects
        
        return valid_objects

    def match_fields_by_keywords(self, object_type: str, user_request: str) -> List[str]:
        """
        根据用户请求为特定对象类型匹配字段
        返回匹配的字段列表
        
        关键改进：对于没有预定义字段映射的对象，只返回已确认可修改的字段
        这解决了"提出建议但无法修改"的问题（如Construction只有字符串引用字段）
        """
        user_request_lower = user_request.lower()
        field_mapping = self._build_field_keyword_mapping()
        
        if object_type not in field_mapping:
            # 关键修改：如果没有预定义的字段映射，只返回该对象中实际可修改的字段
            all_fields = self.objects_metadata.get(object_type, {}).get('fields', [])
            
            # 检查是否有IDF分析的可修改字段缓存数据
            if object_type in self._modifiable_fields_cache:
                # IDF已被分析，只返回实际可修改的数值字段
                modifiable = self._modifiable_fields_cache[object_type]
                return self._filter_locked_fields(object_type, [f for f in all_fields if f in modifiable])
            else:
                # 降级策略：没有IDF分析数据，返回所有字段
                # （这会在系统应用修改时被过滤掉非数值字段）
                return self._filter_locked_fields(object_type, all_fields)
        
        matched_fields = set()
        for keyword, fields in field_mapping[object_type].items():
            if keyword.lower() in user_request_lower:
                matched_fields.update(fields)
        
        # 验证字段是否存在
        valid_fields_in_object = self.objects_metadata.get(object_type, {}).get('fields', [])
        matched_fields = [f for f in matched_fields if f in valid_fields_in_object]

        # 关键策略：关键词匹配字段仅作为“优先候选”，不再排他。
        # 这样可避免例如 Material 命中“导热系数”后只剩 Conductivity，
        # 仍保留 Thickness/Density 等可修改字段供LLM比较潜力。
        if object_type in self._modifiable_fields_cache:
            modifiable = self._modifiable_fields_cache.get(object_type, set())
            supplemental_fields = [
                f for f in valid_fields_in_object
                if (f in modifiable) and (f not in matched_fields)
            ]
        else:
            supplemental_fields = [f for f in valid_fields_in_object if f not in matched_fields]

        matched_fields = self._filter_locked_fields(object_type, matched_fields)
        supplemental_fields = self._filter_locked_fields(object_type, supplemental_fields)

        if matched_fields:
            return matched_fields + supplemental_fields

        if object_type in self._modifiable_fields_cache:
            modifiable = self._modifiable_fields_cache.get(object_type, set())
            only_modifiable = [f for f in valid_fields_in_object if f in modifiable]
            only_modifiable = self._filter_locked_fields(object_type, only_modifiable)
            return only_modifiable if only_modifiable else self._filter_locked_fields(object_type, valid_fields_in_object)

        return self._filter_locked_fields(object_type, valid_fields_in_object)

    def get_object_info(self, object_type: str) -> Dict:
        """
        获取对象的详细信息
        """
        return self.objects_metadata.get(object_type, {})

    def _analyze_user_intent(self, user_request: str) -> Dict:
        """
        分析用户的真实意图（用户可能不了解IDF结构）
        比如"降低遮阳系数"可能意味着"增加反射率"或"减少透射率"
        """
        return analyze_user_intent(user_request)
