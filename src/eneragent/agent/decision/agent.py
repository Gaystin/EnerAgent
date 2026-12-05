from __future__ import annotations

from time import perf_counter

from eppy.modeleditor import IDF
from openai import OpenAI

from eneragent.knowledge.service import EnergyPlusKnowledgeBase
from .fallback import DecisionFallback
from .plan_parser import PlanParser
from .plan_repair import PlanRepair
from .plan_validator import PlanValidator
from .prompts.user import DecisionPromptBuilder


class DecisionAgent(DecisionPromptBuilder, PlanParser, PlanValidator, PlanRepair, DecisionFallback):
    def generate_optimization_suggestions(self, metrics, iteration):
        """基于能耗数据调用LLM获取优化建议"""
        self.logger.info(f"\n【LLM优化分析】第{iteration}轮")
        self.logger.info("-" * 80)
        self.current_iteration = iteration
        self._update_building_mode_context(metrics)

        if not self.client:
            self.logger.error("OpenRouter客户端未初始化")
            return None

        user_request = self._build_optimization_request(metrics, iteration)
        # 保存当前建议文本，用于后续关键词检查
        self.current_user_request = user_request

        try:
            IDF.setiddname(self.idd_path)
            self.base_idf = IDF(self.current_idf_path)
            if self.knowledge_base is not None:
                self.knowledge_base._analyze_modifiable_fields(self.base_idf)
        except Exception as e:
            self.logger.error(f"加载当前IDF失败: {e}")
            return None

        plan = self.generate_plan_with_knowledge_base(user_request)
        if not plan:
            self.logger.error("LLM未返回有效修改方案")
            return None

        self._log_plan_reasoning(
            stage="最终采用方案",
            plan=plan,
            level="info"
        )
        if plan.get('confidence'):
            self.logger.info(f"[置信度] {plan['confidence']}")

        # 如果LLM无法找到与5个建议相关的修改方案，返回None以使用默认方案
        if plan.get('clarification_needed') or not plan.get('modifications'):
            self.logger.warning("LLM无法推荐有效修改方案，将使用默认优化策略")
            return None

        return plan

    def generate_plan_with_knowledge_base(self, user_request):
        """使用知识库生成修改计划（与 main.py 逻辑保持一致）"""
        if not self.knowledge_base:
            self.logger.error("知识库未加载，无法生成计划")
            return None

        enhanced_context = self.knowledge_base.get_enhanced_context(user_request)

        if not enhanced_context['matched_objects']:
            self.logger.warning("知识库未找到匹配对象")
            return None

        kb_context = {
            'user_intent': enhanced_context['user_intent_analysis'],
            'candidates': []
        }

        for obj in enhanced_context['matched_objects']:
            obj_type = obj['object_type']
            candidate_fields = obj['candidate_fields']

            if self._has_ite_aircooled_object() and str(obj_type).upper() == 'LIGHTS':
                candidate_fields = [
                    field_info for field_info in candidate_fields
                    if self._normalize_field_label(field_info.get('field_name', '')) != 'RETURN_AIR_FRACTION'
                ]

            # 对有Method约束的对象，不再裁剪字段集合，避免在进入LLM前丢失潜在高价值字段。
            # 仅做“当前激活字段优先展示”的弱排序提示。
            if self._has_method_mapping(obj_type):
                active_fields = self._get_active_method_fields_for_object_type(obj_type)
                if active_fields:
                    candidate_fields = sorted(
                        candidate_fields,
                        key=lambda f: (0 if f.get('field_name') in active_fields else 1, str(f.get('field_name', '')).upper())
                    )

            current_values = {}
            if obj_type in self.base_idf.idfobjects and len(self.base_idf.idfobjects[obj_type]) > 0:
                for field_info in candidate_fields:
                    field = field_info['field_name']
                    current_values[field] = self._pick_representative_field_value(obj_type, field)

            # 优先保留当前可修改（数值且非特殊关键字）的字段，降低无效字段噪声。
            modifiable_candidate_fields = []
            for field_info in candidate_fields:
                field_name = field_info.get('field_name')
                current_value = current_values.get(field_name, "未设置")
                if self._is_numeric_value(current_value) and (not self._is_special_value(current_value)):
                    modifiable_candidate_fields.append(field_info)

            if modifiable_candidate_fields:
                candidate_fields = modifiable_candidate_fields

            field_semantics_list = []
            for field_info in candidate_fields:
                field_semantics_list.append({
                    'field_name': field_info['field_name'],
                    'description': field_info.get('description', ''),
                    'unit': field_info.get('unit', ''),
                    'range': field_info.get('range', []),
                    'semantic': field_info.get('semantic', ''),
                    'related_concepts': field_info.get('related_concepts', [])
                })

            # 与字段语义列表保持一致，避免展示被过滤掉的无效字段值。
            current_values = {f['field_name']: current_values.get(f['field_name'], "未设置") for f in candidate_fields}

            kb_context['candidates'].append({
                'object_type': obj_type,
                'description': obj['description'],
                'object_count': len(self.base_idf.idfobjects.get(obj_type, [])),
                'field_semantics': field_semantics_list,
                'current_sample_values': current_values
            })
        candidates_count = len(kb_context.get('candidates', [])) if isinstance(kb_context, dict) else 0
        min_categories = min(4, max(3, candidates_count)) if candidates_count > 0 else 4
        max_modifications = min(6, max(4, candidates_count if candidates_count > 0 else 6))
        min_modifications = max(4, min(5, max_modifications))

        # 不启用“低频补充/反重复”约束，仅保留覆盖度与可执行性要求
        enable_novelty_constraints = False
        base_novelty_directive = ""
        system_prompt = self.knowledge_base.build_system_prompt(
            optimization_mode=self.optimization_mode,
            target_saving_pct=(
                self.early_stop_target_total_saving_pct
                if self.optimization_mode == "target"
                else None
            ),
        )
        mode = str(getattr(self, 'current_building_mode', '冷热均衡') or '冷热均衡')
        ratio = getattr(self, 'current_heating_to_cooling_ratio', None)
        ratio_text = "无法计算" if ratio is None else f"{ratio:.3f}"
        system_prompt += (
            f"\n\n【建筑模式约束】当前基准建筑模式为：{mode}。"
            f"供暖/制冷能耗比={ratio_text}。"
            f"仅对连接HVAC的区域，供暖主导时降低 Fraction_Lost，制冷主导时提高 Fraction_Lost；"
            f"无HVAC区域的 ElectricEquipment.Fraction_Lost 保持原值，包括设备通过 ZoneList、Space 或 SpaceList 关联到这些区域的情况。"
            f"同时将 Fraction_Radiant 视为同类热分配字段保持谨慎，冷热均衡时避免频繁反向调整。"
            f"Zone_Cooling_Design_Supply_Air_Temperature 与 Zone_Heating_Design_Supply_Air_Temperature"
            f" 的累积偏移分别不得超过初始值 +2°C / -2°C。"
        )
        # 数据中心场景提示注入：若 IDF 中存在 ElectricEquipment:ITE:AirCooled，则在 system prompt 中加入物理约束说明
        try:
            ite_present = False
            for ot in getattr(self.base_idf, 'idfobjects', {}) or {}:
                ot_u = str(ot).upper()
                if 'ELECTRICEQUIPMENT:ITE:AIRCOOLED' in ot_u or ot_u.startswith('ELECTRICEQUIPMENT:ITE'):
                    ite_present = True
                    break
            if ite_present:
                system_prompt += "\n\n【数据中心场景物理约束】\n- 本模型含 ElectricEquipment:ITE:AirCooled，IT 设备功率随进气温度线性增加（Power_factor = -1.0 + PLR + 0.06667 × T_inlet），禁止建议升高冷却送风温度。\n- Sizing:Zone / Sizing:System 中的温度参数为系统定型参数，升高冷却温度将导致设计风量增大、风机能耗上升，且同时拉升 IT 设备功耗，严禁作为节能手段使用。\n- Design_Level = 0 的 ElectricEquipment 对象的 Fraction_* 字段对能耗无影响，禁止将其列入优化建议。"
        except Exception:
            pass
        field_usage_summary = self._get_field_usage_summary()
        user_prompt = self.knowledge_base.build_user_prompt(
            user_request=user_request,
            kb_context=kb_context,
            field_usage_summary=field_usage_summary,
            min_categories=min_categories,
            min_modifications=min_modifications,
            max_modifications=max_modifications,
            enable_novelty_constraints=enable_novelty_constraints,
            base_novelty_directive=base_novelty_directive,
            optimization_mode=self.optimization_mode,
        )

        try:
            rejected_reasoning_seen = set()
            plan = self._request_plan_from_llm(system_prompt, user_prompt)
            if not plan:
                return None

            max_repair_attempts = max(2, min(3, len(kb_context.get('candidates', [])) // 3 if isinstance(kb_context, dict) else 2))

            # 不做“低频补充/反重复”增强，避免形成功能性限制

            category_count = self._count_plan_categories(plan)
            category_attempt = 0
            while category_count < min_categories and category_attempt < max_repair_attempts:
                category_attempt += 1
                start_reason = f"当前覆盖{category_count}/{min_categories}，对象类别不足"
                self._log_repair_step("类别覆盖校验", category_attempt, "start", reason=start_reason)
                self._log_rejected_plan_reasoning(
                    "类别覆盖触发纠偏",
                    plan,
                    rejected_reasoning_seen,
                    reason=f"对象类别覆盖不足：当前{category_count}，要求至少{min_categories}",
                    attempt_label=f"第{category_attempt}次纠偏",
                    include_reasoning=True,
                    include_reason=False,
                    stage_suffix=f"第{category_attempt}次纠偏前失败候选（类别覆盖）"
                )
                repair_prompt = user_prompt + f"""

【纠偏重生成（必须遵守）】
你上一版仅覆盖{category_count}个优化方面，未达到要求。
请重新生成JSON，并满足：
1) modifications 至少覆盖{min_categories}个不同对象类别（优化方面）
2) 优先扩大对象与字段组合覆盖，并优先选择预期收益更高的组合
3) 优先扩大对象和字段覆盖，避免无效重复尝试
4) 若提到“阈值/上下限/限制/最大/最小”，可修改IdealLoads阈值字段；否则优先修改Sizing:Zone设计温度字段
5) 不得修改特殊关键字字段（autosize/autocalculate等）
"""
                repaired_plan = self._request_plan_from_llm(system_prompt, repair_prompt, temperature=min(0.35, 0.12 + 0.06 * category_attempt))
                if repaired_plan:
                    self._log_repair_step("类别覆盖校验", category_attempt, "end", "已收到LLM返回")
                    repaired_augmented_plan = self._force_plan_diversity(
                        repaired_plan,
                        kb_context,
                        target_min_categories=min_categories,
                        enforce_novelty=False
                    ) if enable_novelty_constraints else None
                    candidate_plan = repaired_augmented_plan if repaired_augmented_plan else repaired_plan
                    repaired_count = self._count_plan_categories(candidate_plan)
                    if repaired_count >= category_count:
                        plan = candidate_plan
                        category_count = repaired_count
                        self._log_repair_step("类别覆盖校验", category_attempt, "passed", result=f"覆盖提升至{repaired_count}/{min_categories}")
                    else:
                        self._log_repair_step("类别覆盖校验", category_attempt, "failed", reason=f"重生成后覆盖{repaired_count}/{min_categories}")
                        self._log_rejected_plan_reasoning(
                            "类别覆盖纠偏后仍不足",
                            candidate_plan,
                            rejected_reasoning_seen,
                            reason=f"重生成后类别仍不足：当前{repaired_count}，目标至少{min_categories}",
                            attempt_label=f"第{category_attempt}次纠偏",
                            stage_suffix=f"第{category_attempt}次纠偏返回候选（类别覆盖）",
                            include_reason=False
                        )
                else:
                    self._log_repair_step("类别覆盖校验", category_attempt, "end", "LLM未返回有效方案")

            if category_count < min_categories:
                self.logger.warning(
                    f"LLM纠偏后类别覆盖仍不足（{category_count}/{min_categories}），启动自动字段补全提升覆盖度"
                )
                forced_category_plan = self._force_plan_diversity(
                    plan,
                    kb_context,
                    target_min_categories=min_categories,
                    enforce_novelty=False
                )
                if forced_category_plan:
                    forced_category_count = self._count_plan_categories(forced_category_plan)
                    if forced_category_count > category_count:
                        plan = forced_category_plan
                        category_count = forced_category_count
                        self.logger.info(f"✓ 自动补全后类别覆盖提升至{category_count}个优化方面")

            if category_count < min_categories:
                self.logger.warning(
                    f"最终类别覆盖仍为{category_count}/{min_categories}。已达到纠偏与补全上限，将使用当前最优可行方案继续运行"
                )

            temp_issue = self._get_temperature_mapping_issue(plan, user_request)
            if temp_issue:
                self.logger.warning(f"温度字段映射检查未通过：{temp_issue}，触发一次纠偏重生成")
                self._log_repair_step("温度映射校验", 1, "start", reason=temp_issue)
                self._log_rejected_plan_reasoning(
                    "温度映射触发纠偏",
                    plan,
                    rejected_reasoning_seen,
                    reason=temp_issue,
                    attempt_label="第1次纠偏",
                    include_reasoning=True,
                    include_reason=False,
                    stage_suffix="第1次纠偏前失败候选（温度映射）"
                )
                temp_repair_prompt = user_prompt + f"""

【温度映射纠偏（必须遵守）】
{temp_issue}

规则：
1) 如果文本没有“阈值/上下限/限制/最大/最小”等语义，禁止修改 IdealLoads 的
   Minimum_Cooling_Supply_Air_Temperature / Maximum_Heating_Supply_Air_Temperature。
2) 此时应优先修改 Sizing:Zone 的
   Zone_Cooling_Design_Supply_Air_Temperature / Zone_Heating_Design_Supply_Air_Temperature。
3) 如果文本出现阈值语义，允许修改 IdealLoads 阈值字段；并鼓励同时保留设计温度优化。
4) 可自由组合对象字段，优先保证物理合理与可执行。
请重新生成严格JSON。
"""
                temp_repaired_plan = self._request_plan_from_llm(system_prompt, temp_repair_prompt, temperature=0.18)
                if temp_repaired_plan:
                    self._log_repair_step("温度映射校验", 1, "end", "已收到LLM返回")
                    repaired_issue = self._get_temperature_mapping_issue(temp_repaired_plan, user_request)
                    if not repaired_issue:
                        plan = temp_repaired_plan
                        self._log_repair_step("温度映射校验", 1, "passed", result="返回方案满足映射规则")
                    else:
                        self._log_repair_step("温度映射校验", 1, "failed", reason=repaired_issue)
                        self._log_rejected_plan_reasoning(
                            "温度映射纠偏后仍不满足",
                            temp_repaired_plan,
                            rejected_reasoning_seen,
                            reason=repaired_issue,
                            attempt_label="第1次纠偏",
                            stage_suffix="第1次纠偏返回候选（温度映射）",
                            include_reason=False
                        )
                        self.logger.warning(f"温度字段映射纠偏后仍未完全满足：{repaired_issue}，将继续执行当前最优可行方案")
                else:
                    self._log_repair_step("温度映射校验", 1, "end", "LLM未返回有效方案")

            # ========== 字段多样性检查 ==========
            is_diverse, diversity_issue = self._check_field_diversity(plan)
            diversity_attempt = 0
            while not is_diverse and diversity_issue and diversity_attempt < max_repair_attempts:
                diversity_attempt += 1
                self._log_repair_step("字段多样性校验", diversity_attempt, "start", reason=diversity_issue)
                self._log_rejected_plan_reasoning(
                    "字段多样性触发纠偏",
                    plan,
                    rejected_reasoning_seen,
                    reason=diversity_issue,
                    attempt_label=f"第{diversity_attempt}次纠偏",
                    include_reasoning=True,
                    include_reason=False,
                    stage_suffix=f"第{diversity_attempt}次纠偏前失败候选（字段多样性）"
                )
                diversity_repair_prompt = user_prompt + f"""

【字段多样性纠偏（必须遵守）】
{diversity_issue}

要求：
1) 避免过度集中于少数字段，保持对象与字段覆盖度
2) 在保证可执行和物理合理前提下，优先选择预期节能贡献更高的字段组合
3) 至少覆盖多个对象类别（建议>=3）
4) 参考【历史字段修改频率统计】，用于观察分布，不作为硬性选择限制
5) 对象与字段组合应体现清晰的收益导向，避免低收益试探
请重新生成包含更多样化字段的JSON方案。
"""
                diversity_repaired_plan = self._request_plan_from_llm(system_prompt, diversity_repair_prompt, temperature=min(0.4, 0.16 + 0.08 * diversity_attempt))
                if diversity_repaired_plan:
                    self._log_repair_step("字段多样性校验", diversity_attempt, "end", "已收到LLM返回")
                    repaired_augmented_plan = self._force_plan_diversity(
                        diversity_repaired_plan,
                        kb_context,
                        target_min_categories=min_categories,
                        enforce_novelty=False
                    ) if enable_novelty_constraints else None
                    candidate_plan = repaired_augmented_plan if repaired_augmented_plan else diversity_repaired_plan
                    repaired_is_diverse, repaired_issue = self._check_field_diversity(candidate_plan)
                    if repaired_is_diverse:
                        plan = candidate_plan
                        self._log_repair_step("字段多样性校验", diversity_attempt, "passed", result="返回方案通过多样性校验")
                        self.logger.info("✓ 多样性纠偏成功，已采用新方案")
                        is_diverse = True
                        diversity_issue = None
                    else:
                        self._log_repair_step("字段多样性校验", diversity_attempt, "failed", reason=repaired_issue)
                        self._log_rejected_plan_reasoning(
                            "多样性纠偏后仍不满足",
                            candidate_plan,
                            rejected_reasoning_seen,
                            reason=repaired_issue,
                            attempt_label=f"第{diversity_attempt}次纠偏",
                            stage_suffix=f"第{diversity_attempt}次纠偏返回候选（字段多样性）",
                            include_reason=False
                        )
                        plan = candidate_plan
                        is_diverse = False
                        diversity_issue = repaired_issue
                else:
                    self._log_repair_step("字段多样性校验", diversity_attempt, "end", "LLM未返回有效方案")

            if not is_diverse and diversity_issue:
                # 多样性纠偏LLM仍未完全满足时，执行系统自动多样性重排
                self.logger.warning("多样性纠偏后仍未完全满足，启动自动多样性重排补救")
                diversity_forced_plan = self._force_plan_diversity(
                    plan,
                    kb_context,
                    target_min_categories=min_categories,
                    enforce_novelty=False
                ) if enable_novelty_constraints else None
                if diversity_forced_plan:
                    forced_is_diverse, forced_issue = self._check_field_diversity(diversity_forced_plan)
                    if forced_is_diverse:
                        plan = diversity_forced_plan
                        self.logger.info("✓ 自动多样性重排已完成，已采用重排方案")
                    else:
                        if diversity_forced_plan:
                            plan = diversity_forced_plan
                        self.logger.warning(f"自动多样性重排后仍未完全满足：{forced_issue}，将继续执行当前最优可行方案")

            return plan
        except Exception as e:
            self.logger.error(f"LLM 调用失败: {e}")
            return None

    def _request_plan_from_llm(self, system_prompt, user_prompt, temperature=0.0):
        """统一的LLM请求入口，负责调用与token日志和详细token统计。"""
        owner = self._run_owner
        with self.workflows_lock:
            owner.llm_calls_count += 1
            call_index = owner.llm_calls_count

        workflow_id = getattr(self._log_context, 'workflow_id', None) or getattr(self, 'current_workflow_id', None)
        iteration_in_context = getattr(self._log_context, 'iteration', None)
        llm_start = perf_counter()
        self.logger.info(f"\n🤖 【调用LLM】第{call_index}次调用 - 模型: openai/gpt-5.4")

        try:
            response = self.client.chat.completions.create(
                model="openai/gpt-5.4",
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            plan = self._parse_plan_json(response.choices[0].message.content)
            plan = self._deduplicate_plan_modifications(plan, context_tag=f"LLM返回#{call_index}")
            usage = response.usage
        finally:
            llm_elapsed = perf_counter() - llm_start
            self._record_workflow_timing(
                workflow_id,
                "llm",
                llm_elapsed,
                call_label=f"llm_call_{call_index}",
                extra={
                    'global_call_index': call_index,
                    'temperature': temperature,
                    'iteration': iteration_in_context
                }
            )
            if workflow_id:
                iter_label = f"第{iteration_in_context}轮" if iteration_in_context else "未知轮次"
                self.logger.info(
                    f"【计时】[{workflow_id}] LLM调用 #{call_index} ({iter_label}) 耗时: {llm_elapsed:.2f}s"
                )

        # 详细token统计
        input_tokens = getattr(usage, 'prompt_tokens', 0)
        output_tokens = getattr(usage, 'completion_tokens', 0)
        cached_input_tokens = getattr(usage, 'cached_prompt_tokens', 0) if hasattr(usage, 'cached_prompt_tokens') else 0
        total_tokens = getattr(usage, 'total_tokens', input_tokens + output_tokens)

        # 分别累计
        with self.workflows_lock:
            owner.total_input_tokens += input_tokens
            owner.total_output_tokens += output_tokens
            owner.total_cached_input_tokens += cached_input_tokens
            owner.total_tokens_used += total_tokens
            totals = (
                owner.total_input_tokens, owner.total_output_tokens,
                owner.total_cached_input_tokens, owner.total_tokens_used,
            )

        # 记录到对应工作流，便于按轮次导出 token 明细
        if workflow_id and workflow_id in self.workflows:
            with self.workflows_lock:
                wf = self.workflows.get(workflow_id)
                if wf is not None:
                    wf.setdefault('llm_token_records', []).append({
                        'call_label': f"llm_call_{call_index}",
                        'iteration': iteration_in_context,
                        'input_tokens': int(input_tokens or 0),
                        'output_tokens': int(output_tokens or 0),
                        'cached_input_tokens': int(cached_input_tokens or 0),
                        'total_tokens': int(total_tokens or 0),
                        'temperature': temperature,
                    })

        self.logger.info("✓ LLM分析完成")
        self.logger.info(f"  - Input Tokens: {input_tokens:,}")
        self.logger.info(f"  - Output Tokens: {output_tokens:,}")
        self.logger.info(f"  - Cached Input Tokens: {cached_input_tokens:,}")
        self.logger.info(f"  - Temperature: {temperature}")
        self.logger.info(f"  - 本次总计: {total_tokens:,} tokens")
        self.logger.info(f"  - 累计 Input: {totals[0]:,} tokens")
        self.logger.info(f"  - 累计 Output: {totals[1]:,} tokens")
        self.logger.info(f"  - 累计 Cached Input: {totals[2]:,} tokens")
        self.logger.info(f"  - 累计总计: {totals[3]:,} tokens")
        return plan

    def _print_modification_statistics(self, target_updates):
        """打印本轮修改的统计信息：修改了多少个object，每个object修改了多少个field"""
        if not target_updates:
            self.logger.info("\n【本轮修改统计】无修改")
            return

        # 按对象类型和名称分组
        objects_modified = {}
        for update in target_updates:
            obj_key = f"{update['type']} ({update['name']})"
            if obj_key not in objects_modified:
                objects_modified[obj_key] = []
            objects_modified[obj_key].append(update['field'])

        total_objects = len(objects_modified)
        total_fields = len(target_updates)

        self.logger.info("\n" + "="*100)
        self.logger.info("【本轮修改统计】")
        self.logger.info("="*100)
        self.logger.info(f"修改对象总数: {total_objects}")
        self.logger.info(f"修改字段总数: {total_fields}")
        self.logger.info("")

        for obj_key, fields in sorted(objects_modified.items()):
            self.logger.info(f"  ▶ {obj_key}: {len(fields)} 个字段")
            for field in fields:
                self.logger.info(f"      • {field}")

        self.logger.info("="*100 + "\n")

    def initialize_decision_agent(self, idd_path: str, idf_path: str, api_key: str) -> None:
        try:
            self.knowledge_base = EnergyPlusKnowledgeBase(idd_path, idf_path)
            self.logger.info("✓ 知识库加载成功")
        except Exception as exc:
            self.logger.warning(f"知识库加载失败: {exc}")
            self.knowledge_base = None

        try:
            self.client = OpenAI(api_key=api_key.strip(), base_url="https://openrouter.ai/api/v1")
            self.logger.info("✓ OpenRouter客户端初始化成功")
        except Exception as exc:
            self.logger.error(f"初始化OpenRouter失败: {exc}")
            self.client = None
