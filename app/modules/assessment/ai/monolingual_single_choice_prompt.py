"""Compatibility entry point; generation uses the shared planned contract."""
from dataclasses import replace
from .planned_question_prompt import generation_instructions


def build_monolingual_single_choice_prompt(prompt, request):
    if not request.question_types or any(row.question_type.value != 'single_choice' for row in request.question_types):
        raise ValueError('The focused prompt accepts only single_choice cards.')
    return replace(prompt, system_prompt=generation_instructions(request, bilingual=False))
