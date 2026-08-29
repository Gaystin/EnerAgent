from __future__ import annotations


class PlanRepair:
    def _log_rejected_plan_reasoning(
        self,
        title,
        candidate_plan,
        dedup_cache=None,
        reason=None,
        attempt_label=None,
        include_reasoning=True,
        stage_suffix=None,
        include_reason=True
    ):
        """在告警场景打印不满足要求方案的原因；可按需附带推理文本。"""
        reasoning = ""
        if isinstance(candidate_plan, dict):
            reasoning = str(candidate_plan.get("reasoning", "") or "").strip()

        field_keys = self._extract_plan_field_keys(candidate_plan)
        fingerprint = f"{reasoning}|{'|'.join(sorted(field_keys))}"
        if dedup_cache is not None:
            if fingerprint in dedup_cache:
                return
            dedup_cache.add(fingerprint)

        if include_reason:
            reason_text = str(reason or "未提供失败原因").strip()
            label_prefix = f"[{attempt_label}] " if attempt_label else ""
            self.logger.warning(f"【{title}】{label_prefix}原因：{reason_text}")

        if include_reasoning:
            stage = stage_suffix if stage_suffix else f"不可取候选方案{f' - {attempt_label}' if attempt_label else ''}"
            self._log_plan_reasoning(
                stage=stage,
                plan=candidate_plan,
                level="warning"
            )

    def _log_repair_step(self, check_name, attempt, phase, result=None, reason=None):
        """统一记录纠偏步骤，保证“启动-结束-结果”语义一致。"""
        if phase == "start":
            tail = f"：{reason}" if reason else ""
            self.logger.info(f"【{check_name}】启动第{attempt}次纠偏{tail}")
            return

        if phase == "failed":
            tail = f"：{reason}" if reason else ""
            self.logger.warning(f"【{check_name}】第{attempt}次纠偏结果未通过{tail}")
            return

        if phase == "passed":
            tail = f"：{result}" if result else ""
            self.logger.info(f"【{check_name}】第{attempt}次纠偏结果通过{tail}")
            return

        tail = f"：{result}" if result else ""
        self.logger.info(f"【{check_name}】第{attempt}次纠偏结束{tail}")

    def _log_plan_reasoning(self, stage, plan, level="info"):
        """统一输出推理日志：标识来源阶段，并用序号格式化。"""
        plan = self._deduplicate_plan_modifications(plan, context_tag=f"日志:{stage}")

        reasoning = ""
        if isinstance(plan, dict):
            reasoning = str(plan.get("reasoning", "") or "").strip()

        # 在输出推理前，计算并记录建议的丰富度与相似度指标，便于直观对比
        try:
            mods = []
            if isinstance(plan, dict):
                mods = plan.get('modifications', []) or []
            unique_fields = set()
            for m in mods:
                obj_type = str(m.get('object_type', '')).upper().strip()
                fields = m.get('fields', {}) if isinstance(m.get('fields', {}), dict) else {}
                for f_name in fields.keys():
                    unique_fields.add(f"{obj_type}.{str(f_name).upper().strip()}")

            # 丰富度（统一口径）：对象.字段 去重后的字段数量
            num_unique_fields = len(unique_fields)
            # 对象类别数
            num_categories = len({str(m.get('object_type', '')).upper().strip() for m in mods if m.get('object_type')})

            # 相似度（统一口径）：
            # 分子=与上一轮重复的对象.字段数量（去重）
            # 分母=本轮对象.字段数量（去重）
            try:
                last_round = set([f.upper() for f in (getattr(self, 'last_round_fields', set()) or set())])
            except Exception:
                last_round = set()
            overlap_ratio = 0.0
            overlap_count = 0
            if num_unique_fields > 0 and last_round:
                overlap_count = len(unique_fields & last_round)
                overlap_ratio = overlap_count / float(num_unique_fields)

            metrics_line = (
                f"【建议指标】丰富度: 字段类别 {num_unique_fields}项（对象.字段去重）；"
                f"对象类别: {num_categories}个；相似度: 与上一轮字段重复率 {overlap_ratio:.1%} ({overlap_count}/{num_unique_fields})"
            )
            # 先以 info 级别打印指标，确保可见性（后续的reasoning仍按level输出）
            self.logger.info(metrics_line)
        except Exception as _e:
            self.logger.debug(f"计算建议指标失败: {_e}")

        header = f"【LLM推理过程 - {stage}】"
        body = self._format_reasoning_numbered(reasoning)

        if str(level).lower() == "warning":
            self.logger.warning(f"{header}\n{body}")
        else:
            self.logger.info(f"{header}\n{body}")

    def _deduplicate_plan_modifications(self, plan, context_tag=""):
        """按对象分组合并并去重重复字段，保证同轮建议字段唯一。"""
        if not isinstance(plan, dict):
            return plan

        modifications = plan.get("modifications", [])
        if not isinstance(modifications, list) or not modifications:
            return plan

        bucket_order = []
        bucket_map = {}
        total_before = 0

        for mod in modifications:
            if not isinstance(mod, dict):
                continue
            object_type = str(mod.get("object_type", "")).strip()
            if not object_type:
                continue

            name_filter = mod.get("name_filter", None)
            apply_to_all = bool(mod.get("apply_to_all", True))
            bucket_key = (
                object_type.upper(),
                str(name_filter).upper() if name_filter is not None else None,
                apply_to_all,
            )

            if bucket_key not in bucket_map:
                bucket_map[bucket_key] = {
                    "object_type": object_type,
                    "name_filter": name_filter,
                    "apply_to_all": apply_to_all,
                    "fields": {},
                }
                bucket_order.append(bucket_key)

            fields = mod.get("fields", {})
            if not isinstance(fields, dict):
                continue

            for field_name, expr in fields.items():
                total_before += 1
                field_norm = str(field_name).upper().strip()
                # 后出现的同字段覆盖前者，避免重复建议
                bucket_map[bucket_key]["fields"][field_norm] = (str(field_name).strip(), expr)

        merged_mods = []
        total_after = 0
        for bucket_key in bucket_order:
            bucket = bucket_map[bucket_key]
            raw_fields = bucket.pop("fields", {})
            if not raw_fields:
                continue

            bucket["fields"] = {orig_name: expr for _, (orig_name, expr) in raw_fields.items()}
            total_after += len(bucket["fields"])
            merged_mods.append(bucket)

        if not merged_mods:
            return plan

        new_plan = dict(plan)
        new_plan["modifications"] = merged_mods

        removed = max(0, total_before - total_after)
        if removed > 0:
            tag = f"[{context_tag}] " if context_tag else ""
            self.logger.info(f"{tag}建议去重：移除{removed}项重复字段，保留{total_after}项字段")

        return new_plan
