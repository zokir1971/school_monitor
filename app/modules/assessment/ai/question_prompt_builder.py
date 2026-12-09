# app/modules/assessment/ai/question_prompt_builder.py
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

from app.modules.assessment.enums import AssessmentQuestionType
from app.modules.assessment.helpers.ai_question_contract import validate_question_score

from app.modules.assessment.schemas.ai_question_generator_dto import (
    AIQuestionGenerationRequestDTO,
)


@dataclass(slots=True, frozen=True)
class AIQuestionPrompt:
    """
    Готовый prompt для AI provider.

    Prompt Builder не знает:
    - какой AI provider используется;
    - какая модель используется;
    - как выполняется HTTP/API запрос;
    - какой API key используется.
    """

    system_prompt: str
    user_prompt: str


class AIQuestionPromptBuilder:
    """
    Строит строгое техническое задание для генерации вопросов.

    Не работает с:
    - БД;
    - repository;
    - SQLAlchemy;
    - AI SDK;
    - транзакциями.
    """

    @classmethod
    def build(
        cls,
        request: AIQuestionGenerationRequestDTO,
    ) -> AIQuestionPrompt:
        cls._validate_request(request)
        for slot in getattr(request,'creation_plan', ()):
            if slot['question_type']=='single_choice':
                from app.modules.assessment.helpers.single_choice_score_policy import single_choice_count
                single_choice_count(slot['max_score'])

        return AIQuestionPrompt(
            system_prompt=cls._build_system_prompt(request),
            user_prompt=cls._build_user_prompt(request),
        )

    # ============================================================
    # SYSTEM PROMPT
    # ============================================================

    @staticmethod
    def _build_system_prompt(request) -> str:
        from .planned_question_prompt import generation_instructions
        return generation_instructions(request, bilingual=False)

    # ============================================================
    # USER PROMPT
    # ============================================================

    @classmethod
    def _build_user_prompt(
        cls,
        request: AIQuestionGenerationRequestDTO,
    ) -> str:
        payload = {
            "blueprint_id": request.blueprint_id,

            "assessment": {
                "title": request.assessment_title,
                "subject_id": request.subject_id,
                "subject_name": request.subject_name,
                "grade_level": request.grade_level,
                "language": request.language.value,
            },

            "requirements": {
                "question_count": request.question_count,
                "max_score": cls._decimal_to_number(
                    request.max_score
                ),
            },

            "learning_objectives": [
                {
                    "learning_objective_id": (
                        objective.learning_objective_id
                    ),
                    "code": objective.code,
                    "text": objective.text,
                    "question_count": (
                        objective.question_count
                    ),
                    "max_score": cls._decimal_to_number(
                        objective.max_score
                    ),
                }
                for objective in request.objectives
            ],

            "question_types": [
                {
                    "question_type": (
                        item.question_type.value
                    ),
                    "question_count": (
                        item.question_count
                    ),
                    "max_score": cls._decimal_to_number(
                        item.max_score
                    ),
                }
                for item in request.question_types
            ],

            "difficulty_distribution": (
                cls._build_difficulty_payload(request)
            ),

            "additional_requirements": (
                request.additional_requirements
            ),
        }

        if request.listening_source:
            payload['listening_passage'] = request.listening_text

        return json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
        )

    # ============================================================
    # DIFFICULTY
    # ============================================================

    @staticmethod
    def _build_difficulty_payload(
        request: AIQuestionGenerationRequestDTO,
    ) -> dict[str, int] | None:
        if request.difficulty is None:
            return None

        return {
            "basic": request.difficulty.basic,
            "medium": request.difficulty.medium,
            "advanced": request.difficulty.advanced,
        }

    # ============================================================
    # REQUEST VALIDATION
    # ============================================================

    @classmethod
    def _validate_request(
        cls,
        request: AIQuestionGenerationRequestDTO,
    ) -> None:
        from app.modules.assessment.helpers.teacher_rubric import teacher_criteria
        for slot in request.creation_plan:
            teacher_criteria(slot)
        from app.modules.assessment.helpers.element_scoring import weighted, unit_request
        if any(weighted(slot) for slot in request.creation_plan):
            return cls._validate_request(unit_request(request))
        if isinstance(request.question_count, bool) or not isinstance(request.question_count, int):
            raise ValueError("question_count must be an integer.")
        validate_question_score(request.max_score)
        if any(item.question_type == AssessmentQuestionType.IMAGE_CHOICE for item in request.question_types) and len(request.image_option_keys) != 4:
            raise ValueError("AI IMAGE_CHOICE is not enabled without supplied media assets.")
        if len({item.question_type for item in request.question_types}) != len(request.question_types):
            raise ValueError("Requested question types must be unique.")
        manual_only = bool(request.question_types) and all(
            item.question_type == AssessmentQuestionType.MANUAL_REVIEW for item in request.question_types
        )
        for item in (*request.question_types, *request.objectives):
            if isinstance(item.question_count, bool) or not isinstance(item.question_count, int):
                raise ValueError("question_count must be an integer.")
            validate_question_score(item.max_score)
            if getattr(item, 'question_type', None) == AssessmentQuestionType.MANUAL_REVIEW or manual_only:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or score < item.question_count:
                    raise ValueError('Для ручной проверки нужны целые баллы: минимум один балл на задание. Баллы критериев также должны быть целыми.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.FORMULA:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not item.question_count <= score <= 100 * item.question_count:
                    raise ValueError('Для формул требуется от 1 до 100 целых баллов на задание: один балл за пункт.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.FILL_GAPS:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not item.question_count <= score <= 100 * item.question_count:
                    raise ValueError('Для заполнения пропусков требуется от 1 до 100 целых баллов на задание: один балл за пропуск.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.ORDERING:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not 2 * item.question_count <= score <= 100 * item.question_count:
                    raise ValueError('Для определения порядка требуется от 2 до 100 целых баллов на задание: один балл за позицию.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.MATCHING:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not 2 * item.question_count <= score <= 100 * item.question_count:
                    raise ValueError('Для сопоставления требуется от 2 до 100 целых баллов на задание: один балл за пару.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.NUMBER:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not item.question_count <= score <= 100 * item.question_count:
                    raise ValueError('Для числового задания требуется от 1 до 100 целых баллов на вопрос: один балл за пункт.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.TRUE_FALSE:
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not item.question_count <= score <= 100 * item.question_count:
                    raise ValueError('Для «Верно / неверно» требуется от 1 до 100 целых баллов на задание: один балл за утверждение.')
            if getattr(item, 'question_type', None) == AssessmentQuestionType.MULTIPLE_CHOICE:
                count = item.question_count
                score = validate_question_score(item.max_score)
                if score != score.to_integral_value() or not 2 * count <= score <= 3 * count:
                    raise ValueError('Для нескольких правильных ответов с четырьмя вариантами необходимо 2 или 3 '
                                     'балла на задание. Все варианты правильными быть не могут.')

        if request.question_count <= 0:
            raise ValueError(
                "question_count должен быть > 0."
            )

        if request.max_score <= 0:
            raise ValueError(
                "max_score должен быть > 0."
            )

        if request.grade_level < 1 or request.grade_level > 12:
            raise ValueError(
                "grade_level должен быть в диапазоне 1..12."
            )

        if not request.subject_name.strip():
            raise ValueError(
                "subject_name не должен быть пустым."
            )

        if not request.assessment_title.strip():
            raise ValueError(
                "assessment_title не должен быть пустым."
            )

        cls._validate_question_types(request)
        cls._validate_objectives(request)
        cls._validate_difficulty(request)

    @staticmethod
    def _validate_question_types(
        request: AIQuestionGenerationRequestDTO,
    ) -> None:
        if not request.question_types:
            raise ValueError(
                "question_types не должен быть пустым."
            )

        question_count = sum(
            item.question_count
            for item in request.question_types
        )

        if question_count != request.question_count:
            raise ValueError(
                "Сумма question_types.question_count "
                "должна совпадать с request.question_count."
            )

        max_score = sum(
            (
                item.max_score
                for item in request.question_types
            ),
            Decimal("0"),
        )

        if max_score != request.max_score:
            raise ValueError(
                "Сумма question_types.max_score "
                "должна совпадать с request.max_score."
            )

        for item in request.question_types:
            if item.question_count <= 0:
                raise ValueError(
                    "question_type.question_count "
                    "должен быть > 0."
                )

            if item.max_score <= 0:
                raise ValueError(
                    "question_type.max_score "
                    "должен быть > 0."
                )

    @staticmethod
    def _validate_objectives(
        request: AIQuestionGenerationRequestDTO,
    ) -> None:
        if not request.objectives:
            return

        allowed_ids: set[int] = set()

        for objective in request.objectives:
            if objective.learning_objective_id in allowed_ids:
                raise ValueError(
                    "learning_objective_id "
                    "не должен повторяться."
                )

            allowed_ids.add(
                objective.learning_objective_id
            )

            if objective.question_count <= 0:
                raise ValueError(
                    "objective.question_count "
                    "должен быть > 0."
                )

            if objective.max_score <= 0:
                raise ValueError(
                    "objective.max_score "
                    "должен быть > 0."
                )

            if not objective.text.strip():
                raise ValueError(
                    "objective.text "
                    "не должен быть пустым."
                )

        objective_question_count = sum(
            objective.question_count
            for objective in request.objectives
        )

        if (
            objective_question_count
            != request.question_count
        ):
            raise ValueError(
                "Сумма objectives.question_count "
                "должна совпадать с request.question_count."
            )

        objective_max_score = sum(
            (
                objective.max_score
                for objective in request.objectives
            ),
            Decimal("0"),
        )

        if objective_max_score != request.max_score:
            raise ValueError(
                "Сумма objectives.max_score "
                "должна совпадать с request.max_score."
            )

    @staticmethod
    def _validate_difficulty(
        request: AIQuestionGenerationRequestDTO,
    ) -> None:
        difficulty = request.difficulty

        if difficulty is None:
            return

        values = (
            difficulty.basic,
            difficulty.medium,
            difficulty.advanced,
        )

        for value in values:
            # bool является подклассом int.
            if isinstance(value, bool):
                raise ValueError(
                    "Difficulty value должен быть int, "
                    "но не bool."
                )

            if not isinstance(value, int):
                raise ValueError(
                    "Difficulty value должен быть int."
                )

            if value < 0 or value > 100:
                raise ValueError(
                    "Difficulty value должен быть "
                    "в диапазоне 0..100."
                )

        if sum(values) != 100:
            raise ValueError(
                "Сумма difficulty distribution "
                "должна быть равна 100."
            )

    # ============================================================
    # HELPERS
    # ============================================================

    @staticmethod
    def _decimal_to_number(
        value: Decimal,
    ) -> int | float:
        if value == value.to_integral_value():
            return int(value)

        return float(value)
