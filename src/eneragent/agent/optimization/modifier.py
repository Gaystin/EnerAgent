from __future__ import annotations

import json
import os
import re

from eppy.modeleditor import IDF


class IDFModifier:
    def apply_optimization(self, plan, iteration):
        """根据LLM计划修改IDF（保持与 main.py 一致的过滤与修改逻辑）"""
        if not plan or 'modifications' not in plan:
            self.logger.warning("无有效的修改计划")
            return None
        
        self.logger.info(f"\n【应用优化】第{iteration}轮优化修改")
        self.logger.info("-" * 80)

        try:
            IDF.setiddname(self.idd_path)
            self.base_idf = IDF(self.current_idf_path)
        except Exception as e:
            self.logger.error(f"加载当前IDF失败: {e}")
            return None

        # 关键词过滤上下文：同时包含用户请求与LLM建议内容
        self.current_plan_context = self._build_plan_context_text(plan)
        
        coefficient = 0.85
        
        refined_plan = {
            "clarification_needed": False,
            "question": None,
            "options": [],
            "modifications": []
        }
        
        for mod in plan.get("modifications", []):
            obj_type = mod.get("object_type", "")
            fields = mod.get("fields", {})
            refined_fields = {}
            
            # 对每个字段进行关键词检查和应用系数
            for field_name, expr in fields.items():
                # 检查该字段是否允许修改（基于关键词限制）
                if not self._check_modification_allowed(obj_type, field_name):
                    self.logger.info(
                        f"  【关键词过滤】跳过 {obj_type}.{field_name} - "
                        f"建议文本未包含必需关键词，不允许修改此字段"
                    )
                    continue  # 跳过这个字段，不将其添加到refined_fields
                
                # 应用系数到表达式
                refined_fields[field_name] = self._apply_coefficient_to_expr(expr, coefficient)
            
            # 只有当该对象还有待修改的字段时，才添加到refined_plan
            if refined_fields:
                refined_plan["modifications"].append({
                    "object_type": mod.get("object_type"),
                    "name_filter": mod.get("name_filter"),
                    "apply_to_all": mod.get("apply_to_all", True),
                    "fields": refined_fields
                })
            else:
                # 所有字段都被过滤掉了，记录警告
                self.logger.info(
                    f"  【关键词过滤】对象类型 {obj_type} 的所有字段因关键词限制被过滤，不会进行任何修改"
                )
        
        # 生成输出文件名：如果存在 workflow_id，则加入文件名以区分不同工作流
        if hasattr(self, 'current_workflow_id') and self.current_workflow_id:
            output_idf = os.path.join(self.optimization_dir, f"{self.current_workflow_id}_iteration_{iteration}_optimized.idf")
        else:
            output_idf = os.path.join(self.optimization_dir, f"iteration_{iteration}_optimized.idf")
        self._execute_modifications(refined_plan, output_idf, self.current_idf_path)
        
        if os.path.exists(output_idf):
            self.logger.info(f"✓ 优化修改完成: {output_idf}")
            self.current_idf_path = output_idf
            return output_idf
        
        self.logger.warning("⚠ 优化修改未生成输出文件")
        return None

    def _build_balanced_expression_for_field(self, object_type, field_name):
        """为指定字段构造保守平衡的表达式（用于多样性补充）。"""
        return self.knowledge_base.build_balanced_expression_for_field(object_type, field_name)

    def _normalize_field_label(self, text):
        """标准化字段名/注释名，用于精确匹配（避免子串误匹配）。"""
        if text is None:
            return ""
        cleaned = str(text).upper()
        cleaned = re.sub(r"\{[^}]*\}", "", cleaned)
        cleaned = re.sub(r"[^A-Z0-9]", "", cleaned)
        return cleaned

    def _get_object_identifier(self, obj):
        """获取对象实例标识，优先 Name，不存在时回退到常见主键字段。"""
        candidate_attrs = [
            "Name",
            "Zone_or_ZoneList_Name",
            "Zone_Name",
            "Space_Name",
            "AirLoop_Name",
            "Availability_Schedule_Name",
        ]

        for attr in candidate_attrs:
            try:
                val = getattr(obj, attr)
                if val is not None and str(val).strip() != "":
                    return str(val)
            except Exception:
                pass

        return ""

    def _build_plan_context_text(self, plan):
        """构建字段关键词过滤所需的上下文文本。"""
        parts = [self.current_user_request or ""]
        if isinstance(plan, dict):
            reasoning = plan.get("reasoning", "")
            if reasoning:
                parts.append(str(reasoning))
            modifications = plan.get("modifications", [])
            if modifications:
                parts.append(json.dumps(modifications, ensure_ascii=False))
        return "\n".join([p for p in parts if p])

    def _do_modification_work(self, plan, output_idf_path, source_idf_path):
        """执行修改并保存，保留原始IDF格式。
        默认策略：同一对象类型下的同字段修改，应用到全部实例，避免漏改。
        """
        target_updates = []
        skipped_noop_count = 0

        current_workflow_id = getattr(self, 'current_workflow_id', None)
        if current_workflow_id and current_workflow_id in self.workflows:
            # 开始新一轮修改前清空缓存，避免沿用上一轮数据
            self.workflows[current_workflow_id]['last_parameter_detail_lines'] = []
            self.workflows[current_workflow_id]['last_parameter_updates'] = []

        def _values_equivalent(a, b):
            if a is None and b is None:
                return True
            if a is None or b is None:
                return False
            try:
                a_num = float(a)
                b_num = float(b)
                return abs(a_num - b_num) <= max(1e-9, 1e-9 * max(abs(a_num), abs(b_num), 1.0))
            except (ValueError, TypeError):
                return str(a).strip() == str(b).strip()
        
        for mod in plan["modifications"]:
            obj_type_input = mod.get("object_type")
            name_filter = mod.get("name_filter")
            apply_to_all = mod.get("apply_to_all", True)
            fields_to_mod = mod.get("fields", {})
            
            target_obj_type = None
            if obj_type_input in self.base_idf.idfobjects:
                target_obj_type = obj_type_input
            else:
                normalized_input = obj_type_input.lower().replace(":", "").replace("_", "").replace(" ", "")
                for available_type in self.base_idf.idfobjects.keys():
                    norm_avail = available_type.lower().replace(":", "").replace("_", "").replace(" ", "")
                    if norm_avail == normalized_input or (norm_avail.startswith(normalized_input) and len(normalized_input) >= 5):
                        target_obj_type = available_type
                        break
            
            if not target_obj_type:
                self.logger.warning(f"跳过: 找不到对象类型 '{obj_type_input}'")
                continue

            if name_filter and apply_to_all:
                self.logger.info(
                    f"  [批量应用] {target_obj_type} 提供了 name_filter='{name_filter}'，"
                    f"但当前策略为同字段批量修改，将应用到该对象类型全部实例。"
                )

            for obj in self.base_idf.idfobjects[target_obj_type]:
                obj_name = self._get_object_identifier(obj)
                if (not apply_to_all) and name_filter and obj_name != name_filter:
                    continue
                
                for field_input, value_expr in fields_to_mod.items():
                    clean_field = field_input.split('{')[0].strip()
                    valid_attrs = obj.fieldnames
                    target_attr = None
                    method_target = self._get_method_target_field(target_obj_type, obj)

                    # 对有 Method 约束的对象：
                    # - 不再强制覆盖为当前生效字段，允许探索同对象的其他数值字段；
                    # - 若字段无法匹配，才退化到当前生效字段，保持执行稳定性。
                    if self._has_method_mapping(target_obj_type):
                        method_field_name = self._get_method_field_name(target_obj_type)
                        method_value = getattr(obj, method_field_name, None)

                        norm_llm_field = clean_field.lower().replace("_", "").replace(" ", "")

                        # 先尝试按LLM建议字段精确匹配
                        if hasattr(obj, clean_field.replace(" ", "_")):
                            target_attr = clean_field.replace(" ", "_")
                        else:
                            for attr in valid_attrs:
                                if attr.lower().replace("_", "").replace(" ", "") == norm_llm_field:
                                    target_attr = attr
                                    break

                        # 无法匹配LLM字段时，才回退到当前Method生效字段
                        if not target_attr and method_target and method_target in valid_attrs:
                            target_attr = method_target
                            self.logger.info(
                                f"  [Method回退字段] {target_obj_type} ({obj_name}): "
                                f"LLM建议字段 '{clean_field}' 无法匹配，按当前Method('{method_value}')使用 '{target_attr}'"
                            )
                        elif target_attr and method_target and target_attr != method_target:
                            self.logger.info(
                                f"  [Method非生效字段] {target_obj_type} ({obj_name}): "
                                f"当前Method='{method_value}' 生效字段为 '{method_target}'，"
                                f"本次允许探索字段 '{target_attr}'"
                            )
                    else:
                        if hasattr(obj, clean_field.replace(" ", "_")):
                            target_attr = clean_field.replace(" ", "_")
                        else:
                            norm_field = clean_field.lower().replace("_", "").replace(" ", "")
                            for attr in valid_attrs:
                                if attr.lower().replace("_", "").replace(" ", "") == norm_field:
                                    target_attr = attr
                                    break

                    if not target_attr:
                        self.logger.warning(
                            f"  [跳过修改] {target_obj_type} ({obj_name}): "
                            f"无法匹配字段 '{clean_field}'，可用字段数={len(valid_attrs)}"
                        )
                        continue
                    # 读取当前实例的原值（先于可修改字段判断），以做更精确的逐实例判断
                    old_value = getattr(obj, target_attr, None)

                    # 如果知识库已分析出该对象类型的可修改字段集合，且目标字段不在集合中，
                    # 则仅当当前实例也没有可用数值时才跳过（避免因为同类型其他实例缺失字段而误跳过）。
                    try:
                        modifiable = self.knowledge_base._get_modifiable_fields(target_obj_type)
                    except Exception:
                        modifiable = set()

                    if modifiable and (target_attr not in modifiable):
                        if not self._is_numeric_value(old_value):
                            self.logger.info(
                                f"  [跳过修改] {target_obj_type} ({obj_name}): {target_attr} 未被标记为可修改字段，且当前实例无数值，跳过"
                            )
                            continue
                    
                    # 检查是否为EnergyPlus特殊关键字，如果是则跳过修改
                    # 这些关键字代表自动计算、特定行为等，不能被改成0或其他数值
                    if self._is_special_value(old_value):
                        self.logger.info(f"  [跳过修改] {target_obj_type} ({obj_name}): {target_attr} 原值为 '{old_value}'（特殊关键字），跳过")
                        continue

                    # 非数值字符串（如 None、DifferentialDryBulb 等枚举）不进行数值修改
                    if isinstance(old_value, str) and not self._is_numeric_value(old_value):
                        self.logger.info(f"  [跳过修改] {target_obj_type} ({obj_name}): {target_attr} 原值为 '{old_value}'（非数值字符串），跳过")
                        continue
                    
                    final_value = self._evaluate_expression(value_expr, old_value)
                    
                    # 【前置检查】关键参数必须符合基本约束，防止负值等非法参数导致CTF收敛问题
                    if not self._validate_parameter_value(target_obj_type, target_attr, final_value):
                        self.logger.warning(
                            f"  [参数验证失败] {target_obj_type} ({obj_name}): {target_attr}={final_value} "
                            f"不符合有效范围，已跳过修改"
                        )
                        continue
                    
                    # 计算修改系数
                    try:
                        old_num = float(old_value) if old_value else 0.0
                        new_num = float(final_value) if final_value else 0.0
                        if old_num != 0:
                            coefficient = new_num / old_num
                        else:
                            coefficient = None
                    except (ValueError, TypeError):
                        coefficient = None
                    
                    # 检查参数修改的相关性与一致性
                    coherence_warnings = self._check_parameter_coherence(
                        target_obj_type, target_attr, old_value, final_value, coefficient
                    )
                    if coherence_warnings:
                        self.logger.warning(f"  ⚠️  参数相关性警告 ({target_obj_type}.{target_attr}): {coherence_warnings}")
                    
                    target_updates.append({
                        "type": target_obj_type,
                        "name": obj_name,
                        "field": target_attr,
                        "old_value": old_value,
                        "value": final_value,
                        "coefficient": coefficient,
                        "expression": value_expr
                    })

        if not target_updates:
            self.logger.warning("没有产生有效的修改计划，跳过保存")
            return
        
        # ========== 【关键】先执行物理方向强约束，防止关键负荷参数被增大 ==========
        target_updates = self._enforce_no_reverse_energy_updates(target_updates)

        # ========== 再过滤相关参数反向修改 ==========
        target_updates = self._filter_conflicting_parameter_modifications(target_updates)

        # ========== 物理约束修正：防止生成非法IDF（如玻璃参数组合越界） ==========
        target_updates = self._enforce_physical_constraints(target_updates)

        # 约束修正后再次剔除“无实际变化”项，避免它们进入修改摘要与最终汇总
        if target_updates:
            filtered_updates = []
            post_constraint_noop = 0
            for upd in target_updates:
                if _values_equivalent(upd.get('old_value'), upd.get('value')):
                    post_constraint_noop += 1
                    continue
                filtered_updates.append(upd)
            target_updates = filtered_updates
            skipped_noop_count += post_constraint_noop
        
        if not target_updates:
            if skipped_noop_count > 0:
                self.logger.info(f"[无效修改过滤] 本轮共跳过{skipped_noop_count}项原值=目标值的无效修改")
            self.logger.warning("所有修改因参数冲突或无实际变化被过滤，跳过保存")
            return

        if skipped_noop_count > 0:
            self.logger.info(f"[无效修改过滤] 本轮共跳过{skipped_noop_count}项原值=目标值的无效修改")

        parameter_detail_lines = self._format_parameter_detail_lines(target_updates)
        if current_workflow_id and current_workflow_id in self.workflows:
            self.workflows[current_workflow_id]['last_parameter_detail_lines'] = list(parameter_detail_lines)
            self.workflows[current_workflow_id]['last_parameter_updates'] = [
                {
                    'type': upd.get('type'),
                    'name': upd.get('name'),
                    'field': upd.get('field'),
                    'old_value': upd.get('old_value'),
                    'value': upd.get('value'),
                    'coefficient': upd.get('coefficient'),
                    'expression': upd.get('expression'),
                }
                for upd in target_updates
            ]

        # ========== 【修改摘要】先于【计划修改】输出 ==========
        self.logger.info("\n" + "="*100)
        self.logger.info("【修改摘要】汇总 - 快速查看修改概览")
        self.logger.info("="*100)
        
        # 按对象型号和名称分组统计
        updates_by_obj = {}
        for update in target_updates:
            key = f"{update['type']} ({update['name']})"
            if key not in updates_by_obj:
                updates_by_obj[key] = []
            updates_by_obj[key].append(update)
        
        total_modifications = len(target_updates)
        self.logger.info(f"总修改数: {total_modifications}")
        self.logger.info("")

        def _format_change_info(old_value, new_value, coefficient):
            """格式化修改幅度，兼容乘除与加减表达式。"""
            try:
                old_num = float(old_value)
                new_num = float(new_value)
            except (ValueError, TypeError):
                return " [无法计算变化量: 非数值字段]"

            delta = new_num - old_num
            if abs(delta) < 1e-12:
                return " [不变]"

            if old_num != 0:
                ratio = delta / abs(old_num)
                if delta > 0:
                    return f" [增加 {ratio:.2%} ({delta:+.6g})]"
                return f" [降低 {abs(ratio):.2%} ({delta:+.6g})]"

            # old_num == 0 时，百分比无意义，使用绝对增减量展示
            if delta > 0:
                return f" [增加 {delta:+.6g} (基值为0，无法计算百分比)]"
            return f" [降低 {delta:+.6g} (基值为0，无法计算百分比)]"
        
        for obj_key, updates_list in sorted(updates_by_obj.items()):
            self.logger.info(f"▶ {obj_key}")
            for update in updates_list:
                old_val = update.get('old_value', '?')
                new_val = update['value']
                expression = update.get('expression', '')
                coef = update.get('coefficient')
                field = update['field']
                coef_info = _format_change_info(old_val, new_val, coef)
                
                self.logger.info(f"  • 字段: {field}")
                self.logger.info(f"    原值: {old_val} → 新值: {new_val}{coef_info}")
                if expression:
                    self.logger.info(f"    表达式: {expression}")
            self.logger.info("")
        
        self.logger.info("="*100)
        self.logger.info("【计划修改】详情 - 逐一修改具体信息")
        self.logger.info("="*100)
        for update in target_updates:
            obj_type = update['type']
            obj_name = update['name']
            field = update['field']
            old_value = update['old_value']
            new_value = update['value']
            self.logger.info(f"  [计划修改] {obj_type} ({obj_name}): {field}")
            self.logger.info(f"    原值: {old_value} → 新值: {new_value}")
        self.logger.info("="*100)
        self.logger.info("开始执行IDF文本替换...")
        self.logger.info("="*100 + "\n")
        # ========== END 修改摘要和计划修改输出 ==========

        try:
            with open(source_idf_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except UnicodeDecodeError:
            with open(source_idf_path, 'r', encoding='latin-1') as f:
                lines = f.readlines()

        new_lines = []
        current_obj_type = None
        current_obj_name = None
        in_object = False
        
        updates_map = {}
        for item in target_updates:
            t = item['type'].upper()
            n = item['name'].upper()
            f = item['field'].upper()
            if t not in updates_map:
                updates_map[t] = {}
            if n not in updates_map[t]:
                updates_map[t][n] = {}
            updates_map[t][n][f] = item['value']

        # 记录都有哪些计划修改
        planned_modifications_count = sum(len(v) for u in updates_map.values() for v in u.values())
        self.logger.info(f"\n计划修改总数: {planned_modifications_count}")
        executed_modifications = set()
        locked_skipped = set()

        for line in lines:
            stripped = line.strip()
            
            if not in_object and stripped and not stripped.startswith('!'):
                parts = stripped.split('!')[0].strip().split(',')
                possible_type = parts[0].strip().replace(';', '')
                
                if possible_type.upper() in updates_map:
                    current_obj_type = possible_type.upper()
                    in_object = True
                    current_obj_name = "N/A"
                else:
                    if ',' in stripped or ';' in stripped:
                        in_object = True
                        current_obj_type = "UNKNOWN"
                        current_obj_name = "N/A"

            if in_object:
                if ';' in line.split('!')[0]:
                    in_object = False
                
                # 对象名识别：只识别精确的特定注释，避免子串误匹配
                # 大多数对象的第一个字段是 "!- Name"
                # 但某些对象的第一个字段不同，需要特殊处理
                if "!- Name" in line:
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                elif "!- Zone or ZoneList Name" in line and current_obj_type == "SIZING:ZONE":
                    # Sizing:Zone特殊处理：第一个字段是Zone or ZoneList Name
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                elif "!- AirLoop Name" in line and current_obj_type == "SIZING:SYSTEM":
                    # Sizing:System特殊处理：第一个字段是AirLoop Name
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                elif "!- Plant or Condenser Loop Name" in line and current_obj_type == "SIZING:PLANT":
                    # Sizing:Plant特殊处理：第一个字段是Plant or Condenser Loop Name
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                
                if current_obj_type in updates_map:
                    if '!' in line:
                        comment_part = line.split('!')[1].strip()
                        if comment_part.startswith('- '):
                            field_comment = comment_part[2:].strip().upper()
                        else:
                            field_comment = comment_part.upper()
                        
                        target_fields = updates_map[current_obj_type].get(current_obj_name, {})
                        
                        matched_val = None
                        matched_field_key = None
                        norm_comment = self._normalize_field_label(field_comment)
                        for target_field_key, target_val in target_fields.items():
                            norm_target = self._normalize_field_label(target_field_key)
                            if norm_target == norm_comment:
                                matched_val = target_val
                                matched_field_key = target_field_key
                                break
                        
                        if matched_val is not None:
                            # ITE 场景下硬锁 Lights.Return_Air_Fraction，禁止任何修改
                            if self._is_ite_return_air_fraction_locked(current_obj_type, matched_field_key):
                                self.logger.info(
                                    f"  [跳过修改-ITE锁定] {current_obj_type} ({current_obj_name}): {matched_field_key} - ITE 场景下该字段禁止修改"
                                )
                                new_lines.append(line)
                                continue

                            # 关键词限制检查：某些字段需要建议中包含特定关键词才能修改
                            if not self._check_modification_allowed(current_obj_type, matched_field_key):
                                self.logger.info(
                                    f"  [跳过修改] {current_obj_type} ({current_obj_name}): {matched_field_key} "
                                    f"- 建议中未包含必需的关键词，不允许修改此字段"
                                )
                                new_lines.append(line)
                                continue
                            # 检查字段锁（若字段被锁定则跳过修改）
                            lock_key_full = f"{current_obj_type}.{current_obj_name}.{matched_field_key.upper()}"
                            if lock_key_full in (getattr(self, 'field_locks', {}) or {}):
                                self.logger.info(
                                    f"  [跳过修改-已锁定] {current_obj_type} ({current_obj_name}): {matched_field_key} - 字段已锁定，禁止进一步修改"
                                )
                                new_lines.append(line)
                                # 记录被锁定跳过的计划修改，不计入未找到字段的警告
                                exec_key_locked = f"{current_obj_type}_{current_obj_name}_{matched_field_key}"
                                locked_skipped.add(exec_key_locked)
                                continue
                            
                            idx_bang = line.find('!')
                            if idx_bang == -1:
                                original_content = line
                                comment_full = ''
                            else:
                                original_content = line[:idx_bang]
                                comment_full = line[idx_bang:]

                            m = re.match(r"^(\s*)([-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?)(\s*)([,;].*)$", original_content.rstrip('\r\n'))
                            if m:
                                leading = m.group(1)
                                spaces_after = m.group(3)
                                rest = m.group(4)
                                new_original_content = f"{leading}{matched_val}{spaces_after}{rest}"
                            else:
                                parts = original_content.rstrip('\r\n').split(',', 1)
                                sep = ','
                                if len(parts) == 1:
                                    parts = original_content.rstrip('\r\n').split(';', 1)
                                    sep = ';'
                                if len(parts) == 2:
                                    leading = parts[0][:len(parts[0]) - len(parts[0].lstrip())]
                                    tail = parts[1]
                                    new_original_content = f"{leading}{matched_val}{sep}{tail}"
                                else:
                                    new_original_content = original_content.rstrip('\r\n')

                            new_line = new_original_content + comment_full
                            line = new_line
                            exec_key = f"{current_obj_type}_{current_obj_name}_{matched_field_key}"
                            executed_modifications.add(exec_key)
                            self.logger.info(f"  [文本替换成功] {current_obj_type} ({current_obj_name}): {matched_field_key} -> {matched_val}")

            new_lines.append(line)

        # 检查是否有计划修改没有被执行
        self.logger.info(f"\n已执行修改数: {len(executed_modifications)}")
        # 计算真正未在 IDF 中找到的计划修改（排除被锁定跳过的项）
        effective_unmatched = planned_modifications_count - len(executed_modifications) - len(locked_skipped)
        if effective_unmatched > 0:
            self.logger.warning(f"⚠️ 警告：{effective_unmatched}个计划修改未在IDF中找到对应字段！")
            self.logger.warning("可能原因：")
            self.logger.warning("  1. LLM建议修改的字段在IDF中不存在")
            self.logger.warning("  2. 优化建议中提出的对象不符合当前支持的对象类型")
            self.logger.warning("  3. 字段名大小写或格式不匹配")

        with open(output_idf_path, 'w', encoding='utf-8') as f:
            f.writelines(new_lines)
        self.logger.info(f"算例已保存至: {output_idf_path}")
        
        # ========== 本轮修改统计（仅列出已执行的修改） ==========
        # 构造已执行修改的详细列表并传入打印函数，避免把计划修改直接当作已执行修改列出
        executed_updates = []
        try:
            for u in target_updates:
                key = f"{u.get('type','').upper()}_{u.get('name','').upper()}_{u.get('field','').upper()}"
                if key in executed_modifications:
                    executed_updates.append(u)
        except Exception:
            executed_updates = []

        self._print_modification_statistics(executed_updates)
        
        # ========== 更新字段修改频率统计 ==========
        self._update_field_modification_history(target_updates)

    def _execute_modifications(self, plan, output_idf_path, source_idf_path):
        """执行实际的 IDF 修改"""
        return self._do_modification_work(plan, output_idf_path, source_idf_path)
