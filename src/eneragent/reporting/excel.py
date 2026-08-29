from __future__ import annotations

import os
import re
from collections import defaultdict

from .frequency import sort_frequency_items, sort_iteration_frequency_items


def _extract_iteration_from_label(call_label):
    """从 simulation call_label 解析迭代轮次。"""
    label = str(call_label or "").strip().lower()
    if label == "initial_baseline":
        return 0
    match = re.search(r"iteration_(\d+)", label)
    if match:
        try:
            return int(match.group(1))
        except Exception:
            return None
    return None

def _safe_pct(numerator, denominator):
    try:
        den = float(denominator or 0.0)
        num = float(numerator or 0.0)
        if den == 0:
            return 0.0
        return num / den * 100.0
    except Exception:
        return 0.0

def _collect_run_export_rows(city, run_tag, optimizer, run_status="success", error_message=""):
    """提取单次运行的导出数据（按工作流）。"""
    rows = {
        'run_summary': [],
        'round_details': [],
        'early_stop': [],
        'object_freq': [],
        'field_freq': [],
        'iteration_object_freq': [],
        'iteration_field_freq': [],
        'run_frequency_combined': [],
    }

    if optimizer is None:
        return rows

    with optimizer.workflows_lock:
        workflows_snapshot = dict(optimizer.workflows)

    for workflow_id, wf in workflows_snapshot.items():
        iteration_history = list(wf.get('iteration_history', []) or [])
        best_metrics = wf.get('best_metrics') or {}
        best_iteration = int(wf.get('best_iteration', 0) or 0)
        workflow_duration = float(wf.get('workflow_total_duration_sec', 0.0) or 0.0)
        llm_duration_total = float(wf.get('llm_total_duration_sec', 0.0) or 0.0)
        sim_duration_total = float(wf.get('sim_total_duration_sec', 0.0) or 0.0)

        baseline_metrics = iteration_history[0].get('metrics', {}) if iteration_history else {}
        baseline_total = float(baseline_metrics.get('total_site_energy_kwh', 0.0) or 0.0)

        best_total = float(best_metrics.get('total_site_energy_kwh', 0.0) or 0.0) if best_metrics else 0.0
        best_saving_pct = _safe_pct(baseline_total - best_total, baseline_total)

        per_round_saving_pct = []
        for item in iteration_history:
            m = item.get('metrics', {})
            current_total = float(m.get('total_site_energy_kwh', 0.0) or 0.0)
            per_round_saving_pct.append(_safe_pct(baseline_total - current_total, baseline_total))
        avg_saving_pct = sum(per_round_saving_pct) / len(per_round_saving_pct) if per_round_saving_pct else 0.0

        llm_records = list(wf.get('llm_call_records', []) or [])
        sim_records = list(wf.get('sim_call_records', []) or [])
        token_records = list(wf.get('llm_token_records', []) or [])

        total_tokens = sum(int(r.get('total_tokens', 0) or 0) for r in token_records)
        input_tokens = sum(int(r.get('input_tokens', 0) or 0) for r in token_records)
        output_tokens = sum(int(r.get('output_tokens', 0) or 0) for r in token_records)
        cached_input_tokens = sum(int(r.get('cached_input_tokens', 0) or 0) for r in token_records)

        avg_round_duration_sec = workflow_duration / len(iteration_history) if iteration_history else 0.0
        early_stop_iteration = len(iteration_history)
        early_stop_reason = ''
        if iteration_history:
            for item in reversed(iteration_history):
                if item.get('is_early_stop_trigger_iteration'):
                    early_stop_iteration = int(item.get('iteration', early_stop_iteration) or early_stop_iteration)
                    early_stop_reason = str(item.get('early_stop_reason', '') or '')
                    break

        rows['run_summary'].append({
            'city': city,
            'run_tag': run_tag,
            'workflow_id': workflow_id,
            'run_status': run_status,
            'error_message': str(error_message or ''),
            'iterations_executed': len(iteration_history),
            'best_iteration': best_iteration,
            'best_saving_pct_total_site': round(best_saving_pct, 4),
            'avg_saving_pct_total_site': round(avg_saving_pct, 4),
            'avg_round_duration_sec': round(avg_round_duration_sec, 4),
            'workflow_total_duration_sec': round(workflow_duration, 4),
            'llm_total_duration_sec': round(llm_duration_total, 4),
            'sim_total_duration_sec': round(sim_duration_total, 4),
            'llm_calls_count': len(llm_records),
            'sim_calls_count': len(sim_records),
            'total_tokens': total_tokens,
            'input_tokens': input_tokens,
            'output_tokens': output_tokens,
            'cached_input_tokens': cached_input_tokens,
        })

        rows['early_stop'].append({
            'city': city,
            'run_tag': run_tag,
            'workflow_id': workflow_id,
            'run_status': run_status,
            'error_message': str(error_message or ''),
            'early_stop_iteration': early_stop_iteration,
            'iterations_executed': len(iteration_history),
            'early_stop_reason': early_stop_reason,
        })

        llm_duration_by_iter = defaultdict(float)
        for rec in llm_records:
            iter_no = rec.get('extra', {}).get('iteration')
            if iter_no is None:
                continue
            try:
                llm_duration_by_iter[int(iter_no)] += float(rec.get('duration_sec', 0.0) or 0.0)
            except Exception:
                continue

        sim_duration_by_iter = defaultdict(float)
        for rec in sim_records:
            iter_no = _extract_iteration_from_label(rec.get('call_label', ''))
            if iter_no is None:
                continue
            sim_duration_by_iter[int(iter_no)] += float(rec.get('duration_sec', 0.0) or 0.0)

        tokens_by_iter = defaultdict(lambda: {'input': 0, 'output': 0, 'cached': 0, 'total': 0, 'calls': 0})
        for rec in token_records:
            iter_no = rec.get('iteration')
            if iter_no is None:
                continue
            try:
                i = int(iter_no)
            except Exception:
                continue
            tokens_by_iter[i]['input'] += int(rec.get('input_tokens', 0) or 0)
            tokens_by_iter[i]['output'] += int(rec.get('output_tokens', 0) or 0)
            tokens_by_iter[i]['cached'] += int(rec.get('cached_input_tokens', 0) or 0)
            tokens_by_iter[i]['total'] += int(rec.get('total_tokens', 0) or 0)
            tokens_by_iter[i]['calls'] += 1

        for item in iteration_history:
            iteration = int(item.get('iteration', 0) or 0)
            metrics = item.get('metrics', {})
            current_total = float(metrics.get('total_site_energy_kwh', 0.0) or 0.0)
            saving_pct_total = _safe_pct(baseline_total - current_total, baseline_total)
            iter_llm_sec = float(llm_duration_by_iter.get(iteration, 0.0) or 0.0)
            iter_sim_sec = float(sim_duration_by_iter.get(iteration, 0.0) or 0.0)
            iter_total_sec = iter_llm_sec + iter_sim_sec
            token_info = tokens_by_iter.get(iteration, {'input': 0, 'output': 0, 'cached': 0, 'total': 0, 'calls': 0})

            rows['round_details'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'iteration': iteration,
                'total_site_energy_kwh': float(metrics.get('total_site_energy_kwh', 0.0) or 0.0),
                'eui_kwh_per_m2': float(metrics.get('eui_kwh_per_m2', 0.0) or 0.0),
                'total_cooling_kwh_per_m2': float(metrics.get('total_cooling_kwh_per_m2', 0.0) or 0.0),
                'total_heating_kwh_per_m2': float(metrics.get('total_heating_kwh_per_m2', 0.0) or 0.0),
                'saving_pct_total_site_vs_baseline': round(saving_pct_total, 4),
                'iteration_llm_duration_sec': round(iter_llm_sec, 4),
                'iteration_sim_duration_sec': round(iter_sim_sec, 4),
                'iteration_total_duration_sec': round(iter_total_sec, 4),
                'iteration_llm_call_count': int(token_info.get('calls', 0) or 0),
                'iteration_input_tokens': int(token_info.get('input', 0) or 0),
                'iteration_output_tokens': int(token_info.get('output', 0) or 0),
                'iteration_cached_input_tokens': int(token_info.get('cached', 0) or 0),
                'iteration_total_tokens': int(token_info.get('total', 0) or 0),
                'is_early_stop_trigger_iteration': bool(item.get('is_early_stop_trigger_iteration', False)),
                'early_stop_reason': str(item.get('early_stop_reason', '') or ''),
            })

        obj_freq = wf.get('suggestion_object_frequency', {}) or {}
        for obj_key, count in sort_frequency_items(obj_freq):
            rows['object_freq'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'object_type': obj_key,
                'frequency': int(count or 0),
            })

        field_freq = wf.get('suggestion_field_frequency', {}) or {}
        for field_key, count in sort_frequency_items(field_freq):
            rows['field_freq'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'object_field': field_key,
                'frequency': int(count or 0),
            })

        obj_freq_by_iter = wf.get('suggestion_object_frequency_by_iteration', {}) or {}
        for iter_key, iter_map in sort_iteration_frequency_items(obj_freq_by_iter):
            if not isinstance(iter_map, dict):
                continue
            for obj_key, count in sort_frequency_items(iter_map):
                rows['iteration_object_freq'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'object_type': obj_key,
                    'frequency': int(count or 0),
                })

        field_freq_by_iter = wf.get('suggestion_field_frequency_by_iteration', {}) or {}
        for iter_key, iter_map in sort_iteration_frequency_items(field_freq_by_iter):
            if not isinstance(iter_map, dict):
                continue
            for field_key, count in sort_frequency_items(iter_map):
                rows['iteration_field_freq'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'object_field': field_key,
                    'frequency': int(count or 0),
                })

        # 单次执行频率合并视图：同一sheet同时包含“按轮次”和“全轮次总和”
        for obj_key, count in sort_frequency_items(obj_freq):
            rows['run_frequency_combined'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'entity_type': 'object',
                'scope': 'all_iterations',
                'iteration': '',
                'name': obj_key,
                'frequency': int(count or 0),
            })
        for field_key, count in sort_frequency_items(field_freq):
            rows['run_frequency_combined'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'entity_type': 'field',
                'scope': 'all_iterations',
                'iteration': '',
                'name': field_key,
                'frequency': int(count or 0),
            })
        for iter_key, iter_map in sort_iteration_frequency_items(obj_freq_by_iter):
            if not isinstance(iter_map, dict):
                continue
            for obj_key, count in sort_frequency_items(iter_map):
                rows['run_frequency_combined'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'entity_type': 'object',
                    'scope': 'by_iteration',
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'name': obj_key,
                    'frequency': int(count or 0),
                })
        for iter_key, iter_map in sort_iteration_frequency_items(field_freq_by_iter):
            if not isinstance(iter_map, dict):
                continue
            for field_key, count in sort_frequency_items(iter_map):
                rows['run_frequency_combined'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'entity_type': 'field',
                    'scope': 'by_iteration',
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'name': field_key,
                    'frequency': int(count or 0),
                })

    return rows

def _write_rows_to_sheet(workbook, sheet_name, rows, headers):
    ws = workbook.create_sheet(title=sheet_name)
    ws.append(headers)
    for row in rows:
        ws.append([row.get(col, "") for col in headers])

def _build_run_round_metric_rows(detail_rows):
    """从round_details提取按run/轮次的四指标数据（含第0轮基准）。"""
    rows = []
    carbon_factor = 0.5306
    for row in detail_rows or []:
        eui_value = float(row.get('eui_kwh_per_m2', 0.0) or 0.0)
        rows.append({
            'run_tag': row.get('run_tag', ''),
            'workflow_id': row.get('workflow_id', ''),
            'iteration': row.get('iteration', ''),
            'total_site_energy_kwh': row.get('total_site_energy_kwh', ''),
            'eui_kwh_per_m2': eui_value,
            'eui_kgco2_per_m2': round(eui_value * carbon_factor, 4),
            'total_cooling_kwh_per_m2': row.get('total_cooling_kwh_per_m2', ''),
            'total_heating_kwh_per_m2': row.get('total_heating_kwh_per_m2', ''),
            'run_status': row.get('run_status', ''),
            'error_message': row.get('error_message', ''),
        })

    def _sort_key(item):
        run_tag = str(item.get('run_tag', ''))
        workflow_id = str(item.get('workflow_id', ''))
        try:
            iteration = int(item.get('iteration', 0) or 0)
        except Exception:
            iteration = 0
        return (run_tag, workflow_id, iteration)

    return sorted(rows, key=_sort_key)

def _export_all_cities_run_round_metrics_xlsx(root_output_dir, city_metric_rows_map):
    """导出跨城市汇总xlsx：每个城市一个sheet，内容为run-iteration四指标。"""
    try:
        from openpyxl import Workbook

    except Exception as e:
        raise RuntimeError(f"导出跨城市汇总xlsx失败，缺少openpyxl依赖: {e}")

    wb = Workbook()
    default_sheet = wb.active
    wb.remove(default_sheet)

    headers = [
        'run_tag', 'workflow_id', 'iteration',
        'total_site_energy_kwh', 'eui_kwh_per_m2', 'eui_kgco2_per_m2',
        'total_cooling_kwh_per_m2', 'total_heating_kwh_per_m2',
        'run_status', 'error_message'
    ]

    used_sheet_names = set()
    for city, rows in sorted((city_metric_rows_map or {}).items(), key=lambda x: str(x[0])):
        base_name = str(city or 'city').strip() or 'city'
        sanitized = re.sub(r'[\\/*?:\[\]]', '_', base_name)[:31] or 'city'
        sheet_name = sanitized
        suffix = 1
        while sheet_name in used_sheet_names:
            tail = f"_{suffix}"
            sheet_name = f"{sanitized[:31-len(tail)]}{tail}"
            suffix += 1
        used_sheet_names.add(sheet_name)
        _write_rows_to_sheet(wb, sheet_name, rows, headers)

    output_path = os.path.join(root_output_dir, "各城市_各run各轮四指标汇总.xlsx")
    wb.save(output_path)
    return output_path

def _export_city_xlsx(city_root, city, city_rows):
    """导出城市级xlsx：汇总、轮次明细、早停、对象频率、字段频率。"""
    try:
        from openpyxl import Workbook

    except Exception as e:
        raise RuntimeError(f"导出xlsx失败，缺少openpyxl依赖: {e}")

    summary_rows = city_rows.get('run_summary', [])
    detail_rows = city_rows.get('round_details', [])
    early_rows = city_rows.get('early_stop', [])
    object_rows = city_rows.get('object_freq', [])
    field_rows = city_rows.get('field_freq', [])
    iteration_object_rows = city_rows.get('iteration_object_freq', [])
    iteration_field_rows = city_rows.get('iteration_field_freq', [])
    run_frequency_combined_rows = city_rows.get('run_frequency_combined', [])
    run_round_metric_rows = _build_run_round_metric_rows(detail_rows)

    wb = Workbook()
    default_sheet = wb.active
    wb.remove(default_sheet)

    summary_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message',
        'iterations_executed', 'best_iteration',
        'best_saving_pct_total_site', 'avg_saving_pct_total_site', 'avg_round_duration_sec',
        'workflow_total_duration_sec', 'llm_total_duration_sec', 'sim_total_duration_sec',
        'llm_calls_count', 'sim_calls_count', 'total_tokens', 'input_tokens',
        'output_tokens', 'cached_input_tokens'
    ]
    detail_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'iteration',
        'total_site_energy_kwh', 'eui_kwh_per_m2', 'total_cooling_kwh_per_m2', 'total_heating_kwh_per_m2',
        'saving_pct_total_site_vs_baseline',
        'iteration_llm_duration_sec', 'iteration_sim_duration_sec', 'iteration_total_duration_sec',
        'iteration_llm_call_count', 'iteration_input_tokens', 'iteration_output_tokens',
        'iteration_cached_input_tokens', 'iteration_total_tokens',
        'is_early_stop_trigger_iteration', 'early_stop_reason'
    ]
    early_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message',
        'early_stop_iteration', 'iterations_executed', 'early_stop_reason'
    ]
    object_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'object_type', 'frequency']
    field_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'object_field', 'frequency']
    iteration_object_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'iteration', 'object_type', 'frequency']
    iteration_field_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'iteration', 'object_field', 'frequency']
    run_frequency_combined_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message',
        'entity_type', 'scope', 'iteration', 'name', 'frequency'
    ]
    run_round_metric_headers = [
        'run_tag', 'workflow_id', 'iteration',
        'total_site_energy_kwh', 'eui_kwh_per_m2', 'eui_kgco2_per_m2',
        'total_cooling_kwh_per_m2', 'total_heating_kwh_per_m2',
        'run_status', 'error_message'
    ]

    _write_rows_to_sheet(wb, 'run_summary', summary_rows, summary_headers)
    _write_rows_to_sheet(wb, 'round_details', detail_rows, detail_headers)
    _write_rows_to_sheet(wb, 'early_stop', early_rows, early_headers)
    _write_rows_to_sheet(wb, 'object_frequency', object_rows, object_headers)
    _write_rows_to_sheet(wb, 'field_frequency', field_rows, field_headers)
    _write_rows_to_sheet(wb, 'iteration_object_frequency', iteration_object_rows, iteration_object_headers)
    _write_rows_to_sheet(wb, 'iteration_field_frequency', iteration_field_rows, iteration_field_headers)
    _write_rows_to_sheet(wb, 'run_frequency_breakdown', run_frequency_combined_rows, run_frequency_combined_headers)
    _write_rows_to_sheet(wb, 'run_round_metrics', run_round_metric_rows, run_round_metric_headers)

    # 城市层聚合统计
    city_agg_rows = []
    if summary_rows:
        best_values = [float(r.get('best_saving_pct_total_site', 0.0) or 0.0) for r in summary_rows]
        avg_values = [float(r.get('avg_saving_pct_total_site', 0.0) or 0.0) for r in summary_rows]
        avg_time_values = [float(r.get('avg_round_duration_sec', 0.0) or 0.0) for r in summary_rows]
        token_values = [int(r.get('total_tokens', 0) or 0) for r in summary_rows]
        city_agg_rows.append({
            'city': city,
            'run_workflow_count': len(summary_rows),
            'best_saving_pct_max': round(max(best_values), 4) if best_values else 0.0,
            'best_saving_pct_mean': round(sum(best_values) / len(best_values), 4) if best_values else 0.0,
            'avg_saving_pct_mean': round(sum(avg_values) / len(avg_values), 4) if avg_values else 0.0,
            'avg_round_duration_sec_mean': round(sum(avg_time_values) / len(avg_time_values), 4) if avg_time_values else 0.0,
            'tokens_total': sum(token_values),
            'tokens_mean_per_run_workflow': round(sum(token_values) / len(token_values), 2) if token_values else 0.0,
        })
    city_agg_headers = [
        'city', 'run_workflow_count', 'best_saving_pct_max', 'best_saving_pct_mean',
        'avg_saving_pct_mean', 'avg_round_duration_sec_mean', 'tokens_total', 'tokens_mean_per_run_workflow'
    ]
    _write_rows_to_sheet(wb, 'city_aggregate', city_agg_rows, city_agg_headers)

    # 10次执行（城市内所有run）频率汇总：对象与字段分别统计
    city_freq_counter = defaultdict(int)
    for row in object_rows:
        key = f"object||{row.get('object_type', '')}"
        city_freq_counter[key] += int(row.get('frequency', 0) or 0)
    for row in field_rows:
        key = f"field||{row.get('object_field', '')}"
        city_freq_counter[key] += int(row.get('frequency', 0) or 0)

    city_freq_rows = []
    for combined_key, freq in sorted(city_freq_counter.items(), key=lambda x: (-x[1], x[0])):
        entity_type, name = combined_key.split('||', 1)
        city_freq_rows.append({
            'city': city,
            'entity_type': entity_type,
            'name': name,
            'total_frequency': int(freq or 0),
        })

    city_freq_headers = ['city', 'entity_type', 'name', 'total_frequency']
    _write_rows_to_sheet(wb, 'city_10runs_frequency', city_freq_rows, city_freq_headers)

    output_path = os.path.join(city_root, f"{city}_统计汇总.xlsx")
    wb.save(output_path)
    return output_path
