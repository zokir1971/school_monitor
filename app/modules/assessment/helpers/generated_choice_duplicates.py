"""Remove only redundant identical A-D options at the monolingual AI boundary.

Question-bank authoring validators remain strict. Conflicting same-ID options,
missing IDs, extra fields and malformed options are never guessed or repaired.
No question, answer key, scoring parameter or original input object is changed.
"""
from copy import deepcopy


def normalize_exact_choice_duplicates(payload):
    result = deepcopy(payload)
    removed = []
    if not isinstance(result, dict) or not isinstance(result.get('questions'), list):
        return result, removed
    for card_index, question in enumerate(result['questions'], 1):
        if not isinstance(question, dict) or question.get('question_type') != 'single_choice':
            continue
        content = question.get('content')
        parts = content.get('parts') if isinstance(content, dict) else None
        if not isinstance(parts, list):
            continue
        for part in parts:
            options = part.get('options') if isinstance(part, dict) else None
            if not isinstance(options, list) or not 4 < len(options) <= 100:
                continue
            unique = {}
            duplicates = []
            valid = True
            for option in options:
                if (not isinstance(option, dict) or set(option) != {'value', 'segments'}
                        or not isinstance(option['value'], str) or option['value'] not in 'ABCD'
                        or len(option['value']) != 1 or not isinstance(option['segments'], list)):
                    valid = False
                    break
                identifier = option['value']
                if identifier in unique:
                    if option != unique[identifier]:
                        valid = False
                        break
                    duplicates.append(identifier)
                else:
                    unique[identifier] = option
            # Retain the original first-occurrence order. Do not relabel/sort IDs.
            if not valid or not duplicates or list(unique) != list('ABCD'):
                continue
            part['options'] = list(unique.values())
            removed.append(dict(card=card_index, part_id=part.get('id'), duplicate_values=duplicates))
    return result, removed


DUPLICATE_NOTICE = ('Удалены одинаковые повторные варианты ответа. '
                    '/ Бірдей қайталанған жауап нұсқалары алынды.')
