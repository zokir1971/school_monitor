"""One Responses request creates the source and an identical RU/KZ translation."""
import json
from copy import deepcopy
from dataclasses import replace
from app.modules.assessment.ai.openai_question_provider import OpenAIQuestionProvider
from app.modules.assessment.ai.question_prompt_builder import AIQuestionPromptBuilder
from app.modules.assessment.ai.question_response_parser import AIQuestionResponseParser
from app.modules.assessment.enums import AssessmentLanguage
from app.modules.assessment.helpers.bilingual_question_contract import source_payload, assert_variant_contract, target_language, localize_boolean_math
from app.modules.assessment.services.assessment_question_validation_service import AssessmentQuestionValidationService as Validator


def question_payload(question):
    payload = source_payload(question)
    payload['text_segments'] = list(payload['text_segments'] or [])
    return payload


def parse_bilingual(raw_output, request):
    from app.modules.assessment.helpers.bilingual_inline_response import expand_inline_response
    from app.modules.assessment.helpers.generation_response_diagnostics import validate_response_envelope
    payload = json.loads(raw_output)
    validate_response_envelope(payload, request.question_count)
    from app.modules.assessment.helpers.element_scoring import inject_parameters
    payload=inject_parameters(payload,request)
    from app.modules.assessment.helpers.ai_source_image import inject_option_assets
    payload = inject_option_assets(payload, getattr(request, 'image_option_keys', ()))
    raw = expand_inline_response(payload)
    source = AIQuestionResponseParser.parse_payload(payload=raw, request=request)
    target = target_language(request.language)
    translated = raw.get('translation')
    if not isinstance(translated, dict) or translated.get('language') != target:
        raise ValueError('AI must return the requested second language in the same response.')
    text_maps = translated.get('text_maps')
    if text_maps is not None:
        if set(translated) != {'language','text_maps'}:
            raise ValueError('Text-map translation must not contain technical objects.')
        if not isinstance(text_maps,list) or len(text_maps) != len(source.questions):
            raise ValueError('One translation text map is required for every source question.')
        from app.modules.assessment.helpers.bilingual_generation_text_map import variant_from_text_map
        # Map addresses belong to the original model JSON. Parsing may split
        # text-with-math into several segments, so never address parsed DTOs.
        from app.modules.assessment.helpers.bilingual_question_contract import FIELDS
        translated_questions = []
        for index,(question,raw_question,text_map) in enumerate(zip(source.questions,raw['questions'],text_maps),1):
            raw_payload = {key:deepcopy(raw_question.get(key)) for key in FIELDS}
            if raw_payload.get('text_segments'):
                # The source parser also treats rich segments as authoritative.
                # Derive its duplicate plain fallback without changing indices.
                raw_payload['text'] = ''.join(
                    '[Сурет]' if seg['type']=='image' else seg.get('text','')
                    for seg in raw_payload['text_segments']).strip()
            try:
                target_payload = variant_from_text_map(raw_payload,question.question_type,text_map)
            except ValueError as exc:
                raise ValueError(f'Bilingual question #{index} (source JSON paths): {exc}') from exc
            target_segments = target_payload.get('text_segments')
            if target_segments:
                # Virtual optional boundary slots are an editor contract, not
                # model segments. The shared parser requires nonempty segments.
                while target_segments and target_segments[0].get('type')=='text' and not target_segments[0].get('text','').strip():
                    target_segments.pop(0)
                while target_segments and target_segments[-1].get('type')=='text' and not target_segments[-1].get('text','').strip():
                    target_segments.pop()
            target_question = deepcopy(raw_question)
            for key,value in target_payload.items():
                # Preserve absence of optional source fields. In particular,
                # explicit text_segments=null is invalid in the shared parser.
                if key in raw_question or value is not None:
                    target_question[key] = value
            translated_questions.append(target_question)
        normalized_target = AIQuestionResponseParser.parse_payload(
            payload={'questions':translated_questions},
            request=replace(request,language=AssessmentLanguage(target)))
        payloads = []
        for index,(a,b) in enumerate(zip(source.questions,normalized_target.questions),1):
            source_data,target_data = question_payload(a),localize_boolean_math(question_payload(b),target)
            try:
                assert_variant_contract(source_data,target_data,a.question_type)
            except ValueError as exc:
                raise ValueError(f'Bilingual question #{index} (normalized contract): {exc}') from exc
            payloads.append(deepcopy(target_data))
    else:
        # Compatibility: old full-object responses still undergo the same
        # strict protected-contract comparison; differences are not repaired.
        other = AIQuestionResponseParser.parse_payload(payload=translated,
            request=replace(request, language=AssessmentLanguage(target)))
        if len(source.questions) != request.question_count or len(other.questions) != request.question_count:
            raise ValueError('Source and translated arrays must match the requested question count.')
        payloads = []
        for index,(a,b) in enumerate(zip(source.questions,other.questions),1):
            for name in ['question_type','difficulty','max_score','learning_objective_ids']:
                if getattr(a,name) != getattr(b,name):
                    raise ValueError(f'Bilingual question #{index}: the two languages must describe identical tasks.')
            source_data,target_data = question_payload(a),localize_boolean_math(question_payload(b),target)
            try:
                assert_variant_contract(source_data,target_data,a.question_type)
            except ValueError as exc:
                raise ValueError(f'Bilingual question #{index}: {exc}') from exc
            payloads.append(deepcopy(target_data))
    contract_errors = []
    for index,(question,target_data) in enumerate(zip(source.questions,payloads),1):
        for version,data in [('source',question_payload(question)),('translation',target_data)]:
            try:
                Validator.validate_authoring(question_type=question.question_type,content=data['content'],
                    answer_key=data['answer_key'],grading_settings=data['grading_settings'],max_score=question.max_score)
            except ValueError as exc:
                contract_errors.append(f'Question #{index} ({question.question_type.value}, {version}): {exc}')
    if contract_errors:
        raise ValueError('Question contract errors: '+ '; '.join(contract_errors))
    from app.modules.assessment.helpers.question_creation_plan import validate_plan_response
    validate_plan_response(request,source)
    result = replace(source,metadata=dict(source.metadata,bilingual_payload=payloads[0],
        bilingual_payloads=payloads,bilingual_language=target))
    from app.modules.assessment.helpers.ai_source_image import attach_image
    return attach_image(result, getattr(request, 'source_image_key', None))


def parse_monolingual(raw_output, request):
    from app.modules.assessment.helpers.generation_response_diagnostics import validate_response_envelope
    from app.modules.assessment.helpers.element_scoring import inject_parameters
    from app.modules.assessment.helpers.ai_source_image import inject_option_assets, attach_image
    payload=json.loads(raw_output)
    validate_response_envelope(payload, request.question_count)
    from app.modules.assessment.helpers.generated_choice_duplicates import normalize_exact_choice_duplicates, DUPLICATE_NOTICE
    payload, removed_duplicates=normalize_exact_choice_duplicates(payload)
    payload=inject_option_assets(inject_parameters(payload,request),request.image_option_keys)
    result=AIQuestionResponseParser.parse_payload(payload=payload,request=request)
    from app.modules.assessment.helpers.question_creation_plan import validate_plan_response
    validate_plan_response(request,result)
    if removed_duplicates:
        result=replace(result,warnings=tuple(result.warnings)+(DUPLICATE_NOTICE,),
            metadata=dict(result.metadata,normalized_duplicate_options=removed_duplicates))
    return attach_image(result,request.source_image_key)


class BilingualGenerationProvider(OpenAIQuestionProvider):
    def _get_client(self, *, api_key):
        client = super()._get_client(api_key=api_key)
        return client.with_options(max_retries=0) if hasattr(client, 'with_options') else client

    def _build_prompt(self, request):
        from .planned_question_prompt import generation_instructions
        prompt = AIQuestionPromptBuilder.build(request)
        bilingual = request.requires_bilingual and request.language.value in {'ru', 'kk'}
        return replace(prompt, system_prompt=generation_instructions(request, bilingual=bilingual))

    def _parse_response(self, raw_output, request):
        self.last_generation_output = raw_output
        if not request.requires_bilingual:
            return parse_monolingual(raw_output,request)
        if request.language.value not in ['ru', 'kk']:
            return super()._parse_response(raw_output, request)
        try:
            return parse_bilingual(raw_output, request)
        except (ValueError, TypeError) as exc:
            # The web service may retain this candidate without another provider call.
            exc.generation_candidate = raw_output
            import logging
            from app.modules.assessment.helpers.bilingual_failure_diagnostics import save_failure
            logger = logging.getLogger(__name__)
            try:
                path = save_failure(raw_output, request, exc, response_metadata=getattr(self, 'last_response_metadata', None))
                logger.error('Bilingual diagnostic file (offline replay): %s', path)
            except Exception:
                logger.error('Could not save bilingual diagnostic file; original validation error follows.')
            raise
