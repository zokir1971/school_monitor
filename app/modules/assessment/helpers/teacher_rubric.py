"""Teacher-owned rubric transported by the generation plan, not model metadata."""
from copy import deepcopy

from .manual_review_criteria import validate_manual_criteria


def teacher_criteria(slot):
    if 'teacher_criteria' not in slot:
        return None  # Older requests retain AI-authored criteria.
    from .element_scoring import weighted, parameters, maximum
    if slot.get('question_type') != 'manual_review' or not weighted(slot):
        raise ValueError('Рубрика учителя доступна только для ручной проверки / Мұғалім рубрикасы тек қолмен тексеруге арналған.')
    meta = parameters('manual_review', slot)
    criteria = validate_manual_criteria(slot['teacher_criteria'], max_score=maximum(meta))
    if (len(criteria) != meta['element_count']
            or [c['id'] for c in criteria] != [f'C{i}' for i in range(1, len(criteria)+1)]
            or [c['max_score'] for c in criteria] != meta['criterion_points']):
        raise ValueError('Критерии и баллы должны соответствовать параметрам / Критерийлер мен балдар параметрлерге сәйкес болуы керек.')
    return criteria


def inject_teacher_criteria(grading, slot, *, bilingual=False):
    criteria = teacher_criteria(slot)
    if criteria is None:
        return grading
    if grading.get('manual_review', True) is not True:
        raise ValueError('AI changed manual_review policy.')
    # Bilingual prose pairs and legacy translations must keep their original
    # paths. Their source rubric is checked after parsing; never invent or copy
    # source prose into a translation. Monolingual rubrics are server-owned.
    if not bilingual:
        grading['criteria'] = deepcopy(criteria)
    grading['manual_review'] = True
    return grading
