"""Conservative read-only equivalence for objective pickers and bank filters.

Programme membership and stored item links remain unchanged. Instruction language
does not split identical goals from the same source/appendix in a selected scope.
"""
import hashlib
import json
import unicodedata


def _text(value):
    return unicodedata.normalize('NFC', str(value or '')).replace('\r\n', '\n').strip()


def objective_equivalence_key(row, *, subject_id, grade_level, source_id,
                              appendix, education_track, language_skill,
                              program_active):
    if not source_id or not appendix or program_active is not True or not row.code:
        return ''
    if not (row.title_kz or row.title_ru):
        return ''
    value = dict(source=source_id, appendix=_text(appendix), subject=subject_id,
                 grade=grade_level, quarter=row.quarter, track=education_track or '',
                 skill=language_skill or '', code=_text(row.code),
                 title_kz=_text(row.title_kz), title_ru=_text(row.title_ru),
                 segments_kz=list(row.title_segments_kz or ()),
                 segments_ru=list(row.title_segments_ru or ()))
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def selection_key(row):
    return getattr(row, 'equivalence_key', '') or 'objective:'+str(row.learning_objective_id)


def equivalent_selection_ids(rows, selected_id):
    if selected_id is None:
        return sorted({row.learning_objective_id for row in rows})
    selected = next((row for row in rows if row.learning_objective_id == selected_id), None)
    if selected is None:
        return []
    key = selection_key(selected)
    return sorted({row.learning_objective_id for row in rows if selection_key(row) == key})
