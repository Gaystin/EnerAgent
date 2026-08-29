from __future__ import annotations


class ContextEffectiveness:
    def _update_effectiveness_history(self, workflow_id, delta_total_saved_kwh):
        """记录本轮字段/对象的实际节能效果（相对上一轮）。"""
        if not workflow_id or workflow_id not in self.workflows:
            return

        try:
            delta = float(delta_total_saved_kwh)
        except Exception:
            return

        round_fields = set(self.last_round_fields or set())
        if not round_fields:
            return

        with self.workflows_lock:
            wf = self.workflows.get(workflow_id)
            if not wf:
                return

            field_eff = wf.get('field_effectiveness')
            if not isinstance(field_eff, dict):
                field_eff = {}

            object_eff = wf.get('object_effectiveness')
            if not isinstance(object_eff, dict):
                object_eff = {}

            for field_key in round_fields:
                fk = str(field_key).upper().strip()
                rec = field_eff.get(fk, {'uses': 0, 'total_delta_kwh': 0.0})
                rec['uses'] = int(rec.get('uses', 0)) + 1
                rec['total_delta_kwh'] = float(rec.get('total_delta_kwh', 0.0)) + delta
                field_eff[fk] = rec

                obj_type = fk.split('.', 1)[0] if '.' in fk else fk
                orec = object_eff.get(obj_type, {'uses': 0, 'total_delta_kwh': 0.0})
                orec['uses'] = int(orec.get('uses', 0)) + 1
                orec['total_delta_kwh'] = float(orec.get('total_delta_kwh', 0.0)) + delta
                object_eff[obj_type] = orec

            wf['field_effectiveness'] = field_eff
            wf['object_effectiveness'] = object_eff
