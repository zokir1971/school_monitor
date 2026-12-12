"""Inline bilingual prose; mathematical and structural fields remain shared.

This is a wire adapter, not a contract relaxation. Existing text-map validation
still decides which fields may be translated and checks numbers and formulas.
"""
from copy import deepcopy


def _inline_marker(value):
    if (not isinstance(value, dict) or set(value) != {'language', 'mode'}
            or value.get('mode') != 'inline_v1'
            or value.get('language') not in ('ru', 'kk')):
        raise ValueError('Inline translation marker must declare language and mode=inline_v1.')
    return value


def expand_inline_response(raw):
    if not isinstance(raw, dict):
        raise ValueError('AI response must be an object.')
    translation = raw.get('translation')
    # Full-object and text-map translations retain their established contract.
    if translation is not None and (
            not isinstance(translation, dict) or translation.get('mode') != 'inline_v1'):
        return raw
    questions = raw.get('questions')
    if not isinstance(questions, list) or not 1 <= len(questions) <= 10:
        if translation is not None:
            raise ValueError('Inline response requires from 1 to 10 questions.')
        return raw
    markers = [_inline_marker(q['translation']) for q in questions
               if isinstance(q, dict) and 'translation' in q]
    if translation is None:
        if not markers:
            return raw
        # Some models place the response marker in one or more cards. Only
        # explicit, identical markers can supply the shared envelope metadata.
        # The provider still verifies the requested target language and every
        # translated/protected field; no prose or answers are manufactured.
        translation = markers[0]
    translation = _inline_marker(translation)
    if any(marker != translation for marker in markers):
        raise ValueError('Conflicting inline translation languages or modes.')
    maps = []

    def visit(node, path, translations, depth=0):
        if depth > 30:
            raise ValueError('AI response is nested too deeply.')
        if isinstance(node, dict):
            if set(node) == {'source', 'translation'}:
                if not all(isinstance(v, str) for v in node.values()):
                    raise ValueError('Bilingual prose must contain two strings.')
                address = '/' + '/'.join(str(p).replace('~', '~0').replace('/', '~1') for p in path)
                translations[address] = node['translation']
                return node['source']
            return {key: visit(value, (*path, key), translations, depth+1) for key, value in node.items()}
        if isinstance(node, list):
            return [visit(value, (*path, index), translations, depth+1) for index, value in enumerate(node)]
        return node

    result = deepcopy(raw)
    result['questions'] = []
    for question in questions:
        fields = {}
        if not isinstance(question, dict):
            raise ValueError('Each inline question must be an object.')
        card = {key: value for key, value in question.items() if key != 'translation'}
        source = visit(card, (), fields)
        segments = source.get('text_segments') if isinstance(source, dict) else None
        if segments and isinstance(segments, list) and all(isinstance(s, dict) and isinstance(s.get('text'), str) for s in segments):
            source['text'] = ''.join(s['text'] for s in segments).strip()
        result['questions'].append(source)
        maps.append(fields)
    result['translation'] = {'language': translation['language'], 'text_maps': maps}
    return result
